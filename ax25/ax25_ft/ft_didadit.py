"""
DIDADIT v0.91 (DL8NJY et al.), spec: AGENTS/spezifikationen/DIDADIT_v0.91.en.txt; gaps of the spec closed
with the OpenBCM code (PLAN_DATEI Anhang A3): little endian, CRC = fnc.crc_fnc.get_crc (same as AutoBIN)
over TYPE + MD5 + DATA, MD5 in blocks binary (16 bytes, of the whole file), FIN = 5, REQ = 6, ABORT sent
with MD5 (OpenBCM) and read with or without.

Tk-free, no IO: DidaditEngine talks to a host object (ax25FileTransfer.DidaditMODE):

    host.send(data: bytes)              hand bytes to the link
    host.link_room() -> bool            the link takes the next DATA block now
    host.link_busy() -> bool            our bytes still wait in the link buffer or are not acknowledged yet
                                        (the timer does not run)
    host.link_heard() -> bool           (optional) the peer's L2 sent a frame since the last call: polls and
                                        repeats of a slow (digi) link hold the timer
    host.link_moved() -> bool           (optional) the peer acknowledged our frames since the last call
                                        (unacknowledged L2/L4 frames went down): counts as progress
                                        Both holds (link_busy, link_heard) count for at most HEARD_MAX timeouts
                                        without DIDADIT bytes; STALL_MAX timeouts without new file bytes or a
                                        new state end the transfer (Security review FT-F2 S1, S2)
    host.log_prefix() -> str
    host.peer_text(text: str)           CHAT block of the peer (display)
    host.tx_sent(n: int)                (optional) n payload bytes went out in DATA blocks (progress)
  TX:
    host.tx_info() -> dict(name, size, md5 (hex), time, payload (bytes to send), packed ({type: bytes},
                        ft_compress.pack_all; an old host may give gz (bytes or None) instead))
  RX:
    host.rx_open(info: dict, compressed: bool) -> (reason, offset, part_md5)      info['comp']: type or ''
                                        reason '' = open; offset > 0 = continued (part_md5: hex of those bytes);
                                        None = the operator is asked (ft_ask): state ASK, tick opens again
    host.rx_write_at(offset, data) -> bool
    host.rx_finish(info: dict, compressed: bool) -> str      '' = stored, else error text (MD5, unpack);
                                        None = still checking (worker thread): state CHECK, the engine asks
    host.rx_finish_poll() -> str/None   once per tick until it is not None (same meaning as rx_finish)
    host.rx_close(contiguous: int)      stop: the partial file keeps its first <contiguous> bytes
"""
import bisect
import collections
import hashlib
import logging
import struct
import time

from cfg.logger_config import logger
from cfg.log_helpers import log_throttled, safe_text
from fnc.crc_fnc import get_crc
from ax25.ax25_ft.ft_rx_guard import decode_peer_name
from ax25.ax25_ft.ft_compress import DEFAULT_TYPES, canonical, choose, enabled_types, parse_offers

FEND, FESC, TFEND, TFESC = b'\xc0', b'\xdb', b'\xdc', b'\xdd'
INFO, START, ERR, DATA, FIN, REQ, FINACK, ECHOREQ, ECHOREP, ABORT, CHAT = 1, 2, 3, 4, 5, 6, 7, 9, 10, 11, 12
MD5_TYPES = frozenset((ERR, DATA, REQ, FIN, FINACK, ABORT))
NAMES = {INFO: 'INFO', START: 'START', ERR: 'ERR', DATA: 'DATA', FIN: 'FIN', REQ: 'REQ', FINACK: 'FIN-ACK',
         ECHOREQ: 'ECHO-REQUEST', ECHOREP: 'ECHO-REPLY', ABORT: 'ABORT', CHAT: 'CHAT'}
VERSION = '0.9.1'
BLOCKSIZE = 2048                # default of ours (ft_cfg didadit_blocksize per port kind; OpenBCM: 4096)
MAX_BLOCKSIZE = 8192
RETRIES = 5                     # spec: repeat the awaited block, after five retries abort
MAX_PAIR = 512                  # bytes of one TAG=VALUE pair
MAX_REQ = 64                    # ranges per REQ block (more from the peer: error)
MAX_REQ_ROUNDS = 20             # REQ/FIN rounds of one transfer, then abort
MAX_GAPS = 512                  # receiver: missing ranges at most (more: ERR 104)
MAX_SIZE = 0xFFFFFFFF           # offsets and lengths are 32 bit (u32)
MAX_RAW = 2 * (MAX_BLOCKSIZE + 64) + 2      # a stuffed block is never longer
MAX_TEXT = 4096                 # sender: text before the START block (#OK# line)
START_LINE = b'\r#DIDADIT#\r'
OK_LINE = b'\r#OK#\r'
ABORT_LINE = b'\r#ABORT#\r'
_IDLE_STEP_MAX = 1.0
HEARD_MAX = 3                   # holds (own frames unacknowledged, L2 frames of the peer) for at most this many
                                # timeouts without DIDADIT bytes; our repeats do not reset that time
STALL_MAX = 10                  # timeouts without progress (new file bytes, a new state): abort. Above the longest
                                # regular path, HEARD_MAX + RETRIES + 1 = 9, and a 2048 byte block on a slow digi


def _now() -> float:
    return time.monotonic()


# -- codec
def stuff(data: bytes) -> bytes:
    return data.replace(FESC, FESC + TFESC).replace(FEND, FESC + TFEND)


def unstuff(data: bytes):
    """ None: invalid escape sequence """
    out = bytearray()
    it = iter(data)
    for b in it:
        if b == FESC[0]:
            nxt = next(it, None)
            if nxt == TFEND[0]:
                out += FEND
            elif nxt == TFESC[0]:
                out += FESC
            else:
                return None
        else:
            out.append(b)
    return bytes(out)


def build_block(typ: int, data: bytes = b'', md5: bytes = None) -> bytes:
    body = struct.pack('<H', typ) + (md5 or b'') + data
    return FEND + stuff(body + struct.pack('<H', get_crc(body))) + FEND


def text_block_data(pairs) -> bytes:
    out = b''
    for key, value in pairs:
        out += f"{key}={value}".encode('latin-1', 'replace')[:MAX_PAIR - 1] + b'\r'
    return out


def uint(value, hi: int = MAX_SIZE):
    """ a decimal of ASCII digits 0..hi, else None (never raises: '²'.isdigit() is True, int('²') fails) """
    value = str(value).strip()
    if not value or len(value) > 10 or not all('0' <= c <= '9' for c in value):
        return None
    val = int(value)
    return val if val <= hi else None


def parse_text(data: bytes) -> dict:
    """ 'TAG=VALUE<CR>...' -> {TAG (upper): value}; lines without '=' are skipped """
    ret = {}
    for line in data.split(b'\r'):
        line = line.strip(b'\n\x00')
        if b'=' not in line or len(line) > MAX_PAIR:
            continue
        key, value = line.split(b'=', 1)
        ret[key.strip().upper().decode('latin-1')] = value.decode('latin-1')
    return ret


def pack_data(offset: int, data: bytes) -> bytes:
    return struct.pack('<IH', offset, len(data)) + data


def pack_req(ranges) -> bytes:
    return b''.join(struct.pack('<II', o, n) for o, n in ranges)


def unpack_req(data: bytes):
    """ [(offset, length)] or None (length not a multiple of 8) """
    if len(data) % 8:
        return None
    return [struct.unpack('<II', data[i:i + 8]) for i in range(0, len(data), 8)]


def merge_ranges(ranges, size: int):
    """ (offset, length) list of the peer -> sorted, merged, clipped to 0..size; None if one is outside """
    out = []
    for o, n in sorted(ranges):
        if n <= 0 or o >= size or o + n > size:
            return None
        if out and o <= out[-1][0] + out[-1][1]:
            end = max(out[-1][0] + out[-1][1], o + n)
            out[-1] = (out[-1][0], end - out[-1][0])
        else:
            out.append((o, n))
    return out


class BlockParser:
    """ byte stream -> blocks (type, md5 or None, data); text between blocks is skipped """

    def __init__(self):
        self.buf = bytearray()
        self.bad = 0            # blocks dropped (escape, length, CRC, too long)
        self._seen = 1          # buf[1:_seen] holds no FEND (each byte searched once: linear, not quadratic)
        self._skip = False      # inside an overlong block: drop bytes up to its closing FEND

    def feed(self, data: bytes):
        self.buf += data

    def pending(self, typ: int) -> int:
        """ bytes of a block of type typ that has started but is not complete yet, else 0. The FEND that closed
            the last block stays as the start of the next one: only FEND + the type (2 bytes, little endian, never
            stuffed for our types) counts, not text after a lone FEND. """
        if self._skip or not self.buf.startswith(FEND + struct.pack('<H', typ)):
            return 0
        return len(self.buf)

    def blocks(self):
        out = []
        while True:
            i = self.buf.find(FEND)
            if self._skip:
                if i < 0:
                    del self.buf[:]
                    break
                self._skip = False
                del self.buf[:i + 1]        # the closing FEND of the overlong block
                self._seen = 1
                continue
            if i < 0:
                del self.buf[:]             # no block start: text, not DIDADIT
                self._seen = 1
                break
            if i:
                del self.buf[:i]            # text before a block
                self._seen = 1
            j = self.buf.find(FEND, max(1, self._seen))
            if j < 0:
                if len(self.buf) > MAX_RAW:
                    self.bad += 1           # longer than any block: bounded buffer
                    del self.buf[:]
                    self._skip = True
                    self._seen = 1
                else:
                    self._seen = len(self.buf)
                break                       # block not complete yet
            self._seen = 1
            raw = bytes(self.buf[1:j])
            del self.buf[:j]                # the closing FEND may open the next block
            if not raw:
                continue
            blk = self._decode(raw)
            if blk is None:
                self.bad += 1
            else:
                out.append(blk)
        return out

    @staticmethod
    def _decode(raw: bytes):
        body = unstuff(raw)
        if body is None or len(body) < 4 or len(body) > MAX_BLOCKSIZE + 64:
            return None
        if get_crc(body[:-2]) != struct.unpack('<H', body[-2:])[0]:
            return None
        typ = struct.unpack('<H', body[:2])[0]
        rest = body[2:-2]
        md5 = None
        if typ in MD5_TYPES:
            if typ == ABORT and len(rest) < 16:
                return typ, None, rest          # spec: ABORT without MD5
            if len(rest) < 16:
                return None
            md5, rest = rest[:16], rest[16:]
        return typ, md5, rest


class Ranges:
    """ received byte ranges [start, end) of a file of <size> bytes, sorted and disjoint """

    def __init__(self, size: int, start: int = 0):
        self.size = size
        self.have = [(0, start)] if start else []

    def add(self, offset: int, length: int):
        """ O(log n + merged); returns False if there would be more than MAX_GAPS separate ranges """
        lo, hi = offset, offset + length
        if hi <= lo:
            return True
        have = self.have
        i = bisect.bisect_left(have, (lo, lo))
        if i and have[i - 1][1] >= lo:
            i -= 1
        j = i
        while j < len(have) and have[j][0] <= hi:
            lo, hi = min(lo, have[j][0]), max(hi, have[j][1])
            j += 1
        if j == i and len(have) >= MAX_GAPS:
            return False
        have[i:j] = [(lo, hi)]
        return True

    def missing(self):
        out, pos = [], 0
        for a, b in self.have:
            if a > pos:
                out.append((pos, a - pos))
            pos = max(pos, b)
        if pos < self.size:
            out.append((pos, self.size - pos))
        return out

    def contiguous(self) -> int:
        return self.have[0][1] if self.have and self.have[0][0] == 0 else 0


class DidaditEngine:
    def __init__(self, host, timeout_s: int = 120, compress: bool = True, chat: bool = True,
                 blocksize: int = BLOCKSIZE, compress_types=DEFAULT_TYPES):
        self.host = host
        self.compress_types = enabled_types(compress_types)     # ft_cfg didadit_compress_types (ft_compress)
        # ours (per port kind, ft_cfg didadit_blocksize/_ip): TX offers it, RX takes at most this much
        self.own_blocksize = max(64, min(int(blocksize or BLOCKSIZE), MAX_BLOCKSIZE))
        self.parser = BlockParser()
        self.timeout_s = timeout_s
        self.compress = compress        # RX: take gzip when offered; TX: offer it
        self.chat = chat
        self.tx = None
        self.state = ''
        self.done = False
        self.ok = False
        self.refused = ''
        self.cancelled = ''
        self.error = ''
        self.info = {}                  # INFO of the transfer (RX: parsed, TX: sent)
        self.md5 = b''                  # binary MD5 of the (whole, uncompressed) file
        self.compressed = False
        self.comp_type = ''             # the compression type in use ('' = none)
        self._packed = {}               # TX: {type: packed bytes}
        self.blocksize = self.own_blocksize
        self.peer_chat = False
        self._text = bytearray()        # TX: lines before the START block (#OK# / #ABORT#)
        self._last_block = b''          # the awaited block (repeated on timeout)
        self._tries = 0
        self._idle = 0.0
        self._quiet = 0.0               # time without DIDADIT bytes; holds and our repeats do not reset it
        self._stall = 0.0               # time without progress; a repeated block of the peer does not reset it
        self._last = None
        self._payload = b''             # TX: bytes to send (gzip or file)
        self._queue = collections.deque()   # TX: ranges (offset, length) still to send
        self._rounds = 0                # REQ/FIN rounds (both sides), at most MAX_REQ_ROUNDS
        self._ranges = None             # RX: received ranges
        self._md5_warned = False
        self._pending_info = None       # RX: INFO tags while the operator is asked (state ASK)
        self._pend = 0                  # RX: bytes of the block in progress at the last feed (FT-F1)

    # -- helpers
    def _tag(self) -> str:
        return self.host.log_prefix()

    def _send_block(self, typ, data=b'', awaited=False, touch=True):
        """ blocks of MD5_TYPES always carry 16 MD5 bytes (OpenBCM drops them otherwise), zeros if unknown """
        blk = build_block(typ, data, (self.md5 or bytes(16)) if typ in MD5_TYPES else None)
        self.host.send(blk)
        if awaited:
            self._last_block = blk
            self._tries = 0
        if touch:
            self._hold()

    def _touch(self):
        """ progress: a new state, new file bytes, our own work or decision """
        self._idle = 0.0
        self._quiet = 0.0
        self._stall = 0.0

    def _got_bytes(self):
        """ bytes of the peer (a block or a growing block), progress or not """
        self._idle = 0.0
        self._quiet = 0.0

    def _hold(self):
        """ the timer starts again, the times without bytes and without progress go on """
        self._idle = 0.0

    def _moved(self) -> bool:
        moved = getattr(self.host, 'link_moved', None)
        return bool(callable(moved) and moved())

    def _mark(self):
        """ what counts as progress: the state and the file bytes received """
        have = sum(b - a for a, b in self._ranges.have) if self._ranges else 0
        return self.state, have

    def _heard(self) -> bool:
        heard = getattr(self.host, 'link_heard', None)
        return bool(callable(heard) and heard())

    def _finish(self):
        self.done = True
        self.state = 'Done'

    def _err(self, code: int, text: str):
        """ ERR block; fatal when the second digit is < 5 """
        self._send_block(ERR, f"{code} {text}".encode('latin-1', 'replace')[:80])

    def _fail(self, code: int, text: str, error: str):
        """ fatal protocol error of the peer: ERR block, stop (the receiver keeps its gap-free start) """
        logger.warning(f"{self._tag()} DIDADIT: {text}, transfer aborted")
        self._err(code, text)
        if self.tx is False and self._ranges is not None:
            self.host.rx_close(self._ranges.contiguous())
        self.error = error
        self._finish()

    # -- start
    def start_tx(self):
        self.tx = True
        info = self.host.tx_info()
        self.md5 = bytes.fromhex(info['md5'])
        self._payload = info['payload']
        if len(self._payload) > MAX_SIZE:
            logger.warning(f"{self._tag()} DIDADIT: file larger than 4 GiB, not sent")
            self.error = 'file too large for DIDADIT'
            self._finish()
            return
        pairs = [('FILENAME', info['name']), ('SIZE', info['size']), ('MD5', info['md5']),
                 ('TIME', int(info.get('time') or 0)), ('BLOCKSIZE', self.own_blocksize), ('VERSION', VERSION)]
        if self.chat:
            pairs.append(('FEATURES', 'CHAT'))
        packed = info.get('packed')
        if packed is None:
            packed = {'gzip': info['gz']} if info.get('gz') is not None else {}
        self._packed = {n: packed[n] for n in self.compress_types if packed.get(n) is not None} \
            if self.compress else {}
        if self._packed:
            pairs.append(('COMPRESS', ','.join(f"{n},{len(b)}" for n, b in self._packed.items())))
        self.info = info
        self.host.send(START_LINE)
        self._send_block(INFO, text_block_data(pairs), awaited=True)
        self.state = 'WAIT_OK'

    def set_link(self, blocksize: int, timeout_s: int):
        """ before start_tx/start_rx: block size and timeout of the port (WinSTOP: Afu/CB apart) """
        self.own_blocksize = self.blocksize = max(64, min(int(blocksize or BLOCKSIZE), MAX_BLOCKSIZE))
        self.timeout_s = timeout_s

    def drop_compression(self):
        """ host, inside rx_open: receive uncompressed (it continues a fragment of another protocol, AutoBIN) """
        if self.tx is False and self.compressed:
            self.compressed = False
            self.comp_type = ''
            self.info['comp'] = ''
            self.info['stream'] = self.info['size']

    def start_rx(self):
        self.tx = False
        self.state = 'WAIT_INFO'
        self._touch()

    def abort(self, reason: str = ''):
        """ our side stops: ABORT block (with MD5, OpenBCM reads ABORT with MD5); no further block is taken """
        if self.done:
            return
        if self.tx is False:
            self.host.rx_close(self._ranges.contiguous() if self._ranges else 0)
        if self.state in ('WAIT_INFO',):
            self.host.send(ABORT_LINE)
        else:
            self._send_block(ABORT)
        self.cancelled = f"local: {reason}" if reason else 'local'
        self._finish()

    # -- input / timer
    def feed(self, data: bytes):
        """ bytes of the peer; valid protocol blocks count as an answer (timer), not any byte. In RECV a DATA
            block that grows counts too (FT-F1): on a slow channel one block may take longer than the timeout. """
        if data:
            if self.state == 'WAIT_OK':
                self._text += data
                if len(self._text) > MAX_TEXT:
                    del self._text[:-MAX_TEXT // 2]     # bounded: no '#OK#' in that much text
                data = self._take_ok_line()
                if self.state == 'WAIT_OK' or self.done:
                    return
            self.parser.feed(data)
        for typ, md5, payload in self.parser.blocks():
            if self.done:
                break
            self._on_block(typ, md5, payload)
        pend = self.parser.pending(DATA)
        if self.tx is False and self.state == 'RECV' and pend > self._pend:
            self._got_bytes()           # the block in progress grows: the peer is sending (FT-F1)
        self._pend = pend

    def _take_ok_line(self) -> bytes:
        """ TX: '#OK#' / '#ABORT#' line of the receiver before its START block; returns the rest """
        head = bytes(self._text)
        cut = head.find(FEND)
        text = head if cut < 0 else head[:cut]
        pos = 0
        for line in text.replace(b'\n', b'\r').split(b'\r'):
            end = pos + len(line)
            word = line.strip()
            if word.startswith(b'#OK#'):
                self.state = 'WAIT_START'
                self._text = bytearray()
                self._touch()
                return head[end:]
            if word.startswith(b'#ABORT#') or word.startswith(b'#NO#'):
                self.refused = 'not accepted'
                logger.warning(f"{self._tag()} DIDADIT: receiver refused the transfer")
                self._finish()
                return b''
            pos = end + 1
        return b''

    def tick(self):
        if self.done:
            return
        now = _now()
        if self._last is not None:
            step = min(max(now - self._last, 0.0), _IDLE_STEP_MAX)
            self._idle += step
            self._quiet += step
            self._stall += step
        self._last = now
        busy, heard = self.host.link_busy(), self._heard()
        if self._moved():
            self._touch()               # the peer's L2 acknowledged our frames: the link carries
        elif (busy or heard) and self._quiet <= self.timeout_s * HEARD_MAX:
            self._hold()                # our block not out yet / the peer's L2 works (T1 poll, repeats over a digi)
        if self.tx and self.state == 'SEND':
            self._touch()               # we send: no timer (as before)
            self._send_data()
            return
        if self.tx is False and self.state == 'ASK' and self._pending_info is not None:
            self._touch()               # we decide, not the peer: no timeout
            self._on_info(self._pending_info)
            return
        if self.tx is False and self.state == 'CHECK':
            self._touch()               # we are busy (MD5/unpack), not the peer: no timeout
            problem = self.host.rx_finish_poll()
            if problem is not None:
                self._fin_result(problem)
            return
        if self.timeout_s and self._stall > self.timeout_s * STALL_MAX:
            logger.warning(f"{self._tag()} DIDADIT: no progress in state {self.state} for {self._stall:.0f} s, "
                           f"transfer aborted")
            self.abort('Timeout')
            return
        if self.timeout_s and self._idle > self.timeout_s:
            self._on_timeout()

    def _on_timeout(self):
        if self._last_block and self._tries < RETRIES:
            self._tries += 1
            logger.info(f"{self._tag()} DIDADIT: no answer in state {self.state}, block repeated "
                        f"({self._tries}/{RETRIES})")
            self.host.send(self._last_block)
            self._hold()                # our repeat is no progress (Security S2)
            return
        logger.warning(f"{self._tag()} DIDADIT: no answer in state {self.state}, transfer aborted")
        self.abort('Timeout')

    # -- blocks
    def _on_block(self, typ, md5, data):
        if typ == CHAT:
            self.host.peer_text(data.decode('latin-1'))
            return
        if typ == ECHOREQ:
            self._send_block(ECHOREP, data[:256], touch=False)   # an echo is no progress (review R19e)
            return
        if typ == ECHOREP:
            return
        if typ == ABORT:
            logger.info(f"{self._tag()} DIDADIT: peer aborted the transfer")
            if self.tx is False:
                self.host.rx_close(self._ranges.contiguous() if self._ranges else 0)
            self.cancelled = 'peer'
            self._finish()
            return
        if typ == ERR:
            text = safe_text(data.decode('latin-1'))
            code = text[:3]
            if len(code) == 3 and code.isdigit() and code[1] >= '5':
                logger.info(f"{self._tag()} DIDADIT: peer reports {text!r} (not fatal)")
                return
            logger.warning(f"{self._tag()} DIDADIT: peer reports error {text!r}, transfer ended")
            if self.tx is False:
                self.host.rx_close(self._ranges.contiguous() if self._ranges else 0)
            self.error = text or 'ERR'
            self._finish()
            return
        mark = self._mark()
        self._got_bytes()               # a protocol block (not CHAT/ECHO): the peer answers
        if self.tx:
            self._tx_block(typ, md5, data)
        else:
            self._rx_block(typ, md5, data)
        if self._mark() != mark:
            self._stall = 0.0           # a new state or new file bytes; a repeated block is no progress

    def _unexpected(self, typ):
        log_throttled(logger, logging.WARNING, ('didadit_unexpected', self._tag()),
                      f"{self._tag()} DIDADIT: block {NAMES.get(typ, typ)} not expected in state "
                      f"{self.state}, transfer aborted")      # throttled: DEV-Security R40 SOLL-2
        self._err(100, 'Unexpected block type')
        if self.tx is False:
            self.host.rx_close(self._ranges.contiguous() if self._ranges else 0)
        self.error = 'unexpected block'
        self._finish()

    # -- sender
    def _tx_block(self, typ, md5, data):
        st = self.state
        if st == 'WAIT_START' and typ == START:
            self._on_start(parse_text(data))
        elif st == 'WAIT_FIN' and typ == FINACK:
            self.ok = True
            self._finish()
        elif st in ('WAIT_FIN', 'SEND') and typ == REQ:
            ranges = unpack_req(data)
            if ranges is None or not 0 < len(ranges) <= MAX_REQ:
                self._fail(101, 'REQ block format error', 'bad REQ')
                return
            ranges = merge_ranges(ranges, len(self._payload))
            if ranges is None:
                self._fail(101, 'REQ block with data out of range', 'bad REQ')
                return
            self._rounds += 1
            if self._rounds > MAX_REQ_ROUNDS:
                self._fail(105, 'Too many REQ rounds', 'REQ rounds')
                return
            # replaces what is still queued (a repeated REQ never adds up): at most the payload size
            self._queue = collections.deque(ranges)
            self.state = 'SEND'
        elif st == 'SEND' and typ == START:
            # the receiver repeated its START (its timeout ran out while our block was on the way): a duplicate,
            # we already send (FT-F1); before: ERR 100 and the transfer ended after the first block
            logger.info(f"{self._tag()} DIDADIT: START repeated by the receiver while sending, ignored")
        else:
            self._unexpected(typ)

    def _on_start(self, tags: dict):
        offset = uint(tags.get('OFFSET', '0') or '0')
        size = uint(tags.get('BLOCKSIZE', '0') or '0', MAX_BLOCKSIZE * 1024)
        if offset is None or size is None:
            self._fail(201, 'Illegal line in START block', 'bad START')
            return
        if size:
            self.blocksize = max(64, min(size, self.own_blocksize))
        self.peer_chat = 'CHAT' in tags.get('FEATURES', '').upper()
        comp = tags.get('COMPRESS', '').strip()
        if comp:
            name = canonical(comp)
            if name not in self._packed:
                logger.warning(f"{self._tag()} DIDADIT: receiver asks for compression {safe_text(comp)!r}, "
                               f"not offered")
                self._err(208, 'Compression type not supported')
                self.error = 'compression'
                self._finish()
                return
            self.compressed = True
            self.comp_type = name
            self._payload = self._packed[name]
        total = len(self._payload)
        part_md5 = (tags.get('PARTMD5') or tags.get('PART_MD5') or '').strip().lower()
        if not 0 <= offset <= total:
            offset = 0
        if offset and part_md5:
            if len(part_md5) != 32:
                self._err(103, 'PARTMD5 format error')
                self.error = 'PARTMD5'
                self._finish()
                return
            if hashlib.md5(self._payload[:offset]).hexdigest() != part_md5:
                logger.info(f"{self._tag()} DIDADIT: receiver's part is another file, sent from the start")
                offset = 0
        if offset:
            logger.info(f"{self._tag()} DIDADIT: continued at byte {offset} (resume)")
        self._queue = collections.deque([(offset, total - offset)] if total > offset else [])
        self.state = 'SEND'
        self._send_data()

    def _send_data(self):
        """ next DATA block (at most blocksize of the first queued range) when the link has room; FIN at the end """
        if self._queue:
            if not self.host.link_room():
                return
            offset, rest = self._queue[0]
            length = min(self.blocksize, rest)
            if length < rest:
                self._queue[0] = (offset + length, rest - length)
            else:
                self._queue.popleft()
            self._send_block(DATA, pack_data(offset, self._payload[offset:offset + length]))
            if hasattr(self.host, 'tx_sent'):
                self.host.tx_sent(length)
            if self._queue:
                return
        self._send_block(FIN, awaited=True)
        self.state = 'WAIT_FIN'

    # -- receiver
    def _rx_block(self, typ, md5, data):
        st = self.state
        if st == 'ASK':
            if typ != INFO:             # INFO repeated by the sender while the operator decides: ignored
                self._unexpected(typ)
            return
        if st == 'WAIT_INFO':
            if typ != INFO:
                self._unexpected(typ)
                return
            self._on_info(parse_text(data))
        elif st == 'RECV' and typ == DATA:
            self._on_data(md5, data)
        elif st == 'RECV' and typ == FIN:
            self._on_fin()
        elif st == 'CHECK' and typ in (FIN, DATA):
            pass                        # FIN repeated by the sender while we check: FIN-ACK follows
        else:
            self._unexpected(typ)

    def _on_info(self, tags: dict):
        name = decode_peer_name(tags.get('FILENAME', '').encode('latin-1'))     # parse_text: Latin-1, lossless
        md5 = tags.get('MD5', '').strip().lower()
        size = uint(tags.get('SIZE', ''))                       # None: missing, not a number or >= 4 GiB
        blocksize = uint(tags.get('BLOCKSIZE', '') or BLOCKSIZE, MAX_BLOCKSIZE * 1024) or BLOCKSIZE
        ftime = uint(tags.get('TIME', '') or '0', 2 ** 40) or 0
        problem = ''
        if not name:
            problem = '205 INFO block without FILENAME info'
        elif size is None:
            problem = '203 Empty file or missing size info in INFO block'
        elif len(md5) != 32 or any(c not in '0123456789abcdef' for c in md5):
            problem = '202 INFO block without MD5 info'
        if problem:
            logger.warning(f"{self._tag()} DIDADIT RX: {problem}")
            self.host.send(OK_LINE)
            self._err(int(problem[:3]), problem[4:])
            self.refused = problem
            self._finish()
            return
        # PATH of the peer is ignored (the target directory is ours)
        offers = parse_offers(tags.get('COMPRESS', ''))
        self.comp_type = choose(offers, self.compress_types, size) if self.compress else ''
        self.compressed = bool(self.comp_type)
        self.info = dict(name=name, size=size, md5=md5, time=ftime, comp=self.comp_type,
                         stream=offers[self.comp_type] if self.compressed else size)
        self.md5 = bytes.fromhex(md5)
        self.peer_chat = 'CHAT' in tags.get('FEATURES', '').upper()
        reason, offset, part_md5 = self.host.rx_open(self.info, self.compressed)
        if reason is None:
            # accept question open (ft_ask): no '#OK#'/START yet, tick opens again (state ASK)
            self._pending_info = tags
            self.state = 'ASK'
            return
        self._pending_info = None
        if reason:
            self.refused = reason
            self.host.send(ABORT_LINE)      # spec 33.4: '#ABORT#' instead of '#OK#'
            self._finish()
            return
        self.blocksize = max(64, min(blocksize or BLOCKSIZE, self.own_blocksize))
        self._ranges = Ranges(self.info['stream'], offset)
        pairs = [('OFFSET', offset)]
        if offset and part_md5:
            pairs.append(('PARTMD5', part_md5))
        pairs += [('BLOCKSIZE', self.blocksize), ('VERSION', VERSION)]
        if self.chat and self.peer_chat:
            pairs.append(('FEATURES', 'CHAT'))
        if self.compressed:
            pairs.append(('COMPRESS', self.comp_type))
        self.host.send(OK_LINE)
        self._send_block(START, text_block_data(pairs), awaited=True)
        self.state = 'RECV'

    def _on_data(self, md5, data):
        if len(data) < 6:
            return
        offset, length = struct.unpack('<IH', data[:6])
        chunk = data[6:6 + length]
        if len(chunk) != length or offset + length > self.info['stream']:
            logger.warning(f"{self._tag()} DIDADIT: DATA block outside the file ({offset}+{length}), aborted")
            self._err(104, 'Invalid offset/blocksize')
            self.host.rx_close(self._ranges.contiguous())
            self.error = 'bad DATA'
            self._finish()
            return
        if md5 and md5 != self.md5 and not self._md5_warned:
            # OpenBCM hashes the file 'from its offset' (Anhang A3 3a): only noted, the MD5 of the
            # complete file is checked at the end
            self._md5_warned = True
            logger.info(f"{self._tag()} DIDADIT: block MD5 differs from the INFO MD5 (checked at the end)")
        if not self.host.rx_write_at(offset, chunk):
            self._err(300, 'Could not create file')
            self.host.rx_close(self._ranges.contiguous())
            self.error = 'write'
            self._finish()
            return
        if not self._ranges.add(offset, length):
            self._fail(104, 'Invalid offset/blocksize (too many gaps)', 'gaps')
            return
        self._last_block = b''          # data flows: nothing to repeat

    def _on_fin(self):
        missing = self._ranges.missing()
        if missing:
            self._rounds += 1
            if self._rounds > MAX_REQ_ROUNDS:
                self._fail(105, 'Too many REQ rounds', 'REQ rounds')
                return
            self._send_block(REQ, pack_req(missing[:MAX_REQ]), awaited=True)
            return
        problem = self.host.rx_finish(self.info, self.compressed)
        if problem is None:
            self.state = 'CHECK'        # MD5/unpack in a worker thread (not in the port thread)
            return
        self._fin_result(problem)

    def _fin_result(self, problem: str):
        if problem:
            logger.warning(f"{self._tag()} DIDADIT: {problem}, file not stored")
            self._err(102, 'MD5 validation error')
            self.error = problem
            self._finish()
            return
        self._send_block(FINACK)
        self.ok = True
        self._finish()
