import collections
import logging
import hashlib
import io
import os
import re
import threading
import time
from cfg.logger_config import logger
from cfg.log_helpers import log_ctx, log_throttled, safe_text
import datetime

from cfg.constant import FT_MODES, FT_RX_HEADERS, NO_REMOTE_STATION_TYPE
from ax25.ax25_ft.ft_yapp import YappEngine, RESUME_BACK, enc_nr, ET as YAPP_ET
from ax25.ax25_ft.ft_didadit import DidaditEngine
from ax25.ax25_ft import ft_compress
from ax25.ax25_ft import ft_udb
from ax25.ax25_ft.ft_compress import DEFAULT_TYPES, pack_all
from ax25.ax25_ft.ft_bin import tx_name, autobin_name
from ax25.ax25_ft.ft_bin import parse_bin_header, is_plain_bin, build_bin_header, parse_ok_answer, \
    dos_ftime_encode, dos_ftime_decode, ABORT_FRAME, CHAT_PREFIX, CHAT_MAX_LEN, is_chat_frame
from ax25.ax25_ft.ft_rx_guard import RxFile, decide_rx, headless_decision, is_guest, load_ft_cfg, peer_calls, \
    REASON_DENIED, REASON_BATCH, REASON_SIZE, REASON_STORE, sanitize_filename, decode_peer_name
from ax25.ax25_ft.ft_resume import ResumableRxFile
from ax25.ax25_ft import share_upload, ft_ask, ft_history, ft_zip, ft_resume, ft_rx_guard
from ax25.ax25_ft.ft_rx_guard import PART_EXT
from ax25.ax25_ft.ft_log import trace_frame, trace_end
from ax25.ax25_l3.fwd_connect import fwd_state
try:        # statistics window, provider 'filetransfer' (DEV-Statistik, core/statistics/ft_stats.py; R22c ticket)
    from core.statistics.ft_stats import FT_STATS
except ImportError:                     # branch without the statistics part
    FT_STATS = None
from cfg.ft_cfg import base_call, didadit_link_cfg
from fnc.crc_fnc import get_crc
from fnc.str_fnc import calculate_time_remaining, calculate_percentage, get_strTab
from fnc.line_end import to_cr


PAUSE_USER = 'user'             # pause of the operator (GUI button, CLI FT P)
PAUSE_DX = 'dx'                 # pause of the DX mode (PRIO 53): its end resumes only these
PAUSE_ORIGINS = (PAUSE_USER, PAUSE_DX)
FT_BUSY = 'ft'                  # busy reason of the file transfer in the link (AX25_RNR_HOEFLICHKEIT 3.1, R43)


def _qso_note(conn, key: str, *args):
    """ one line in the QSO window of the link (and the logbook), in the GUI language """
    note = getattr(conn, 'send_sys_Msg_to_gui', None)
    if note is None:
        return                      # no QSO window for this link (e.g. an L4 session without GUI channel)
    from cfg.popt_config import POPT_CFG
    note(get_strTab(key, POPT_CFG.get_guiCFG_language()).format(*args))


def _discard_note(conn, count: int, prefix: str):
    """ end of a discarding: one line in the log and one in the QSO window, with the bytes discarded """
    if not count:
        return
    logger.info(f"{prefix} rest of the aborted file discarded: {count} bytes")
    _qso_note(conn, 'ft_drain_note', count)


def _ends_discard(frame: bytes) -> bool:
    """ the peer writes text again or starts a new transfer (#BIN#, #DIDADIT#, a frame that starts with YAPP SI;
        SI anywhere in a frame would be in every 500th frame of binary data): no block rest """
    return (_is_text_frame(frame) or frame.startswith(FT_RX_HEADERS[1])
            or any(mark in frame for mark in (FT_RX_HEADERS[0], FT_RX_HEADERS[2])))


class SessionDiscard:
    """
    State of a link after an aborted DIDADIT reception (FT-QSO1, Koordination R42): the blocks the peer still sends
    until our ABORT block reaches it are discarded, not shown as QSO text - until the peer writes text, a transfer
    starts or the link ends (the object goes with the connection). Not timed: on a bad link the rest comes one
    frame in 20-55 s (Testwache funk sim seed 9). The connection asks ft_discard_rx() before its FT header lookup.
    """

    def __init__(self, conn, count: int = 0, prefix: str = ''):
        self.conn = conn
        self.count = int(count or 0)
        self.prefix = prefix

    def rx(self, frame: bytes) -> bytes:
        if _ends_discard(frame):
            self.end()
            return frame
        self.count += len(frame)
        return b''

    def end(self):
        if getattr(self.conn, 'ft_discard', None) is self:
            self.conn.ft_discard = None
        _discard_note(self.conn, self.count, self.prefix)
        self.count = 0


def ft_discard_rx(conn, data: bytes) -> bytes:
    """
    RX path of a connection, before its FT header lookup: the frame, or b'' when it is a block rest of an aborted
    DIDADIT reception (SessionDiscard). A transfer that runs (ft_obj not done, e.g. our own new one) ends the
    discarding.
    """
    disc = getattr(conn, 'ft_discard', None)
    if disc is None or not data:
        return data
    ft = getattr(conn, 'ft_obj', None)
    if ft is not None and not getattr(ft, 'done', False):
        disc.end()
        return data
    # also while the aborted transfer is done but not taken away yet; a frame that goes on is the caller's own
    # object (a bytearray in AX25Conn, later steps may change it - review DEV-AX25)
    return data if disc.rx(bytes(data)) else b''


def _is_text_frame(frame: bytes) -> bool:
    """
    A frame of text (QSO), not a piece of DIDADIT blocks: no control character but CR, LF, TAB and no FEND (0xC0,
    never in a block's inside, never in UTF-8). Binary file data and the end of a block always have one of them;
    a piece of a plain text file may not (the discarding ends early then, the rest is QSO text as before).
    Latin-1/CP437 text passes (high bytes but 0xC0 are allowed).
    """
    if not frame or b'\xc0' in frame:
        return False
    return all(c >= 0x20 and c != 0x7f or c in (9, 10, 13) for c in frame)


def _now() -> float:
    """ clock for the activity timeout (monotonic; tests replace it) """
    return time.monotonic()


def ft_rx_header_lookup(data: b'', last_pack: b''):
    """
    Looks for the start of an incoming transfer in the frame `data` (with the end of the
    previous frame `last_pack`, a header line may span two frames).
    AutoBIN/BIN: a complete line '#BIN#...<CR>' (a header without its CR is not complete yet,
    e.g. '#BIN#12' of '#BIN#123'). YAPP: SI (05 01) on its own line part.
    Only headers that end in `data` count (a header of the previous frame was handled there).
    Returns a FileTransport (rx_header = the header line, rx_start = the bytes of `data`
    the protocol reads first) or False.
    """
    last_pack = bytes(last_pack or b'')
    data = bytes(data or b'')
    ri = is_yapp_RI(data)
    if ri:
        return ri
    if data == FT_RX_HEADERS[1]:
        # SI as a frame of its own: a YAPP start even when the previous frame has no CR at its end
        # (e.g. ET of the previous YAPP transfer: '04 01' + '05 01' is no line that starts with SI)
        last_pack = b''
    combined = last_pack + data
    pos = 0
    prev_line = b''
    for line in combined.split(b'\r'):
        before, prev_line = prev_line, line
        line_start, line_end = pos, pos + len(line)       # line_end: index of its CR (or the end)
        pos = line_end + 1
        terminated = line_end < len(combined)
        for mode in FT_RX_HEADERS:
            idx = line.find(mode)
            if idx != 0:
                continue
            if mode in (FT_RX_HEADERS[0], FT_RX_HEADERS[2]):
                if not terminated or line_end < len(last_pack):
                    continue
                ret = is_autobin(line, name_from_ready_line(before)) if mode == FT_RX_HEADERS[0] else is_didadit(line)
                start = line_end + 1                          # first byte after the CR (DIDADIT: INFO)
            else:
                if line_start + len(mode) <= len(last_pack):
                    continue
                ret = is_yapp_SI(line)
                start = line_start                            # YAPP parses SI itself
            if ret:
                if not load_ft_cfg().get('rx_enabled', True):
                    return False        # reception off: headers stay QSO text (cfg read only here)
                ret.rx_header = line
                ret.rx_start = combined[max(start, len(last_pack)):]
                ret.rx_frame = data
                return ret
    return False


# FBB (BGET, D <file>) names the file only in the line before its plain '#BIN#<len>' header. That line can follow
# the prompt of the previous frame without a CR ('C:\>Ready to send ...'): searched at the end of the line part
_READY_LINE = re.compile(rb'(?:^|[\s>])Ready to send (\S{1,255}) with AUTOBIN protocol\.?\s*$', re.IGNORECASE)


def name_from_ready_line(line) -> str:
    """
    'Ready to send <name> with AUTOBIN protocol.' (FBB, the line right before '#BIN#<len>') -> the name as a safe
    base name (sanitize_filename: no path, no drive, no control characters, length limited), '' if not such a line.
    Text of the peer, trusted no more than a name in the header: RxFile sanitizes it again and never overwrites.
    """
    match = _READY_LINE.search(bytes(line or b''))
    if match is None:
        return ''
    return sanitize_filename(match.group(1))


def is_autobin(header, ready_name: str = ''):
    """ a '#BIN#' header line -> FileTransport (RX; 'Bin' for '#BIN#<len>' only, else 'AutoBin') or False.
        ready_name: name for a plain '#BIN#<len>' from the line before (name_from_ready_line), else '' """
    info = parse_bin_header(header)
    if info is None:
        return False
    if is_plain_bin(info):
        new_ft_obj = FileTransport(filename=ready_name or '', protocol=FT_MODES[1], tx_wait=0, direction='RX')
        new_ft_obj.raw_data_len = info['size']
        return new_ft_obj
    filename = decode_peer_name(info['name'])
    new_ft_obj = FileTransport(filename=filename, protocol=FT_MODES[2], tx_wait=0, direction='RX')
    new_ft_obj.raw_data_len = info['size']
    new_ft_obj.raw_data_crc = info['crc'] or 0
    new_ft_obj.rx_header_crc = info['crc']              # None: the sender gave no CRC
    new_ft_obj.rx_header_date = info['date']
    new_ft_obj.rx_file_mtime = dos_ftime_decode(info['date'])
    new_ft_obj.rx_peer_resume = info['resume']
    return new_ft_obj


def is_didadit(header):
    """ the line '#DIDADIT#' (spec 33.4) -> FileTransport (RX) or False """
    if bytes(header).strip() != FT_RX_HEADERS[2]:
        return False
    return FileTransport(filename='', protocol=FT_MODES[5], tx_wait=0, direction='RX')


def check_autobin(header: bytes):
    return parse_bin_header(header) is not None


def is_yapp_RI(frame: bytes):
    """
    YAPP RI (05 02 len filespec) as a frame of its own: a request for a file of the area (S5, PLAN_DATEI 3.3).
    Only with ft_cfg share_enabled and share_yapp_ri, else the bytes stay what they were (QSO/CLI).
    Returns an RX FileTransport that only answers the request (ri_spec, _serve_ri) or False.
    """
    if len(frame) < 4 or frame[:2] != b'\x05\x02' or len(frame) != 3 + frame[2]:
        return False
    spec = frame[3:]
    if any(b < 0x20 for b in spec):
        return False
    cfg = load_ft_cfg()
    if not cfg.get('share_enabled') or not cfg.get('share_yapp_ri'):
        return False
    ft = FileTransport(filename='', protocol=FT_MODES[3], tx_wait=0, direction='RX')
    ft.ri_spec = spec.decode('latin-1')
    ft.rx_header = bytes(frame)
    return ft


def is_yapp_SI(header):
    if header == FT_RX_HEADERS[1]:
        new_ft_obj = FileTransport(
            filename='',
            protocol=FT_MODES[3],
            # connection=None,
            tx_wait=0,
            direction='RX'
        )
        return new_ft_obj
    return False


class FileTransport(object):
    def __init__(self,
                 filename: str = '',
                 protocol: str = '',
                 connection=None,
                 tx_wait: int = 0,
                 direction: str = 'TX',
                 load_async: bool = False,
                 opener=None,
                 read_limit: int = 0,
                 zip_paths=None
                 ):
        """
        load_async (TX, GUI): read the file and its CRC in a worker thread instead of the caller's
        thread; raw_data_len is the file size at once, the transfer starts when the file is loaded.
        opener (TX, file area): object with .size and .open() -> binary file object (share_area.ShareOpener:
        no link followed); read_limit: more bytes than this -> not sent (0 = no limit). Implies load_async.
        zip_paths (TX, send dialog F5.5): pack these files as one ZIP (ft_zip) in the load worker and send it under
        the name filename; the paths are only read, never sent as names. Implies load_async.
        Calls from other threads (GUI): request_abort / request_pause / request_wait only, they are
        carried out by ft_crone in the port thread.
        """
        self.dir = direction
        self.param_filename = filename
        self.param_protocol = protocol
        self.param_wait = int(tx_wait)
        self.param_PacLen = 128
        self.param_MaxFrame = 3
        self.connection = connection
        self._opener = opener
        self._read_limit = int(read_limit or 0)
        self._zip_paths = list(zip_paths) if zip_paths else None
        self.file_mtime = None          # TX with opener: mtime of the opened file (fstat)

        """
        if self.connection is not None:
            self.param_PacLen = self.connection.parm_PacLen
            self.param_MaxFrame = self.connection.parm_MaxFrame
        """

        self.raw_data = b''         # TX: file content (RX keeps nothing in RAM, see rx_count/rx_crc)
        self.raw_data_len = 0
        self.raw_data_crc = 0
        self.rx_count = 0           # RX: bytes written to the file
        self.rx_crc = 0             # RX: CRC of the written bytes (get_crc, block-wise)
        self.rx_batch_files = 0     # RX: files accepted in this transfer (YAPP sends several after one SI)
        self.rx_batch_bytes = 0     # RX: announced bytes of these files
        self.rx_header_crc = None   # RX #BIN#: CRC from the header, None = not given
        self.rx_header_date = None  # RX #BIN#: DOS date field of the header (resume key)
        self.rx_file_mtime = None   # RX: file date from the header (timestamp), set on the finished file
        self.rx_peer_resume = False     # RX #BIN#: sender offers resume ('$...?')
        self.rx_peer_abort = False  # RX #BIN#: the peer sent '<CR>#ABORT#<CR>' as a frame of its own
        self.tx_unsent = None       # TX: bytes not on the link yet when an abort flushed the buffers (tx_done_bytes)
        self.rx_drain_left = 0      # RX #BIN# after our own abort: announced bytes still to discard (_start_rx_drain)
        self.rx_drain_dd = False    # RX DIDADIT after our own abort: blocks still on the way are discarded (_drain)
        self.rx_drained = 0         # RX #BIN#/DIDADIT: bytes discarded after our own abort
        self._drain_at = 0.0        # last discarded frame (or the abort): the quiet time counts from here
        self._drain_quiet = 0       # ft_cfg bin_abort_drain_s at the abort
        self.tx_chat = collections.deque()  # TX #BIN#: 'SP\\-' chat frames of the operator, not sent yet
        self._chat_sent = False     # TX: a chat frame is in the link buffer, no file data before it is packed
        self.ft_tx_buf = bytearray()    # TX: not yet sent; consumed with del (no O(n^2) copies)
        self.ft_rx_buf = b''
        self.rx_header = b''        # RX: header line that started the transfer (ft_rx_header_lookup)
        self.rx_start = b''         # RX: bytes of the header frame the protocol reads first
        self.rx_frame = None        # RX: the header frame (ft_rx replaces it by rx_start)
        self.ask_req = None         # RX: open accept question (ft_ask, rx_policy "ask")
        self.history = True         # ft_end writes an entry into ft_history (not for a YAPP RI answer)
        self.ri_spec = None         # YAPP RI: the requested filespec; the object only answers it (_serve_ri)
        self.yapp_batch = None      # TX YAPP: token shared by the files of one send (one YAPP transfer, F3.4)
        self.yapp_cont = False      # TX YAPP: the previous file of the batch handed over: HD at once, no SI
        self.e = False
        self.done = False
        self.abort = False
        self.pause = False
        self.pause_by = ''          # origin of the pause: 'user' (GUI/CLI) or 'dx' (DX mode, PRIO 53); '' = none
        self._pause_wait_saved = False  # RX pause: param_wait is kept in tmp_param_wait until the resume
        self.can_rnr = False
        self.last_tx = 0
        self._rnr_by_ft = False     # the peer is held for this transfer (released at the end: review R19f FT-S10)
        self.time_start = 0
        self.tmp_param_wait = 0
        self._cmds = collections.deque()    # (command, value) from other threads, see request_*
        self._loaded = threading.Event()    # TX: raw_data / raw_data_len / raw_data_crc are set
        self._load_error = ''
        self._init_pending = False          # TX: ft_init waits for the file (load_async)
        self._activity_at = 0.0             # last progress (_now), 0 = not active yet
        self._activity_timeout = 0          # s, from ft_cfg activity_timeout_s when it becomes active
        self._last_buf_len = -1             # link send buffer at the last check
        """ DEBUG """
        #self.debug_raw_data = b''
        #self.debug_last_frames = []
        #self.debug_trigger = False
        #self.debug_run = False

        self.prot_dict = {
            FT_MODES[0]: TextMODE,
            FT_MODES[1]: BinMODE,
            FT_MODES[2]: AutoBinMODE,
            FT_MODES[3]: YappMODE,
            FT_MODES[4]: YappCMODE,
            FT_MODES[5]: DidaditMODE,
        }
        self.class_protocol = DefaultMODE(self)
        if self.param_protocol in self.prot_dict.keys():
            self.class_protocol = self.prot_dict[self.param_protocol](self)

        if self.dir == 'TX':
            if self._zip_paths:
                self._start_load_zip()
            elif opener is not None:
                self._start_load_opener()
            elif load_async:
                self._start_load()
            else:
                self.process_file()
                self.class_protocol.init_TX()
        else:
            self.e = self.class_protocol.init_RX()
            # self.debug_process_file()

    """
    def debug_process_file(self):
        try:
            with open('DEV_STUFF/Sally.exe', 'rb') as file:
                self.debug_raw_data = file.read()

        except PermissionError:
            print("DEBUG FILE INIT ERROR")
        self.debug_run = True

    """
    @staticmethod
    def _read_file(path: str):
        """ (data, crc, error) - reads block-wise, the CRC runs along """
        buf = bytearray()
        crc = 0
        try:
            with open(path, 'rb') as file:
                while True:
                    block = file.read(64 * 1024)
                    if not block:
                        break
                    buf += block
                    crc = get_crc(block, crc)
        except (OSError, ValueError) as e:
            return b'', 0, str(e)
        return bytes(buf), crc, ''

    def process_file(self):
        """ TX: read the file in this thread """
        data, crc, error = self._read_file(self.param_filename)
        self._set_loaded(data, crc, error)

    def _set_loaded(self, data: bytes, crc: int, error: str):
        self.raw_data = data
        self.raw_data_len = len(data)
        self.raw_data_crc = crc
        self._load_error = error
        if error:
            logger.warning(f"{self.log_prefix()} cannot read {self.param_filename!r}: {error}")
        if not data:
            self.e = True
        self._loaded.set()

    def _start_load(self):
        """ TX: size now, content and CRC in a worker thread (no file IO in the Tk thread) """
        try:
            self.raw_data_len = os.path.getsize(self.param_filename)
        except (OSError, ValueError) as e:
            self._set_loaded(b'', 0, str(e))
            return
        if not self.raw_data_len:
            self._set_loaded(b'', 0, 'empty file')
            return
        path = self.param_filename

        def work():
            data, crc, error = self._read_file(path)
            if path != self.param_filename:     # another file was chosen meanwhile
                return
            self._set_loaded(data, crc, error)

        threading.Thread(target=work, name='FT-TX-load', daemon=True).start()

    @staticmethod
    def _read_opened(opener, limit: int):
        """ (data, crc, error, mtime) of opener.open() (file area); more than limit bytes: error """
        buf = bytearray()
        crc = 0
        try:
            with opener.open() as fh:
                try:
                    mtime = os.fstat(fh.fileno()).st_mtime
                except io.UnsupportedOperation:
                    mtime = time.time()             # bytes in memory (ft_udb.BytesOpener): made now
                while True:
                    want = 64 * 1024
                    if limit:
                        want = min(want, limit + 1 - len(buf))      # never more than limit + 1 bytes
                    block = fh.read(want)
                    if not block:
                        break
                    buf += block
                    if limit and len(buf) > limit:
                        return b'', 0, f"larger than {limit} bytes", None
                    crc = get_crc(block, crc)
        except (OSError, ValueError) as e:
            return b'', 0, str(e), None
        return bytes(buf), crc, '', mtime

    def _start_load_opener(self):
        """ TX from the file area: size of the listing now, safe open and bounded read in a worker """
        opener, limit = self._opener, self._read_limit
        self.raw_data_len = int(getattr(opener, 'size', 0) or 0)
        if not self.raw_data_len:
            self._set_loaded(b'', 0, 'empty file')
            return
        if limit and self.raw_data_len > limit:
            self._set_loaded(b'', 0, f"larger than {limit} bytes")
            return

        def work():
            data, crc, error, mtime = self._read_opened(opener, limit)
            self.file_mtime = mtime
            self._set_loaded(data, crc, error)

        threading.Thread(target=work, name='FT-TX-load', daemon=True).start()

    def _start_load_zip(self):
        """ TX of a packed archive (F5.5): the file sizes as a first guess, the ZIP built in a worker """
        paths = self._zip_paths
        error = ft_zip.check(paths)
        if error:
            self._set_loaded(b'', 0, error)
            return
        try:
            self.raw_data_len = sum(os.path.getsize(p) for p in paths)
        except (OSError, ValueError) as e:
            self._set_loaded(b'', 0, str(e))
            return

        def work():
            data, error = ft_zip.pack(paths)
            self.file_mtime = time.time()       # never stat filename: it is only the name for the peer
            self._set_loaded(data, get_crc(data) if data else 0, error)

        threading.Thread(target=work, name='FT-TX-zip', daemon=True).start()

    def file_mtime_now(self):
        """ TX: modification time (opened file of the area, else the path), None if unknown """
        if self.file_mtime is not None:
            return self.file_mtime
        if self._opener is not None or self._zip_paths:
            return None             # never stat the path of an area file (it may be a link by now) / a ZIP name
        try:
            return os.path.getmtime(self.param_filename)
        except (OSError, ValueError):
            return None

    def file_dos_date(self) -> int:
        """ TX: modification time of the file as DOS ftime (#BIN# '$' field), 0 if unknown """
        mtime = self.file_mtime_now()
        if mtime is None:
            return 0
        try:
            return dos_ftime_encode(mtime)
        except (OSError, ValueError, OverflowError):
            return 0

    def send_success_line(self) -> bool:
        """
        TX #BIN#: send 'BIN-TX OK #<crc>' at the end? Not part of the protocol (Anhang A1.5);
        ft_cfg bin_tx_ok_line: 'on' / 'off' / 'auto' (not to a BBS or node: they read it as a command).
        """
        mode = load_ft_cfg().get('bin_tx_ok_line', 'auto')
        if mode in ('on', 'off'):
            return mode == 'on'
        conn = self.connection
        if conn is None:
            return True
        if getattr(conn, 'bbs_connection', None):
            return False
        entry = getattr(conn, 'user_db_ent', None)
        return getattr(entry, 'TYP', '') not in NO_REMOTE_STATION_TYPE

    def log_prefix(self) -> str:
        """ 'Port 1 (DW) CH 3 MD2RX>MD1TX FT Yapp RX:' (LOG_LEITFADEN: context first) """
        conn = self.connection
        return log_ctx(getattr(conn, 'port_id', None), getattr(conn, 'port_name', ''),
                       getattr(conn, 'ch_index', None), getattr(conn, 'my_call_str', ''),
                       safe_text(getattr(conn, 'to_call_str', ''), 12),
                       f"FT {self.param_protocol} {self.dir}")

    @property
    def is_loaded(self) -> bool:
        return self._loaded.is_set()

    def wait_loaded(self, timeout=None) -> bool:
        return self._loaded.wait(timeout)

    def ft_init(self):
        """ TX: set up the protocol (GUI: on OK). With load_async the setup runs in ft_crone
            when the file is loaded. """
        if self.connection is None:
            self.e = True
            return False
        if self.param_protocol not in self.prot_dict.keys():
            self.e = True
            return False
        if not self._loaded.is_set():
            self._init_pending = True
            self.e = False
            return True
        return self._ft_init_now()

    def _ft_init_now(self):
        self._init_pending = False
        if not self.raw_data:
            self.e = True
            return False
        self.param_PacLen = self.connection.parm_PacLen
        self.param_MaxFrame = self.connection.parm_MaxFrame
        self.class_protocol = self.prot_dict[self.param_protocol](self)
        self.class_protocol.init_TX()
        self.e = False
        return True

    # -- commands from other threads (GUI): carried out in the port thread (ft_crone)
    def request_abort(self):
        self._cmds.append(('abort', None))

    def request_pause(self):
        """ pause / resume (toggle), as ft_pause """
        self._cmds.append(('pause', None))

    def request_set_pause(self, on: bool, by: str = 'user'):
        """ pause on/off with an origin (DX mode), carried out in the port thread: see ft_set_pause """
        self._cmds.append(('set_pause', (bool(on), by)))

    def request_wait(self, seconds):
        self._cmds.append(('wait', max(0, int(seconds))))

    def _run_cmds(self):
        while self._cmds:
            cmd, value = self._cmds.popleft()
            if cmd == 'abort':
                if not self.done:
                    self.ft_abort()
            elif cmd == 'pause':
                if not self.done:
                    self.ft_pause()
            elif cmd == 'set_pause':
                if not self.done:
                    self.ft_set_pause(*value)
            elif cmd == 'wait':
                if self._pause_wait_saved:
                    self.tmp_param_wait = value     # paused: applies on resume (ft_switch_rnr)
                else:
                    self.param_wait = value

    def ft_init_rx(self):
        pass

    def ft_can_start(self):
        if self.connection is None:
            return False
        if self.pause:
            return False
        if not self.connection.get_tx_buff_len:
            return True
        return False

    def ft_can_stop(self):
        if not self.connection.get_tx_buff_len:
            return True
        return False

    def ft_flush_buff(self):
        if self.dir == 'TX' and self.tx_unsent is None:
            # what never went out: the history and the protocol log count the rest as sent otherwise
            conn = self.connection
            self.tx_unsent = len(self.ft_tx_buf or b'') + (int(conn.get_tx_buff_len or 0) if conn is not None else 0)
        self.ft_rx_buf = b''
        self.ft_tx_buf = bytearray()
        if self.connection is not None:
            self.connection.clear_tx_buff()

    def tx_done_bytes(self) -> int:
        """ TX: position reached in the file (with a resume offset); after an abort without what was flushed """
        unsent = self.tx_unsent if self.tx_unsent is not None else len(self.ft_tx_buf or b'')
        return max(0, int(self.raw_data_len or 0) - int(unsent))

    def ft_recover_buff(self):
        self.ft_tx_buf = bytearray(self.connection.get_tx_buff) + self.ft_tx_buf
        self.connection.clear_tx_buff()

    def ft_mode_wait_for_end(self):
        if self.connection is not None and (self.tx_chat or self._chat_sent):
            return                  # #BIN# chat of the operator still to go (_chat_tx)
        if self.rx_drain_left:
            if _now() - self._drain_at < self._drain_quiet:
                return              # the rest of the aborted file may still come (_drain)
            self._end_drain()
        if self.ft_can_stop():
            if self.rx_drain_dd:
                self._discard_on()  # DIDADIT: the link discards on, the transfer ends now
            self.ft_end()

    def ft_start(self):
        if not self.time_start:
            self.time_start = time.time()

    # RNR of the transfer (RX: send pause param_wait, pause of the operator or the DX mode). Core R43 (DEV-AX25
    # 673c29c4): the busy reason 'ft' of the link, next to the channel courtesy, the managed digi and the GUI
    # button; RR goes out only when the last reason goes. Before R43 the link had one flag and the last call won:
    # the end of the courtesy released our pause, our end released the RNR of the GUI button.
    def _ft_reasons(self):
        """ busy_reasons of the link (core R43), None: a core before R43 or a transport without them """
        reasons = getattr(self.connection, 'busy_reasons', None)
        return reasons() if callable(reasons) else None

    def _ft_holds(self) -> bool:
        """ the peer is held for this transfer: the reason 'ft' is set; before R43 the one RNR flag """
        reasons = self._ft_reasons()
        if reasons is not None:
            return FT_BUSY in reasons
        return bool(getattr(self.connection, 'is_RNR', False))

    def _ft_hold(self, on: bool):
        """ port thread: hold the peer for this transfer (RNR) or let it go. Core R43: only the reason 'ft'
            changes. Before R43 set_RNR/unset_RNR. A transport without RNR (NET/ROM L4 circuit) gets nothing. """
        on = bool(on)
        conn = self.connection
        set_busy = getattr(conn, 'set_busy', None)
        if callable(set_busy):
            set_busy(FT_BUSY, on)
        else:
            switch = getattr(conn, 'set_RNR' if on else 'unset_RNR', None)
            if not callable(switch):
                return
            if bool(getattr(conn, 'is_RNR', False)) != on:
                switch()
        self._rnr_by_ft = on

    def _release_rnr(self):
        """ end or abort: take back the RNR of this transfer - nobody else would (review R19f FT-S10).
            Core R43: the reason 'ft' only. Before R43 only an RNR that ft_rnr/ft_switch_rnr set. """
        self.can_rnr = False
        ours, self._rnr_by_ft = self._rnr_by_ft, False
        if self.connection is None:
            return
        if self._ft_reasons() is None:
            ours = ours and self._ft_holds()
        else:
            ours = self._ft_holds()
        if ours:
            self._ft_hold(False)
            logger.debug(f"{self.log_prefix()} RNR pause released at the end of the transfer")

    def yapp_pass_on(self) -> bool:
        """
        TX YAPP batch (F3.4), port thread: the next object in the queue of the link is the next file of
        the same batch, loaded and not ended: it takes over the running transfer (HD without SI).
        False: this file is the last one (the caller sends ET).
        """
        if self.yapp_batch is None or self.connection is None:
            return False
        queue = getattr(self.connection, 'ft_queue', None) or []
        nxt = queue[0] if queue else None
        if nxt is None or getattr(nxt, 'yapp_batch', None) is not self.yapp_batch:
            return False
        if nxt.dir != 'TX' or nxt.param_protocol not in YAPP_MODES or nxt.done or nxt.abort or nxt.e:
            return False
        if not nxt.is_loaded or not nxt.raw_data:
            return False            # still loading or unreadable: it starts a transfer of its own (SI)
        nxt.yapp_cont = True
        return True

    def _yapp_cont_unused(self):
        """ handed over by the previous file but ended before its HD: pass on again, else ET (receiver in RH) """
        if not self.yapp_cont or self.time_start or self.dir != 'TX':
            return
        self.yapp_cont = False
        if self.yapp_pass_on():
            return
        conn = self.connection
        if conn is None:
            return
        try:
            conn.send_data(YAPP_ET, file_trans=True)
        except Exception:
            # the link may be gone (disconnect): the receiver ends by its own timeout
            logger.warning(f"{self.log_prefix()} YAPP: ET after the skipped file not sent", exc_info=True)
        logger.info(f"{self.log_prefix()} YAPP: {self.param_filename!r} not sent, batch ended with ET")

    def ft_end(self):
        """
        End of the transfer. Every step is guarded on its own (Testwache R67, link end): one that fails (disk full
        for the history or the FT log, a file that cannot be closed) is logged and the others still run. The UDB
        fetch gate of the peer (_udb_end) is freed in any case, also when computing the result fails; before, a
        failing step kept it held until its 30 min net, also on the second try of ft_disconnected.
        """
        # self.debug_find_missing_data()
        step = self._end_step
        step('YAPP continuation', self._yapp_cont_unused)
        if self.class_protocol is not None:
            step('close file', self.class_protocol.close_file)     # RX: an unfinished file stays '.part'
        step('RNR', self._release_rnr)
        step('upload grant', share_upload.done_grant, getattr(self, 'upload_grant', None))
        step('question', ft_ask.close, getattr(self, 'ask_req', None))     # the question was still open
        self.ask_req = None
        if self.done:
            return
        result = 'ERROR'
        try:
            result = step('result', self._trace_result) or 'ERROR'
            step('FT log', trace_end, self, result)
            if FT_STATS is not None and self.history:      # not the RI placeholder (no transfer of its own)
                step('statistics', FT_STATS.count_end, self, result)
            if self.history:
                step('history', ft_history.record, self)
        finally:
            self.done = True
            self._udb_end(result)

    def _end_step(self, what: str, fn, *args):
        """ one step of ft_end: an exception is logged (throttled per step) and costs no other step """
        try:
            return fn(*args)
        except Exception as ex:
            log_throttled(logger, logging.ERROR, f'ft_end:{what}',
                          f"{self.log_prefix()} end of the transfer: {what} failed: {ex!r}")
            return None

    def _udb_end(self, result: str):
        """ UDB GET (S3f, ft_udb): the sender's gate is freed, a received user DB file goes into a preview """
        hook, self.end_hook = getattr(self, 'end_hook', None), None
        try:
            if callable(hook):
                hook()
            ft_udb.review_received(self, result)
        except Exception:               # noqa: the user DB side must never cost the end of a transfer
            logger.warning(f"{self.log_prefix()} UDB: end of the transfer not handled", exc_info=True)

    def _trace_result(self) -> str:
        """ result for the FT protocol log: DONE / ABORT / ERROR (+ reason of a refusal) """
        mode = self.class_protocol
        if self.abort or getattr(mode, 'abort', False):
            res = 'ABORT'
        elif self.e or getattr(mode, 'e', False):
            res = 'ERROR'
        else:
            res = 'DONE'
        reason = getattr(mode, 'reject_reason', '') or getattr(self, 'end_reason', '')
        return f"{res} ({reason})" if reason else res

    def _serve_ri(self):
        """ YAPP RI: queue the requested file as YAPP TX (it starts with SI), or answer NR; then this ends """
        spec, self.ri_spec = self.ri_spec, None
        self.history = False            # only the answer; the YAPP TX that follows gets its own entry
        conn = self.connection
        try:
            from cli.cli_commands.cli_cmd_share import serve_yapp_ri
            ft, reason = serve_yapp_ri(conn, spec)
        except Exception as ex:
            logger.warning(f"{self.log_prefix()} YAPP RI {spec!r} failed: {ex!r}", exc_info=True)
            ft, reason = None, 'Server error'
        if ft is None:
            logger.info(f"{self.log_prefix()} YAPP RI {safe_text(spec)!r} refused: {reason}")
            if conn is not None:
                conn.send_data(enc_nr(reason), file_trans=True)
        self.ft_end()

    def ft_abort(self, drain=True):
        """ To trigger from the outside (GUI); drain: RX #BIN# discards a rest the peer sends anyway """
        if self.pause:
            self.ft_pause()
        self.param_wait = 0
        self.abort = True
        self._release_rnr()
        if self.time_start:
            if drain:
                self._start_rx_drain()
            self.class_protocol.exec_abort()
            self._tx_abort_note()
            self.class_protocol.close_file()     # RX: an unfinished file stays '.part'
        elif self.class_protocol is not None and self.class_protocol.head_out():
            # F212-1: our head is out, the answer not in yet: the receiver may have said '#OK#' and waits for the
            # data. Ending in silence left it waiting; '#ABORT#' ends it (the end follows the empty buffer)
            self.class_protocol.exec_abort()
            self.class_protocol.close_file()
        else:
            self.ft_end()

    def _start_rx_drain(self):
        """
        RX #BIN# aborted by us: a sender that ignores '#ABORT#' (FBB BGET, live r42) sends the rest of the
        announced length anyway. Discard at most that rest (_drain) instead of showing binary data as QSO text
        and looking for headers in it. Ends at 'BIN-TX OK', after the rest or bin_abort_drain_s without data.
        Not after an abort of the peer (it stopped) and not with ft_cfg bin_abort_drain_s 0.
        DIDADIT: the blocks already on the way (L2 buffers of the nodes, live r42: 2.5 KB over two TNN; after our
        engine gave up on a bad link, FT-QSO1: one frame every 20-55 s until our ABORT block reaches the peer) are
        discarded, not timed (Koordination R42): up to the first text frame of the peer, the start of a new
        transfer or the end of the link - first here (_drain), after the end of the transfer by the link
        (SessionDiscard, ft_discard_rx).
        """
        if self.dir != 'RX' or self.rx_peer_abort:
            return
        quiet = int(load_ft_cfg().get('bin_abort_drain_s', 0) or 0)
        if self.param_protocol == FT_MODES[5]:
            if quiet > 0:
                self.rx_drain_dd = True
            return
        if self.param_protocol not in (FT_MODES[1], FT_MODES[2]):
            return
        # still to come: announced size - written (with a resume offset) - received but not written yet
        left = int(self.raw_data_len or 0) - int(self.rx_count or 0) - len(self.ft_rx_buf or b'')
        if quiet <= 0 or left <= 0:
            return
        self.rx_drain_left = left
        self._drain_quiet = quiet
        self._drain_at = _now()

    def _drain(self, frame: bytes) -> bytes:
        """ discards up to rx_drain_left bytes of the aborted file; returns the rest of the frame (QSO text) """
        if self.rx_drain_dd:
            if _ends_discard(frame):
                self._end_drain()   # the peer writes again or starts a new transfer: the blocks are through
                return frame
            self.rx_drained += len(frame)
            return b''
        if frame.lstrip(b'\r').startswith(b'BIN-TX OK'):
            self._end_drain()       # the closing line of the sender: it is done, the line is QSO text
            return frame
        n = min(len(frame), self.rx_drain_left)
        self.rx_drain_left -= n
        self.rx_drained += n
        self._drain_at = _now()
        if not self.rx_drain_left:
            self._end_drain()
        return frame[n:]

    def _end_drain(self):
        """ end of the discarding: one line in the log and one in the QSO window, with the bytes discarded """
        self.rx_drain_left = 0
        self.rx_drain_dd = False
        _discard_note(self.connection, self.rx_drained, self.log_prefix())

    def _discard_on(self):
        """ DIDADIT RX aborted, the transfer ends: the link discards on (SessionDiscard), with the count so far """
        self.rx_drain_dd = False
        conn = self.connection
        if conn is not None:
            conn.ft_discard = SessionDiscard(conn, self.rx_drained, self.log_prefix())

    def _tx_abort_note(self):
        """
        TX #BIN# aborted by us: a receiver that ignores '#ABORT#' (FBB BPUT, live r42) keeps waiting for the rest of
        the announced length and takes everything typed afterwards as file data; only a disconnect helps there.
        One QSO line with the bytes not sent tells the operator why the peer no longer answers.
        """
        if self.dir != 'TX' or self.param_protocol not in (FT_MODES[1], FT_MODES[2]):
            return
        unsent = int(self.raw_data_len or 0) - self.tx_done_bytes()
        if unsent <= 0:
            return
        logger.info(f"{self.log_prefix()} aborted, {unsent} bytes not sent")
        self._qso_note('ft_abort_tx_note', unsent)

    def _qso_note(self, key: str, *args):
        """ one line in the QSO window of the link (and the logbook), in the GUI language """
        _qso_note(self.connection, key, *args)

    def ft_pause(self):
        """ toggle of the operator (GUI button, CLI FT P): True = paused now """
        if self.pause:
            self.ft_set_pause(False, PAUSE_USER)
            return False
        return self.ft_set_pause(True, PAUSE_USER)

    def ft_set_pause(self, on: bool, by: str = PAUSE_USER) -> bool:
        """
        Port thread. Pause on/off with its origin (pause_by). True = changed.
        On: only a transfer that can pause (parm_can_pause) and is not paused yet (a pause keeps its origin).
        Off: the operator ('user') ends every pause; 'dx' ends only a DX pause (what the operator paused stays).
        RX: RNR to the peer and param_wait kept (ft_switch_rnr), both back on resume.
        """
        if by not in PAUSE_ORIGINS or self.class_protocol is None:
            return False
        if on:
            if self.pause or not self.class_protocol.parm_can_pause:
                return False
            self.pause = True
            self.pause_by = by
            self.class_protocol.exec_pause()
            return True
        if not self.pause or (by != PAUSE_USER and self.pause_by != by):
            return False
        self.pause = False
        self.pause_by = ''
        self.class_protocol.exec_resume()
        return True

    @property
    def stepwise(self) -> bool:
        """
        TX #BIN#: hand the file to the link in pieces of PacLen x MaxFrame when its buffer is empty, not
        all at once: with a send pause (param_wait), or on a transport without an own send buffer
        (connection.ft_stepwise, NET/ROM L4: its circuit queue must stay small, S7)
        """
        return bool(self.param_wait) or bool(getattr(self.connection, 'ft_stepwise', False))

    def ft_set_wait_timer(self):
        if self.param_wait:
            self.last_tx = self.param_wait + time.time()

    def ft_can_send(self):
        if self.pause:
            return False
        if self.param_wait:
            if self.last_tx < time.time():
                self.ft_set_wait_timer()
            else:
                return False
        if self.connection.is_tx_buff_empty:
            return True
        return False

    def ft_crone(self):
        if self._cmds:
            self._run_cmds()
        if self._init_pending and not self.done:
            if not self._loaded.is_set():
                return True         # TX: file still loading (load_async)
            if not self._ft_init_now():
                logger.warning(f"{self.log_prefix()} {self.param_filename!r} not sent: "
                               f"{self._load_error or 'empty file'}")
                self.ft_end()
        if not self.done and self._timed_out():
            self.ft_abort(drain=False)      # the peer was silent for long: no rest to wait for
        if self.done:
            if self.class_protocol is not None:
                del self.class_protocol
                self.class_protocol = None
            return False
        if self.pause:
            return True
        if not self.e:
            # Set RNR for RECV
            if self.dir != 'TX':
                self.ft_rnr()
            elif self._chat_tx():
                return True         # a 'SP\\-' chat frame goes out alone, file data waits
            return self.class_protocol.crone_mode()
        return False

    # -- #BIN# operator chat (Anhang A1.4)
    def send_chat(self, data: bytes) -> bool:
        """
        TX #BIN#: text of the operator while the file is sent, as 'SP\\-' frames of their own between
        the file data. False: no chat possible here (RX, YAPP, finished) - the caller drops the text as before.
        """
        if self.dir != 'TX' or self.param_protocol not in (FT_MODES[1], FT_MODES[2]) or self.done:
            return False
        max_len = max(1, min(CHAT_MAX_LEN, int(self.param_PacLen or CHAT_MAX_LEN) - len(CHAT_PREFIX) - 1))
        for line in to_cr(data).split(b'\r'):
            while line:
                self.tx_chat.append(CHAT_PREFIX + line[:max_len] + b'\r')
                line = line[max_len:]
        return True

    def _chat_tx(self) -> bool:
        """ True: file data must wait this round (a chat frame is being packed into a frame of its own) """
        conn = self.connection
        if conn is None or (not self.tx_chat and not self._chat_sent):
            return False
        if self.class_protocol is None or self.class_protocol.state not in (3, 4, 5, 9):
            return False            # not before the receiver's #OK# (it would not know the prefix yet)
        if conn.get_tx_buff_len:
            return self._chat_sent  # wait until the link packed what is there (chat must start a frame)
        if self._chat_sent:
            self._chat_sent = False
            if not self.tx_chat:
                return False
        chat = self.tx_chat.popleft()
        trace_frame(self, 'TX', chat)
        conn.send_data(chat, file_trans=True)
        self._chat_sent = True
        return True

    def _activity(self):
        if self._activity_at:
            self._activity_at = _now()

    def _timed_out(self) -> bool:
        """ no progress for activity_timeout_s (ft_cfg): True once, with a log line """
        now = _now()
        if not self._activity_at:           # first run as the active transfer of the connection
            self._activity_at = now
            self._activity_timeout = int(load_ft_cfg().get('activity_timeout_s', 0) or 0)
            return False
        conn = self.connection
        buf_len = conn.get_tx_buff_len if conn is not None else 0
        if buf_len < self._last_buf_len:    # the link got rid of data: progress (sending counts in ft_tx)
            self._activity_at = now
        self._last_buf_len = buf_len
        if self.pause or self.abort or not self._activity_timeout:
            self._activity_at = now
            return False
        limit = max(self._activity_timeout, 3 * int(self.param_wait or 0))
        if now - self._activity_at <= limit:
            return False
        logger.warning(f"{self.log_prefix()} no progress for {limit} s, transfer aborted "
                       f"(ft_cfg activity_timeout_s)")
        self._activity_at = now
        return True

    def ft_rnr(self):
        """ RX send pause (param_wait): hold the peer until last_tx, then let it go (reason 'ft', R43) """
        if self.connection is not None:
            if not self.param_wait:
                if self._ft_holds():
                    self._ft_hold(False)
                return
            if self._ft_holds():
                if self.last_tx < time.time():
                    self._ft_hold(False)
                    self.can_rnr = False
                return

            if self.can_rnr and self.last_tx > time.time():
                self._ft_hold(True)
                self.ft_set_wait_timer()
                return


    def ft_switch_rnr(self):
        """ RX pause (pause set) / resume (pause cleared): RNR to the peer, param_wait kept meanwhile """
        if self.connection is not None:
            self.can_rnr = False
            if self.pause:
                if not self._pause_wait_saved:
                    # F-c: kept even when an RNR of ft_rnr is already set (before: lost on resume)
                    self.tmp_param_wait = self.param_wait
                    self.param_wait = 0
                    self._pause_wait_saved = True
                self._ft_hold(True)         # F-a: ours, _release_rnr takes it back at the end or abort
            else:
                self._ft_hold(False)
                if self._pause_wait_saved:
                    self.param_wait = self.tmp_param_wait
                    self._pause_wait_saved = False
                self.last_tx = time.time()

    def ft_rx(self, data: b''):
        """ a received frame; False: not for the transfer (QSO text, e.g. 'SP\\-' chat) """
        trace_frame(self, 'RX', data)
        if self.ri_spec is not None:
            self._serve_ri()
            return True
        if self.rx_drain_left or self.rx_drain_dd:
            data = self._drain(bytes(data))
            if not data:
                return True
        if self.rx_frame is not None:
            # first frame (the one with the header): only the bytes after the header line
            # (AutoBIN) or from SI on (YAPP); text before the header is not file data
            if bytes(data) == self.rx_frame:
                data = self.rx_start
            self.rx_frame = None
            self.rx_start = b''
        elif self.param_protocol in (FT_MODES[1], FT_MODES[2]):
            kind = self._bin_frame(bytes(data))
            if kind == 'qso':
                return False
            if kind == 'skip':
                return True
        self.ft_rx_buf += data
        self._activity()
        return True
        # TODO Pause State (Auswertung der Pakete)
        # if self.pause:
        #     return True  # let CLI disabled
        # if self.debug_run:
        #     self.debug_input(data)

    """
    def debug_input(self, data):
        if self.debug_run:
            self.debug_last_frames.append(data)
            while len(self.debug_last_frames) > 3:
                del self.debug_last_frames[0]
            if self.debug_trigger:
                out = "\n++++ DEB INPUT ++++\n"
                c = 0
                for el in self.debug_last_frames:
                    out += f"Index: {c} > raw: {el}\n"
                    out += f"Index: {c} > hex: {el.hex()}\n\n"
                    c += 1
                out += "++++ DEB INPUT Ende++++\n\n"
                print(out)
                logger.debug(out)

    def debug_find_missing_data(self):
        if self.debug_run:
            c = 0
            for el in self.raw_data:
                if el != self.debug_raw_data[c]:
                    self.debug_trigger = True
                    out   = "\n++++ DEB TRIGGER ++++\n"
                    out += f"Index: {c}\n"
                    out += "RAW[c - 100:]\n"
                    out += f"raw: {self.raw_data[min(c - 100, c - len(self.raw_data)):]}\n\n"
                    out += f"debug: {self.debug_raw_data[min(c - 100, c - len(self.debug_raw_data)):len(self.raw_data)]}\n\n"
                    out += "HEX[c - 100:]\n"
                    out += f"raw.hex: {self.raw_data[min(c - 100, c - len(self.raw_data)):].hex()}\n\n"
                    out += f"debug.hex  : {self.debug_raw_data[min(c - 100, c - len(self.debug_raw_data)):len(self.raw_data)].hex()}\n\n"
                    out += "\n++++ DEB TRIGGER ENDE ++++\n\n"
                    print(out)
                    logger.debug(out)
                c += 1
    """

    def _bin_frame(self, frame: bytes) -> str:
        """
        #BIN# (Anhang A1), elements are frames of their own: 'data' (for the protocol),
        'skip' (handled here) or 'qso' (text for the QSO window).
        """
        line = frame.strip(b'\r')
        if self.dir == 'RX':
            if line == b'#ABORT#':
                self.rx_peer_abort = True       # counts only as a frame of its own, never inside the data
                self._activity()
                return 'skip'
            if is_chat_frame(frame):
                return 'qso'                    # operator chat of the sender
            return 'data'
        # TX: the receiver's answers; any other text of the peer is QSO (text never aborts)
        if line.startswith(b'#OK#') or line.startswith(b'#NO#') or line == b'#ABORT#':
            return 'data'
        return 'qso'

    def ft_tx(self, data):
        trace_frame(self, 'TX', data)
        self.connection.send_data(data, file_trans=True)
        self._activity()

    def get_ft_infos(self):
        time_spend = (time.time() - self.time_start)
        time_spend = datetime.timedelta(seconds=time_spend)
        if self.dir == 'TX':
            data_in_buf = len(self.ft_tx_buf) + self.connection.get_tx_buff_len
            data_sendet = self.raw_data_len - data_in_buf
            time_remaining, baud_rate, percentage_completion = calculate_time_remaining(time_spend,
                                                                                        self.raw_data_len,
                                                                                        data_sendet)

            return percentage_completion, self.raw_data_len, data_sendet, time_spend, time_remaining, baud_rate

        time_remaining, baud_rate, percentage_completion = calculate_time_remaining(time_spend,
                                                                                    self.raw_data_len,
                                                                                    self.rx_count)
        return percentage_completion, self.raw_data_len, self.rx_count, time_spend, time_remaining, baud_rate

    def get_ft_info_percentage(self):
        if self.dir == 'TX':
            data_in_buf = len(self.ft_tx_buf) + self.connection.get_tx_buff_len
            data_sendet = self.raw_data_len - data_in_buf
            return round(calculate_percentage(self.raw_data_len, data_sendet), 1)
        else:
            return round(calculate_percentage(self.raw_data_len, self.rx_count), 1)

    def get_ft_info_status(self):
        yapp_state = ''
        engine = self.class_protocol.yapp or getattr(self.class_protocol, 'engine', None)    # YAPP / DIDADIT
        if engine is not None and engine.state:
            yapp_state = f" - {engine.state}"
        if self.abort or self.class_protocol.abort:
            return 'ABORT' + yapp_state
        if self.e or self.class_protocol.e:
            return 'ERROR' + yapp_state
        if self.done:
            return 'DONE' + yapp_state
        if self.pause:
            return 'PAUSE' + yapp_state
        if not self.class_protocol.state:
            return 'WAIT' + yapp_state
        if not self.time_start:
            return 'INIT' + yapp_state
        return self.dir + yapp_state

    def get_ft_active_status(self):
        """ FT-Manager Buttons de/activate """
        if self.abort or self.class_protocol.abort:
            return False
        if self.e or self.class_protocol.e:
            return False
        if self.done:
            return False
        # if not self.time_start:
        #     return False
        return True

    def get_ft_can_pause(self):
        return self.class_protocol.parm_can_pause


def _link_busy(conn) -> bool:
    """ engine host (YAPP, DIDADIT): our bytes still wait in the link buffer or are not acknowledged yet (the peer
        can not answer, the protocol timer does not run): L2 I frames (get_unACK_buff_len) or, over a NET/ROM
        circuit, L4 frames (l4_unacked of the L4 session, FT-F2 R42) """
    return bool(conn is not None and (conn.get_tx_buff_len or getattr(conn, 'get_unACK_buff_len', 0)
                                      or getattr(conn, 'l4_unacked', 0)))


def _link_moved(holder, conn) -> bool:
    """ engine host: the peer acknowledged our frames since the last call (unacknowledged L2 or L4 frames went down).
        Only acknowledgements count: our own repeat that L2 takes from its buffer would otherwise reset the time
        without progress. With RNR or no N(R) forever it stays False, then the holds of the engine end after
        HEARD_MAX Tc (Security review FT-F2 S1). """
    if conn is None:
        return False
    now = (getattr(conn, 'get_unACK_buff_len', 0) or 0) + (getattr(conn, 'l4_unacked', 0) or 0)
    last = getattr(holder, '_moved_last', None)
    holder._moved_last = now
    return last is not None and now < last


def _link_heard(holder, conn) -> bool:
    """ engine host: the peer's L2 sent a frame (any: I, RR/RNR/REJ, poll) since the last call (FT-F2) """
    count = getattr(conn, 'rx_frame_count', None) if conn is not None else None
    if count is None or count == getattr(holder, '_heard_count', None):
        return False
    holder._heard_count = count
    return True


class DefaultMODE(object):
    def __init__(self, ft_root):
        self.ft_root: FileTransport = ft_root
        self.connection = ft_root.connection
        self.ft_root.ft_tx_buf = bytearray(self.ft_root.raw_data)
        self.filename = tx_name(self.ft_root.param_filename)
        self.state_tab = {}
        self.state = 0
        self.header = b''
        self.e = True  # No Prot set
        self.start = False
        self.abort = False
        self.parm_can_pause = False
        self.yapp = None
        self.file = None            # RX: ft_rx_guard.RxFile
        self.reject_reason = ''     # RX: why the transfer was refused ('' = not refused)

    def init_TX(self):
        pass

    def init_RX(self):
        return False

    def peer_call(self):
        """ the peer for log lines: the trusted L2 call, or the unverified text call """
        trusted, calls = peer_calls(self.ft_root.connection)
        if trusted:
            return trusted
        if is_guest(self.ft_root.connection):
            return f"{'/'.join(calls) or '?'} (telnet guest, unconfirmed)"
        return f"{'/'.join(calls) or '?'} (unverified)"

    def _name(self) -> str:
        """ the file name for log lines (foreign text: printable, limited) """
        return repr(safe_text(self.filename, 80))

    def _log_refused(self, size, reason):
        tag = self.ft_root.log_prefix()
        who = self.peer_call()
        what = 'transfer' if size is None and not self.filename else f"file {self._name()} ({size} bytes)"
        # once a minute per peer and reason (DEV-Security R40 SOLL-2: a peer cannot flood the log)
        key = ('ft_refused', who, reason == REASON_DENIED)
        if reason == REASON_DENIED:
            log_throttled(logger, logging.WARNING, key,
                          f"{tag} {what} from {who} refused "
                          f"(policy). To allow: rx_policy='always' (local setting ft_cfg.rx_policy) "
                          f"or add the call to ft_cfg rx_allow_calls (only the L2 call of a direct "
                          f"connection counts; 'known' is a convenience filter, no authentication)")
        else:
            log_throttled(logger, logging.WARNING, key, f"{tag} {what} from {who} refused: {reason}")

    def accept_rx(self, size=None, cfg=None, ask=True):
        """
        RX policy for the peer (and the announced size). False: self.reject_reason is set.
        None: rx_policy 'ask', the operator has not answered yet (ft_ask); the protocol waits and calls again.
        ask=False (YAPP SI, nothing known yet): an open question counts as yes, it is asked with the header.
        An upload granted by the file area (share_upload, S5b) replaces the policy by the grant.
        """
        cfg = load_ft_cfg() if cfg is None else cfg
        grant = share_upload.take_grant(self.ft_root)
        if grant is not None:
            reason = self._upload_reason(cfg, size, grant)
            if reason:
                self.reject_reason = reason
                self._log_refused(size, f"{reason} (upload, limit {grant.max_bytes} bytes)")
                share_upload.done_grant(grant)
                return False
            return True
        trusted, calls = peer_calls(self.ft_root.connection)
        accept, reason = decide_rx(cfg, trusted, size, calls)
        if accept is None:
            if not ask:
                return True
            accept, reason = self._ask(cfg, size, trusted)
            if accept is None:
                return None
        if not accept:
            self.reject_reason = reason
            self._log_refused(size, reason)
        return accept

    def _ask(self, cfg, size, trusted):
        """ rx_policy 'ask': (None, '') while open, else (accept, reason); a timeout is rx_policy_headless """
        root = self.ft_root
        req = getattr(root, 'ask_req', None)
        if req is None:
            conn = root.connection
            req = ft_ask.request(call=getattr(conn, 'to_call_str', '') or trusted, direct=bool(trusted),
                                 name=root.param_filename or getattr(self, 'filename', ''), size=size, proto=root.param_protocol,
                                 ch_index=getattr(conn, 'ch_index', 0), port_id=getattr(conn, 'port_id', -1),
                                 timeout_s=cfg.get('rx_ask_timeout_s', ft_ask.DEFAULT_TIMEOUT_S),
                                 guest=is_guest(conn))
            if req is None:
                return headless_decision('ask', base_call(trusted), cfg)
            root.ask_req = req
        if req.decision is None and not req.expired():
            root._activity()            # waiting for the operator is no stall
            return None, ''
        ft_ask.close(req)
        root.ask_req = None
        if req.decision is None:
            logger.info(f"{root.log_prefix()} no answer to the accept question in {req.timeout_s} s, "
                        f"rx_policy_headless decides")
            return headless_decision('ask', base_call(trusted), cfg)
        if req.decision:
            return True, ''
        return False, REASON_DENIED

    def _batch_ok(self, cfg, size) -> bool:
        """ limits per transfer: number of files and announced bytes (YAPP batch) """
        root = self.ft_root
        max_files = cfg.get('rx_batch_max_files', 0)
        max_kb = cfg.get('rx_batch_max_kb', 0)
        if (max_files and root.rx_batch_files >= max_files) or \
                (max_kb and root.rx_batch_bytes + max(size, 0) > max_kb * 1024):
            self.reject_reason = REASON_BATCH
            self._log_refused(size, f"{REASON_BATCH} ({root.rx_batch_files} files, "
                                    f"{root.rx_batch_bytes} bytes in this transfer)")
            return False
        return True

    def open_file(self, resumable=False, resume_back=0):
        """
        RX: policy, size and batch limits, safe name, '.part' file. False: self.reject_reason is set.
        resumable: the sender can continue (#BIN# '?'): the partial file goes to the resume store, an
        earlier one of the same station and file is continued (self.file.resume_offset > 0).
        """
        self.e = True
        self.close_file()
        cfg = load_ft_cfg()
        size = self.ft_root.raw_data_len        # announced by the header: exact (0 = empty file)
        grant = share_upload.take_grant(self.ft_root)
        if grant is not None:
            return self.accept_rx(size, cfg) and self._open_upload(cfg, size, grant)
        accept = self.accept_rx(size, cfg)
        if accept is None:
            self.e = False
            return None                 # asking the operator: the protocol waits and opens again
        if not accept or not self._batch_ok(cfg, size):
            return False
        trusted, _calls = peer_calls(self.ft_root.connection)
        if resumable and cfg.get('rx_resume') and trusted:
            rx_file = ResumableRxFile(cfg, self.filename, size, trusted, self.ft_root.param_protocol,
                                      self.ft_root.rx_header_date, self.ft_root.rx_header_crc, resume_back)
        else:
            rx_file = RxFile(cfg, self.filename, size)
        return self._opened(rx_file, size)

    def _upload_reason(self, cfg, size, grant) -> str:
        """ '' if the granted upload may come (one file, the granted call, not denied, size), else why not """
        trusted, calls = peer_calls(self.ft_root.connection)
        deny = cfg.get('rx_deny_calls', [])
        if grant.used:
            return REASON_BATCH                     # one file per upload command
        if share_upload.call_dir_name(trusted) != grant.call or \
                any(base_call(c) in deny for c in (trusted,) + tuple(calls) if base_call(c)):
            return REASON_DENIED
        if size is not None and (size < 0 or size > grant.max_bytes):
            return REASON_SIZE
        return ''

    def _open_upload(self, cfg, size, grant) -> bool:
        """
        RX granted by the file area command PUT (share_upload, S5b): one file into the quarantine of the
        uploader, with the limit of the grant instead of the reception rule (accept_rx). No resume.
        """
        grant.used = True
        rx_file = share_upload.UploadRxFile(cfg, self.filename, size, grant)
        if not self._opened(rx_file, size):
            share_upload.done_grant(grant)
            return False
        logger.info(f"{self.ft_root.log_prefix()} upload of {grant.call} goes to the quarantine "
                    f"(a sysop releases it into the file area)")
        return True

    def _opened(self, rx_file, size) -> bool:
        reason = rx_file.open()
        if reason:
            self.reject_reason = reason
            self._log_refused(size, reason)
            return False
        self.file = rx_file
        self.filename = rx_file.name
        self.ft_root.rx_count = getattr(rx_file, 'resume_offset', 0)
        self.ft_root.rx_crc = getattr(rx_file, 'resume_crc', 0)
        self.ft_root.rx_batch_files += 1
        self.ft_root.rx_batch_bytes += size
        self.e = False
        logger.info(f"{self.ft_root.log_prefix()} receiving {rx_file.name!r} ({size} bytes) "
                    f"from {self.peer_call()}"
                    + (f", continued at byte {self.ft_root.rx_count}" if self.ft_root.rx_count else ''))
        return True

    def write_file(self, data: bytes) -> bool:
        if self.file is None or not self.file.write(data):
            return False
        self.ft_root.rx_count += len(data)
        self.ft_root.rx_crc = get_crc(data, self.ft_root.rx_crc)
        return True

    def drop_unused_resume(self):
        """
        RX: the transfer ends right after our resume offer, before any new byte: the sender did not take
        it (CRC differs, no resume support). Offering the fragment again would end the same way again and
        again (spec YAPP example 1, Anhang A1.3) - next time from the start.
        """
        rx_file = self.file
        if rx_file is not None and getattr(rx_file, 'resume_offset', 0) and rx_file.received == rx_file.resume_offset:
            logger.info(f"{self.ft_root.log_prefix()} file {self._name()}: resume not taken by the peer, "
                        f"the partial file will not be offered again")
            rx_file.forget()

    def close_file(self):
        """ stop receiving, an incomplete file stays '<name>.part' """
        if self.file is not None:
            self.file.close()
            self.file = None

    def finish_file(self):
        """ complete: '<name>.part' -> '<name>' (never overwrites); not stored (e.g. disk full at the last
            flush): ERROR, the partial file stays """
        if self.file is not None:
            final = self.file.finalize()
            if not final:
                self.e = True
                logger.warning(f"{self.ft_root.log_prefix()} file {self._name()}: cannot store "
                               f"({getattr(self.file, 'error', '') or 'incomplete'})")
            if final:
                self.final_path = final     # history (ft_history): 'show file'
            if final and self.ft_root.rx_file_mtime:
                try:
                    os.utime(final, (time.time(), self.ft_root.rx_file_mtime))     # date from the header
                except (OSError, ValueError, OverflowError):
                    pass
            if final:
                logger.info(f"{self.ft_root.log_prefix()} {os.path.basename(final)!r} complete "
                            f"({self.file.received} bytes) from {self.peer_call()}")
            self.file = None

    def check_abort(self) -> bool:
        """
        #BIN#: did the peer abort? RX: only '<CR>#ABORT#<CR>' as a frame of its own (FileTransport
        _bin_frame) - the same bytes inside the file data are data. TX: an '#ABORT#' line of the receiver.
        """
        root = self.ft_root
        if root.dir == 'RX':
            if root.rx_peer_abort:
                self.peer_abort()
                return True
            return False
        if root.ft_rx_buf and b'#ABORT#' in bytes(root.ft_rx_buf).split(b'\r'):
            self.peer_abort()
            return True
        return False

    def mode_tx_end_wait(self):
        """
        TX #BIN#, state 9: the file is in the link buffer (mode_tx_data hands it over at once), the transfer ends
        when the buffer is empty. An '#ABORT#' of the receiver still stops it here: before, nobody read it in
        this state and the rest of the file went out, as QSO text at the receiver (FT bug hunt r42, live).
        """
        if not self.abort:
            self.check_abort()
        self.ft_root.ft_mode_wait_for_end()

    def peer_abort(self):
        """ the peer aborted: stop, no '#ABORT#' back (it is gone already); RX keeps the partial file """
        self.ft_root.ft_flush_buff()
        self.drop_unused_resume()
        self.close_file()
        logger.info(f"{self.ft_root.log_prefix()} file {self._name()}: transfer aborted by the peer")
        self.abort = True
        self.state = 9

    def header_line(self):
        """
        RX: the header line of the transfer. From ft_rx_header_lookup (the buffer then holds only
        the bytes after it); otherwise the first buffered data is taken as the header (old way).
        None: nothing received yet.
        """
        if self.ft_root.rx_header:
            return self.ft_root.rx_header
        if not self.ft_root.ft_rx_buf:
            return None
        header, self.ft_root.ft_rx_buf = self.ft_root.ft_rx_buf, b''
        return header

    def reject_rx(self):
        """ AutoBIN/BIN negative answer (#NO#<reason>, DK4NB #BIN# protocol 2.1), transfer ends """
        self.e = False
        self.abort = True
        self.ft_root.ft_rx_buf = b''
        self.send_data(f'#NO#{self.reject_reason or "Not accepted"}\r'.encode('ASCII', 'replace'))
        self.state = 9

    def crone_mode(self):
        if not self.e:
            if self.state in self.state_tab:
                self.state_tab[self.state]()
                # self.ft_root.ft_rx_buf = b''
                return True
        self.e = True
        return False

    def send_data(self, data):
        self.ft_root.ft_tx(data=data)

    def header_lead(self) -> bytes:
        """
        #BIN# header: a CR before it only when our last text on the link left the line open (spec '<CR>#BIN#').
        A BBS waiting for the header takes the empty line as input: FBB (BPUT) left the upload for its prompt
        and read '#BIN#...' as a command (FT bug hunt r42, live against MD2BBS). Our text is known on links we
        set up (fwd_connect notes it, at the time the header goes); on links the peer set up the CR stays (the
        CLI prompt before a share download ends without CR).
        """
        conn = self.ft_root.connection
        if conn is None or getattr(conn, 'is_incoming_conn', True):
            return b'\r'
        return b'\r' if fwd_state(conn).tx_tail else b''

    def exec_abort(self):
        pass

    def head_out(self) -> bool:
        """ TX: our head went out and we wait for the receiver's answer (no data yet): an abort must tell it """
        return False

    def exec_pause(self):
        pass

    def exec_resume(self):
        """ end of a pause (ft_set_pause): RX takes back RNR and param_wait; TX goes on by itself """
        if self.ft_root.dir != 'TX':
            self.ft_root.ft_switch_rnr()

    def start_ft(self):
        self.ft_root.ft_start()
        self.state_tab[self.state]()


class TextMODE(DefaultMODE):
    def init_TX(self):
        self.state_tab = {
            0: self.mode_wait_for_start,
            1: self.mode_s1,  # W/O Wait / direct to tx_buff
            2: self.mode_s2,  # With wait handling
            3: self.ft_root.ft_mode_wait_for_end,
        }
        self.state = 0
        self.e = False
        self.parm_can_pause = True

    def mode_wait_for_start(self):
        self.start = True
        if self.ft_root.ft_can_start():
            if self.ft_root.stepwise:
                self.state = 2
            else:
                self.state = 1
            self.start_ft()

    def mode_s1(self):
        self.send_data(bytes(self.ft_root.ft_tx_buf))
        self.ft_root.ft_tx_buf = bytearray()
        self.state = 3
        return True

    def mode_s2(self):
        """ :returns doesn't matter """
        if not self.ft_root.stepwise:
            self.state = 1
        if self.ft_root.ft_can_send():
            tmp_len = self.ft_root.param_PacLen * self.ft_root.param_MaxFrame
            if len(self.ft_root.ft_tx_buf) < tmp_len:
                tmp = bytes(self.ft_root.ft_tx_buf)
                tmp_len = len(tmp)
                # self.ft_root.done = True
                self.state = 3
            else:
                tmp = bytes(self.ft_root.ft_tx_buf[:tmp_len])
            self.send_data(tmp)
            del self.ft_root.ft_tx_buf[:tmp_len]
            return True
        return True

    def exec_abort(self):
        self.ft_root.ft_flush_buff()
        self.send_data(b'\r#ABORT#\r')
        self.abort = True
        self.state = 3

    def exec_pause(self):
        # if self.state == 3:
        self.ft_root.ft_recover_buff()
        self.state = 0


class AutoBinMODE(DefaultMODE):
    def init_TX(self):
        # self.ft_root.ft_tx_buf = bytes(self.ft_root.data)
        self.state_tab = {
            0: self.mode_wait_for_free_tx_buf,
            1: self.mode_init,
            2: self.mode_init_resp,
            3: self.mode_tx_data,
            4: self.mode_tx_data_steps,
            5: self.mode_tx_end_resp,
            6: self.mode_pause,
            9: self.mode_tx_end_wait,
        }
        # extended #BIN# header (Anhang A1.2): '$' = DOS date of the file
        self.filename = autobin_name(self.filename)
        # '?': we can continue where the receiver stopped (#OK#name#$n#crc); the leading CR: header_lead()
        self.header = build_bin_header(self.ft_root.raw_data_len, self.ft_root.raw_data_crc,
                                               self.ft_root.file_dos_date(), self.filename, resume=True)
        self.state = 0
        self.e = False
        self.parm_can_pause = True

    def init_RX(self):
        # the file is opened after the policy check in _mode_init_rx (connection known there)
        self.state_tab = {
            0: self._mode_init_rx,
            1: self._mode_rx_data,
            8: self.exec_abort,
            9: self.ft_root.ft_mode_wait_for_end,
        }
        self.state = 0
        self.e = False
        self.parm_can_pause = True
        return self.e

    def mode_wait_for_free_tx_buf(self):
        self.start = True
        if self.ft_root.ft_can_start():
            self.state = 1

    def mode_init(self):
        self.send_data(self.header_lead() + self.header)
        self.state = 2

    def head_out(self) -> bool:
        return self.ft_root.dir == 'TX' and self.state == 2

    def _mode_init_rx(self):
        header = self.header_line()
        if header is None:
            return
        if check_autobin(header):
            self.start = True
            # with '?' into the resume store: AutoBIN or later DIDADIT (ft_resume.adopt) may continue it
            opened = self.open_file(resumable=self.ft_root.rx_peer_resume)
            if opened is None:
                return                  # accept question open: no #OK# yet, this state runs again
            if not opened:
                self.reject_rx()
                return
            self.state = 1
            if self.ft_root.rx_count:
                # resume (Anhang A1.3 (3)): we have n bytes with this CRC; the sender checks it
                name = self.filename.encode('ASCII', 'replace')
                self.send_data(b'#OK#%s#$%d#%d\r' % (name, self.ft_root.rx_count, self.ft_root.rx_crc))
            else:
                self.send_data(b'#OK#\r')
            self.start_ft()
        else:
            self.e = True
            self.state = 9

    def _mode_rx_data(self):
        if not self.check_abort():
            if self.ft_root.ft_rx_buf:
                self.ft_root.can_rnr = True
                length = min(
                    self.ft_root.raw_data_len - self.ft_root.rx_count,
                    len(self.ft_root.ft_rx_buf))
                if not self.write_file(self.ft_root.ft_rx_buf[:length]):
                    self.exec_abort()
                    return
                self.ft_root.ft_rx_buf = self.ft_root.ft_rx_buf[length:]
                if self.ft_root.rx_count == self.ft_root.raw_data_len:
                    """ END """
                    # self.state = 2
                    crc = self.ft_root.rx_crc
                    if self.ft_root.rx_header_crc is None or crc == self.ft_root.rx_header_crc:
                        self.finish_file()
                    else:
                        # damaged on the way: keep '<name>.part', it must not get the final name
                        part = os.path.basename(self.file.part_path) if self.file is not None else ''
                        logger.warning(f"{self.ft_root.log_prefix()} file {self._name()}: CRC mismatch "
                                       f"(header={self.ft_root.raw_data_crc} received={crc}), kept as {part!r}")
                        if hasattr(self.file, 'forget'):
                            self.file.forget()      # never continue a damaged partial file
                        self.close_file()
                    self.state = 9
                    self.ft_root.can_rnr = False

    def mode_init_resp(self):
        if self.ft_root.ft_rx_buf:
            lines = self.ft_root.ft_rx_buf.split(b'\r')
            self.ft_root.ft_rx_buf = b''
            lines = [x for x in lines if x != b'']
            for line in lines:
                if line == b'#ABORT#':
                    self.peer_abort()
                    return
                answer = parse_ok_answer(line)
                if answer is None:
                    continue
                kind, value, crc = answer
                if kind == 'no':
                    # receiver refuses (DK4NB #BIN# protocol 2.1): end without #ABORT#
                    logger.warning(f"{self.ft_root.log_prefix()} file {self._name()} refused by the peer: "
                                   f"{safe_text(value)!r}")
                    self.abort = True
                    self.state = 9
                    return
                if value and not self._tx_resume(value, crc):
                    self.exec_abort()
                    return
                if self.ft_root.stepwise:
                    self.state = 4
                else:
                    self.state = 3
                self.start_ft()
                return

    def _tx_resume(self, offset: int, crc) -> bool:
        """
        receiver offers resume (Anhang A1.3 (3)): it has <offset> bytes with CRC <crc>. True: continue
        there; False: not our bytes (or nonsense) - abort, a broken fragment must not be completed.
        """
        root = self.ft_root
        buf = root.ft_tx_buf
        if not 0 < offset < len(buf) or len(buf) != root.raw_data_len or get_crc(bytes(buf[:offset])) != crc:
            logger.warning(f"{root.log_prefix()} file {self._name()}: resume offer at byte {offset} does not "
                           f"match our file (CRC), transfer aborted - the receiver should delete its fragment")
            return False
        del buf[:offset]
        logger.info(f"{root.log_prefix()} file {self._name()}: continued at byte {offset} (resume)")
        return True

    def mode_tx_data(self):
        if not self.check_abort():
            self.send_data(bytes(self.ft_root.ft_tx_buf))
            self.ft_root.ft_tx_buf = bytearray()
            self.state = 5
            return True

    def mode_tx_data_steps(self):
        if not self.check_abort():
            if self.ft_root.ft_can_send():
                tmp_len = self.ft_root.param_PacLen * self.ft_root.param_MaxFrame
                if len(self.ft_root.ft_tx_buf) < tmp_len:
                    tmp = bytes(self.ft_root.ft_tx_buf)
                    tmp_len = len(tmp)
                    # self.ft_root.done = True
                    self.state = 5
                else:
                    tmp = bytes(self.ft_root.ft_tx_buf[:tmp_len])
                self.send_data(tmp)
                del self.ft_root.ft_tx_buf[:tmp_len]

    def mode_tx_end_resp(self):
        """ END """
        if self.ft_root.send_success_line():
            self.send_data(f'\rBIN-TX OK #{int(self.ft_root.raw_data_crc)}\r\r'.encode('ASCII'))
        self.state = 9
        """
        if self.ft_root.ft_rx_buf:
            lines = self.ft_root.ft_rx_buf.split(b'\r')
            self.ft_root.ft_rx_buf = b''
            if lines[-1] == b'#OK#':
                # self.send_data(b'BIN-TX OK #25059\r')
                self.send_data(f'BIN-TX OK #{int(self.ft_root.raw_data_crc)}\r'.encode('ASCII'))
                self.state = 9
            elif b'#ABORT#' in lines:
                self.exec_abort()
        """

    def mode_pause(self):
        if self.ft_root.ft_can_start():
            if self.ft_root.stepwise:
                self.state = 4
            else:
                self.state = 3

    def exec_abort(self):
        self.ft_root.ft_flush_buff()
        self.send_data(b'\r#ABORT#\r')
        self.abort = True
        self.state = 9

    def exec_pause(self):
        if self.ft_root.dir != 'TX':
            self.ft_root.ft_switch_rnr()    # F-b: RX pause = RNR (state 6 exists only in the TX automaton)
            return
        self.state = 6
        self.ft_root.ft_recover_buff()


class BinMODE(DefaultMODE):
    def init_TX(self):
        # self.ft_root.ft_tx_buf = bytes(self.ft_root.data)
        self.state_tab = {
            0: self.mode_wait_for_free_tx_buf,
            1: self.mode_init,
            2: self.mode_init_resp,
            3: self.mode_tx_data,
            4: self.mode_tx_data_steps,
            5: self.mode_tx_end_resp,
            6: self.mode_pause,
            9: self.mode_tx_end_wait,
        }
        # extended #BIN# header (Anhang A1.2): '$' = DOS date of the file
        self.filename = autobin_name(self.filename)
        # the leading CR: header_lead()
        self.header = build_bin_header(self.ft_root.raw_data_len, self.ft_root.raw_data_crc,
                                               self.ft_root.file_dos_date(), self.filename)
        self.state = 0
        self.e = False
        self.parm_can_pause = True

    def init_RX(self):
        self.state_tab = {
            0: self.mode_init_rx,
            1: self.mode_rx_data,
            8: self.exec_abort,
            9: self.ft_root.ft_mode_wait_for_end,
        }
        self.state = 0
        self.e = False
        self.parm_can_pause = True
        return self.e

    def mode_wait_for_free_tx_buf(self):
        self.start = True
        if self.ft_root.ft_can_start():
            self.state = 1

    def mode_init(self):
        self.send_data(self.header_lead() + self.header)
        # self.state = 2
        if self.ft_root.stepwise:
            self.state = 4
        else:
            self.state = 3
        self.start_ft()

    def mode_init_rx(self):
        header = self.header_line()
        if header is None:
            return
        if check_autobin(header):
            self.start = True
            opened = self.open_file()
            if opened is None:
                return                  # accept question open: no #OK# yet, this state runs again
            if not opened:
                self.reject_rx()
                return
            self.state = 1
            self.send_data(b'#OK#\r')
            self.start_ft()
        else:
            self.e = True
            self.state = 9

    def mode_rx_data(self):
        if not self.check_abort():
            if self.ft_root.ft_rx_buf:
                self.ft_root.can_rnr = True
                length = min(
                    self.ft_root.raw_data_len - self.ft_root.rx_count,
                    len(self.ft_root.ft_rx_buf))
                if not self.write_file(self.ft_root.ft_rx_buf[:length]):
                    self.exec_abort()
                    return
                self.ft_root.ft_rx_buf = self.ft_root.ft_rx_buf[length:]
                if self.ft_root.rx_count == self.ft_root.raw_data_len:
                    """ END """
                    # self.state = 2
                    # #BIN#<len> has no CRC: nothing to compare
                    self.finish_file()
                    self.state = 9
                    self.ft_root.can_rnr = False

    def mode_init_resp(self):
        pass

    def mode_tx_data(self):
        if not self.check_abort():
            self.send_data(bytes(self.ft_root.ft_tx_buf))
            self.ft_root.ft_tx_buf = bytearray()
            self.state = 5
            return True

    def mode_tx_data_steps(self):
        if not self.check_abort():
            if self.ft_root.ft_can_send():
                tmp_len = self.ft_root.param_PacLen * self.ft_root.param_MaxFrame
                if len(self.ft_root.ft_tx_buf) < tmp_len:
                    tmp = bytes(self.ft_root.ft_tx_buf)
                    tmp_len = len(tmp)
                    # self.ft_root.done = True
                    self.state = 5
                else:
                    tmp = bytes(self.ft_root.ft_tx_buf[:tmp_len])
                self.send_data(tmp)
                del self.ft_root.ft_tx_buf[:tmp_len]

    def mode_tx_end_resp(self):
        """ END """
        self.state = 9

    def mode_pause(self):
        if self.ft_root.ft_can_start():
            if self.ft_root.stepwise:
                self.state = 4
            else:
                self.state = 3

    def exec_abort(self):
        self.ft_root.ft_flush_buff()
        self.send_data(b'\r#ABORT#\r')
        self.abort = True
        self.state = 9

    def exec_pause(self):
        if self.ft_root.dir != 'TX':
            self.ft_root.ft_switch_rnr()    # F-b: RX pause = RNR (state 6 exists only in the TX automaton)
            return
        self.state = 6
        self.ft_root.ft_recover_buff()


YAPP_MODES = (FT_MODES[3], FT_MODES[4])     # YAPP, YappC


class YappMODE(DefaultMODE):
    """ YAPP / YappC: host of ft_yapp.YappEngine (state tables of the spec, Anhang A2) """

    def init_TX(self):
        self.state_tab = {
            0: self.mode_wait_for_free_tx_buf,
            1: self.mode_init,
            2: self.mode_yapp,
            9: self.ft_root.ft_mode_wait_for_end,
        }
        self.filename = self.filename.replace(' ', '_')
        self.state = 0
        self.e = False
        self.parm_can_pause = False     # YAPP has no pause for the sender
        self.yapp = self._new_engine()

    def init_RX(self):
        self.state_tab = {
            0: self.mode_wait_for_free_tx_buf,
            1: self.mode_init_RX,
            2: self.mode_yapp,
            9: self.ft_root.ft_mode_wait_for_end,
        }
        self.filename = ''
        self.state = 0
        self.e = False
        self.parm_can_pause = True
        self.yapp = self._new_engine()
        return self.e

    def _new_engine(self):
        cfg = load_ft_cfg()
        return YappEngine(self, timeout_s=cfg.get('yapp_timeout_s', 120), offer_yappc=cfg.get('yappc', True))

    def mode_wait_for_free_tx_buf(self):
        self.start = True
        if self.ft_root.ft_can_start():
            self.state = 1

    def mode_init(self):
        if not self.filename:
            logger.warning(f"{self.ft_root.log_prefix()} YAPP: no file name")
            self.e = True
            return False
        if self.ft_root.yapp_cont:
            self.yapp.start_tx_next()       # F3.4: the previous file of the batch got AF, the receiver is in RH
        else:
            self.yapp.start_tx()
        self.state = 2
        self.start_ft()
        return True

    def mode_init_RX(self):
        self.yapp.start_rx()
        self.state = 2
        self.start_ft()
        return True

    def mode_yapp(self):
        try:
            if self.ft_root.ft_rx_buf:
                data = bytes(self.ft_root.ft_rx_buf)
                self.ft_root.ft_rx_buf = b''
                self.yapp.feed(data)
            self.yapp.tick()
        except Exception:       # data of a foreign station must never end the port thread
            logger.warning(f"{self.ft_root.log_prefix()} YAPP: internal error, transfer aborted", exc_info=True)
            _engine_stop(self.yapp)
        if self.yapp.done:
            self.ft_root.can_rnr = False
            if self.yapp.cancelled or (self.yapp.refused and not self.yapp.files_done):
                self.abort = True
            self.close_file()
            self.state = 9

    def send_data(self, data):
        self.ft_root.ft_tx(data=data)

    def exec_abort(self):
        """ GUI/timeout: CN to the peer, then wait for its CA (CW) """
        self.ft_root.ft_flush_buff()
        self.yapp.abort('Cancelled')

    def exec_pause(self):
        """ Just in RX Mode """
        self.ft_root.ft_switch_rnr()

    # -- host interface of ft_yapp.YappEngine
    def send(self, data: bytes):
        self.send_data(data)

    def link_idle(self) -> bool:
        return self.ft_root.ft_can_send()

    def link_busy(self) -> bool:
        return _link_busy(self.ft_root.connection)

    def link_heard(self) -> bool:
        return _link_heard(self, self.ft_root.connection)

    def link_moved(self) -> bool:
        return _link_moved(self, self.ft_root.connection)

    @property
    def engine(self):
        """ the running YappEngine (engine.error: why the transfer failed) """
        return self.yapp

    def max_frame(self) -> int:
        return int(self.ft_root.param_MaxFrame or 1)

    def pac_len(self) -> int:
        return int(self.ft_root.param_PacLen or 128)

    def log_prefix(self) -> str:
        return self.ft_root.log_prefix()

    def peer_text(self, text: str):
        logger.info(f"{self.ft_root.log_prefix()} YAPP text from the peer: {safe_text(text)!r}")

    def tx_header(self):
        return self.filename, self.ft_root.raw_data_len, self.ft_root.file_dos_date() or None

    def tx_read(self, n: int) -> bytes:
        buf = self.ft_root.ft_tx_buf
        data = bytes(buf[:n])
        del buf[:n]
        return data

    def tx_left(self) -> int:
        return len(self.ft_root.ft_tx_buf)

    def tx_next(self) -> bool:
        return self.ft_root.yapp_pass_on()

    def tx_seek(self, offset: int) -> bool:
        buf = self.ft_root.ft_tx_buf
        if not 0 <= offset <= self.ft_root.raw_data_len or len(buf) != self.ft_root.raw_data_len:
            return False
        del buf[:offset]
        return True

    def rx_accept(self) -> str:
        return '' if self.accept_rx(None, ask=False) else (self.reject_reason or REASON_DENIED)

    def rx_open(self, name: str, size: int, date, resume: bool):
        root = self.ft_root
        self.filename = name
        root.param_filename = name
        root.raw_data_len = size
        root.rx_header_date = date
        root.rx_header_crc = None
        root.rx_file_mtime = dos_ftime_decode(date) if date else None
        opened = self.open_file(resumable=resume, resume_back=RESUME_BACK)
        if opened is None:
            return None, 0                  # accept question open: the engine waits (state RA)
        if not opened:
            self.e = False                  # the engine ends the transfer after NR
            return self.reject_reason or REASON_STORE, 0
        return '', root.rx_count

    def rx_write(self, data: bytes) -> bool:
        self.ft_root.can_rnr = True     # RNR pause (ft_rnr, user feature) as with #BIN#
        return self.write_file(data)

    def rx_reason(self) -> str:
        return getattr(self.file, 'error', '') or REASON_STORE

    def rx_finish(self) -> bool:
        """ EF: False if the file is not complete (fewer bytes than announced): it stays a partial file """
        rx_file = self.file
        self.finish_file()
        return rx_file is not None and rx_file.done

    def rx_close(self):
        self.drop_unused_resume()
        self.close_file()


class YappCMODE(YappMODE):
    """ YappC (8-bit checksum per data packet) is chosen by the receiver (RT / RE with 'C'): same as YAPP """


_CHUNK = 64 * 1024
_UNPACK_EXT = '.unpack'                # DIDADIT: side file <part stem>.unpack.popt-part while unpacking
CHECK_WAIT_S = 0.05     # DIDADIT RX: wait this long for the check in the port thread, then go on (CHECK state)
CHECK_STOP_S = 0.2      # abort while checking: wait this long for the worker, then it cleans up itself


class _CheckCancelled(Exception):
    pass


def _engine_stop(engine):
    """ after an internal error: abort the protocol engine (YAPP/DIDADIT), at least mark it done """
    try:
        engine.abort('Internal error')
    except Exception:
        logger.warning('FT: abort after an internal error failed', exc_info=True)
    if not engine.done:
        engine.done = True
        engine.cancelled = engine.cancelled or 'local: Internal error'


class DidaditMODE(DefaultMODE):
    """ DIDADIT: host of ft_didadit.DidaditEngine (Anhang A3) """

    def init_TX(self):
        self.state_tab = {
            0: self.mode_wait_for_free_tx_buf,
            1: self.mode_init,
            2: self.mode_run,
            9: self.ft_root.ft_mode_wait_for_end,
        }
        self.state = 0
        self.e = False
        self.parm_can_pause = False
        self.engine = self._new_engine()
        self._info = None               # TX: tx_info, computed in a worker thread (MD5, packing)
        self._info_thread = None

    def init_RX(self):
        self.state_tab = {
            0: self.mode_init_RX,
            2: self.mode_run,
            9: self.ft_root.ft_mode_wait_for_end,
        }
        self.filename = ''
        self.state = 0
        self.e = False
        self.parm_can_pause = True
        self.engine = self._new_engine()
        return self.e

    @staticmethod
    def _new_engine_cfg():
        cfg = load_ft_cfg()
        return (cfg.get('didadit_timeout_s', 120), cfg.get('didadit_compress', True),
                cfg.get('didadit_compress_types', DEFAULT_TYPES))

    def _new_engine(self):
        timeout_s, compress, types = self._new_engine_cfg()
        return DidaditEngine(self, timeout_s=timeout_s, compress=compress, compress_types=types)

    def mode_wait_for_free_tx_buf(self):
        self.start = True
        if self.ft_root.ft_can_start():
            self.state = 1

    def _set_link(self):
        """ block size and timeout of the port this transfer runs on (radio / IP / per port, ft_cfg) """
        conn = self.ft_root.connection
        port = getattr(conn, 'own_port', None)
        port_cfg = None
        if port is not None and hasattr(port, 'port_get_port_cfg'):
            port_cfg = port.port_get_port_cfg()
        blocksize, timeout_s = didadit_link_cfg(load_ft_cfg(), port_cfg)
        self.engine.set_link(blocksize, timeout_s)
        logger.debug(f"{self.ft_root.log_prefix()} DIDADIT: block size {blocksize}, timeout {timeout_s} s")

    def mode_init(self):
        if not self.filename:
            logger.warning(f"{self.ft_root.log_prefix()} DIDADIT: no file name")
            self.e = True
            return
        if self._info_thread is None:
            raw, root = bytes(self.ft_root.raw_data), self.ft_root
            types = self.engine.compress_types if self.engine.compress else ()

            def work():
                self._info = self._make_info(raw, types, root)
            self._info_thread = threading.Thread(target=work, name='FT-DIDADIT-prep', daemon=True)
            self._info_thread.start()
        if self._info is None:
            return                      # MD5 / packing still running
        self._set_link()
        self.engine.start_tx()
        self.state = 2
        self.start_ft()

    def mode_init_RX(self):
        self._set_link()
        self.engine.start_rx()
        self.state = 2
        self.start_ft()

    def mode_run(self):
        try:
            if self.ft_root.ft_rx_buf:
                data = bytes(self.ft_root.ft_rx_buf)
                self.ft_root.ft_rx_buf = b''
                self.engine.feed(data)
            self.engine.tick()
        except Exception:       # data of a foreign station must never end the port thread
            logger.warning(f"{self.ft_root.log_prefix()} DIDADIT: internal error, transfer aborted", exc_info=True)
            _engine_stop(self.engine)
        if self.engine.done:
            self.ft_root.can_rnr = False
            if not self.engine.ok:
                self.abort = True
            if self.engine.cancelled == 'local: Timeout' and self.state != 9:
                # our engine gave up (no answer): what the peer still sends until our ABORT block reaches it
                # are blocks, not QSO text (FT-QSO1, Testwache funk sim seed 9)
                self.ft_root._start_rx_drain()
            self.close_file()
            self.state = 9

    def send_data(self, data):
        self.ft_root.ft_tx(data=data)

    def exec_abort(self):
        self.ft_root.ft_flush_buff()
        self.engine.abort('Cancelled')

    def exec_pause(self):
        """ Just in RX Mode """
        self.ft_root.ft_switch_rnr()

    # -- host interface of ft_didadit.DidaditEngine
    def send(self, data: bytes):
        self.send_data(data)

    def link_room(self) -> bool:
        root = self.ft_root
        if root.pause:
            return False
        if root.param_wait:
            return root.ft_can_send()
        conn = root.connection
        return conn is not None and not conn.get_tx_buff_len

    def link_busy(self) -> bool:
        return _link_busy(self.ft_root.connection)

    def link_heard(self) -> bool:
        return _link_heard(self, self.ft_root.connection)

    def link_moved(self) -> bool:
        return _link_moved(self, self.ft_root.connection)

    def log_prefix(self) -> str:
        return self.ft_root.log_prefix()

    def peer_text(self, text: str):
        logger.info(f"{self.ft_root.log_prefix()} DIDADIT chat: {safe_text(text)!r}")

    def _make_info(self, raw: bytes, types, root) -> dict:
        """ worker thread: MD5 and the packed forms (ft_compress: the same file packs to the same bytes - resume) """
        try:
            packed = pack_all(raw, types)
        except Exception:       # a packer must never cost the transfer: then uncompressed
            logger.warning(f"{root.log_prefix()} DIDADIT: packing failed, sent uncompressed", exc_info=True)
            packed = {}
        try:
            mtime = int(root.file_mtime_now() or 0)
        except (ValueError, OverflowError):
            mtime = 0
        return dict(name=self.filename, size=len(raw), md5=hashlib.md5(raw).hexdigest(), time=mtime,
                    payload=raw, packed=packed)

    def tx_info(self) -> dict:
        return self._info

    def tx_sent(self, n: int):
        """ progress (get_ft_infos): the not yet sent rest, scaled to the file size when compressed """
        root = self.ft_root
        total = len(self.engine._payload) or 1
        del root.ft_tx_buf[:max(1, n * root.raw_data_len // total)]

    def rx_open(self, info: dict, compressed: bool):
        root = self.ft_root
        self.filename = info['name']
        root.param_filename = info['name']
        root.raw_data_len = info['size']
        root.rx_header_date = info['time']
        cfg = load_ft_cfg()
        trusted, _calls = peer_calls(root.connection)
        if compressed and cfg.get('rx_resume') and trusted \
                and ft_resume.foreign_fragment(cfg, trusted, info['name'], info['size']):
            # an AutoBIN fragment of this file waits: uncompressed, so that it can be continued (WinSTOP)
            self.engine.drop_compression()
            compressed = False
        root.rx_header_crc = info['md5'] + (f"/{info.get('comp') or 'gzip'}" if compressed else '')
        ftime = info['time']
        root.rx_file_mtime = ftime if 0 < ftime < time.time() + 86400 else None
        opened = self.open_file(resumable=True)
        if opened is None:
            return None, 0, ''              # accept question open: the engine waits (state ASK)
        if not opened:
            self.e = False                  # the engine ends the transfer after '#ABORT#'
            return self.reject_reason or REASON_STORE, 0, ''
        offset = root.rx_count
        if not offset and not compressed and hasattr(self.file, 'adopt'):
            # AutoBIN -> DIDADIT (WinSTOP): the last bytes again, reconnect text may stand there
            offset = root.rx_count = self.file.adopt(cfg.get('didadit_resume_back', 512))
        return '', offset, self._part_md5(offset) if offset else ''

    def _part_md5(self, n: int) -> str:
        """ MD5 of the first n bytes of the partial file (resume offer), in pieces """
        md5 = hashlib.md5()
        try:
            with self._open_part(self.file) as fh:
                while n > 0:
                    chunk = fh.read(min(_CHUNK, n))
                    if not chunk:
                        return ''
                    md5.update(chunk)
                    n -= len(chunk)
        except (OSError, ValueError):
            return ''
        return md5.hexdigest()

    def rx_write_at(self, offset: int, data: bytes) -> bool:
        if self.file is None or not self.file.write_at(offset, data):
            return False
        self.ft_root.can_rnr = True     # RNR pause (ft_rnr, user feature) as with #BIN#
        info = self.engine.info
        stream = info.get('stream') or 1
        # progress: compressed bytes scaled to the file size
        self.ft_root.rx_count = self.file.received * info.get('size', 0) // stream if self.engine.compressed \
            else self.file.received
        return True

    def rx_finish(self, info: dict, compressed: bool):
        """
        all bytes there: unpack (ft_compress) and check the MD5 in a worker thread (large files must not hold the
        port thread), in pieces with constant RAM. '' = stored, text = error, None = still checking: the engine
        calls rx_finish_poll() each tick. A small file is usually done within CHECK_WAIT_S.
        """
        if self.file is None:
            return 'no file'
        self._check_stop = threading.Event()
        self._check_result = None
        rx_file = self.file

        stop = self._check_stop

        def work():
            try:
                res = self._rx_check(rx_file, info, compressed)
            except _CheckCancelled:
                res = 'cancelled'
            except Exception as ex:          # never let the worker die silently
                logger.warning(f"{self.ft_root.log_prefix()} DIDADIT: check of the file failed: {ex!r}",
                               exc_info=True)
                res = 'internal error'
            if stop.is_set():
                # aborted: the port thread let go of the file (R22c NIT-4); the worker is its only user now
                self._forget(rx_file)
            self._check_result = res
        self._check_thread = threading.Thread(target=work, name='ft-didadit-check', daemon=True)
        self._check_thread.start()
        self._check_thread.join(CHECK_WAIT_S)
        return self.rx_finish_poll()

    def rx_finish_poll(self):
        """ result of the check (see rx_finish); the rename happens here, in the port thread """
        thread = getattr(self, '_check_thread', None)
        if thread is None:
            return 'no check running'
        if thread.is_alive():
            self.ft_root._activity()        # checking is progress (activity timeout)
            return None
        self._check_thread = None
        problem = self._check_result
        rx_file = self.file
        if rx_file is None:
            return 'no file'
        if problem:
            if hasattr(rx_file, 'forget'):
                rx_file.forget()            # never continue a damaged partial file
            return problem
        self.finish_file()
        return '' if rx_file.done else 'cannot store the file'

    @staticmethod
    def _forget(rx_file):
        """ half unpacked or checked: never continue this partial file """
        if rx_file is None:
            return
        if hasattr(rx_file, 'forget'):
            rx_file.forget()
        else:
            rx_file.close()

    def _stop_check(self):
        """
        abort/close while the worker checks: ask it to stop (between two pieces) and wait only CHECK_STOP_S - the
        port thread must not hang (R22c NIT-4). A worker still running keeps the file to itself: the transfer lets
        go of it (self.file = None, nothing here touches it again) and the worker forgets it when it stops.
        """
        thread = getattr(self, '_check_thread', None)
        if thread is None:
            return
        self._check_stop.set()
        thread.join(CHECK_STOP_S)
        self._check_thread = None
        rx_file, self.file = self.file, None
        if thread.is_alive():
            logger.info(f"{self.ft_root.log_prefix()} DIDADIT: the file check stops in the background, "
                        f"the partial file is not continued")
            return
        self._forget(rx_file)               # the worker ended: it forgot the file already, again is harmless

    def _check_point(self):
        stop = getattr(self, '_check_stop', None)
        if stop is not None and stop.is_set():
            raise _CheckCancelled()

    def _rx_check(self, rx_file, info: dict, compressed: bool) -> str:
        """ worker thread: '' = the partial file holds the file (unpacked), else the problem """
        try:
            if compressed:
                problem, md5 = self._unpack_part(rx_file, info['size'], info.get('comp') or 'gzip')
            else:
                problem, md5 = '', self._md5_part(rx_file)
        except (OSError, ValueError) as e:
            problem, md5 = f"cannot read the partial file: {e}", ''
        if not problem and md5 != info['md5']:
            problem = 'MD5 of the received file differs'
        return problem

    def close_file(self):
        self._stop_check()
        super().close_file()

    @staticmethod
    def _open_part(rx_file):
        """ the partial file for reading (our own file; no links). Worker thread: rx_file, never self.file """
        rx_file._fh.flush()
        fd = os.open(rx_file.part_path, os.O_RDONLY | getattr(os, 'O_BINARY', 0) | getattr(os, 'O_NOFOLLOW', 0))
        return os.fdopen(fd, 'rb')

    def _md5_part(self, rx_file) -> str:
        md5 = hashlib.md5()
        with self._open_part(rx_file) as fh:
            for chunk in iter(lambda: fh.read(_CHUNK), b''):
                self._check_point()
                md5.update(chunk)
        return md5.hexdigest()

    def _unpack_part(self, rx_file, size: int, comp: str):
        """
        (problem, md5 hex): unpacks the received stream (ft_compress type comp) into a side file next to the partial
        file (never more than size bytes: no zip bomb), then os.replace puts it in place of the partial file. Any
        failure (disk full, damaged data, stop) leaves the packed fragment as it was and removes the side file
        (KOORDINATION>FILETRANSFER-49; before, truncate(0) and writing back lost the fragment). Pieces of _CHUNK.
        """
        if not rx_file.space_ok(size):          # the side file; other transfers reserved
            return 'not enough space to unpack', ''
        unpack = ft_compress.unpacker(comp, size)
        if unpack is None:
            return f'compression {comp} not supported', ''
        part = rx_file.part_path
        stem = part[:-len(PART_EXT)] if part.endswith(PART_EXT) else part
        side = stem + _UNPACK_EXT + PART_EXT    # a '.popt-part': cleanup_parts removes one a crash left behind
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, 'O_BINARY', 0) | getattr(os, 'O_NOFOLLOW', 0)
        try:
            os.unlink(side)                     # left by an earlier crash: ours (same key)
        except FileNotFoundError:
            pass                                # the usual case: no side file left
        fd = os.open(side, flags, 0o600)
        with ft_rx_guard._active_lock:
            ft_rx_guard._active_parts.add(side)     # cleanup_parts must not take it meanwhile
        placed = False
        try:
            md5 = hashlib.md5()
            total = 0
            with self._open_part(rx_file) as src, os.fdopen(fd, 'wb') as out_fh:
                try:
                    for chunk in iter(lambda: src.read(_CHUNK), b''):
                        self._check_point()
                        for out in unpack.pieces(chunk):    # one piece at a time (DEV-Cleanup r42 SOLL-1)
                            self._check_point()
                            total += len(out)
                            if total > size:
                                return 'unpacked size differs from SIZE', ''
                            md5.update(out)
                            out_fh.write(out)
                    out = unpack.end()
                except ft_compress.CompressError as e:
                    logger.warning(f"{self.ft_root.log_prefix()} DIDADIT: {comp} data damaged: {e}")
                    return f'{comp} data damaged', ''
                total += len(out)
                if total != size:
                    return 'unpacked size differs from SIZE', ''
                md5.update(out)
                out_fh.write(out)
                out_fh.flush()
                os.fsync(out_fh.fileno())       # on disk before it replaces the fragment
            self._check_point()
            old, rx_file._fh = rx_file._fh, None
            old.close()                         # Windows: no replace over an open file
            os.replace(side, part)
            placed = True
            fd = os.open(part, os.O_RDWR | getattr(os, 'O_BINARY', 0) | getattr(os, 'O_NOFOLLOW', 0))
            fh = os.fdopen(fd, 'r+b')
            fh.seek(0, os.SEEK_END)
            rx_file._fh = fh
            rx_file.received = total
            return '', md5.hexdigest()
        finally:
            with ft_rx_guard._active_lock:
                ft_rx_guard._active_parts.discard(side)
            if not placed:
                try:
                    os.unlink(side)
                except FileNotFoundError:
                    pass                        # never created or already gone: nothing to remove
                except OSError as e:
                    logger.warning(f"{self.ft_root.log_prefix()} DIDADIT: side file {side!r} stays: {e}")

    def rx_close(self, contiguous: int):
        self._stop_check()
        if self.file is not None and hasattr(self.file, 'truncate_to'):
            self.file.truncate_to(contiguous)
        self.drop_unused_resume()
        self.close_file()
