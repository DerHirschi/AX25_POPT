"""
Loopback test frame for the file transfer core (DEV-FileTransfer S0 / F0.1).

Two FT endpoints talk through fake connections, without Tk, threads, ports or
data/ of the checkout:

    lb = FtLoopback(pac_len=64)
    lb.start_tx('/tmp/x/file.bin', 'AutoBin')
    lb.run()                       # pumps until both sides are idle
    lb.rx.ft_obj                   # receiving FileTransport (None when done)

FakeFtConn mimics the parts of ax25Connection the FT core uses
(send_data(file_trans=True), the TX buffer properties, RNR, parm_PacLen/MaxFrame)
and copies the RX/cron hooks of ax25Connection (_ft_check_incoming_ft,
_ft_handle_rx, _ft_queue_handling, _ft_cron). Frames are cut at pac_len like I-frames;
`frame_cut` can override the cut for tests across frame borders.
Data that is not consumed by a transfer ends up in `qso_rx` (what the QSO window shows).
Not a test module itself (no test_ prefix).
"""
import atexit as _atexit
import os as _os
import shutil as _shutil
import tempfile as _tempfile
import threading as _threading
import time as _time

from ax25.ax25_ft.ax25FileTransfer import FileTransport, ft_discard_rx, ft_rx_header_lookup
from ax25.ax25_ft import ft_history as _ft_history

# every FT test imports this module: the transfer history never goes to data/ of the checkout
_HIST_DIR = _tempfile.mkdtemp(prefix='ft_hist_')
_ft_history.use_file(_os.path.join(_HIST_DIR, 'ft_history.json'))
_atexit.register(_shutil.rmtree, _HIST_DIR, True)


WORKER_WAIT_S = 120.0
WORKER_THREADS = ('FT-DIDADIT-prep', 'ft-didadit-check', 'FT-TX-load', 'FT-TX-zip')


def worker_busy() -> bool:
    """ an FT worker thread (ax25FileTransfer) is running """
    return any(t.name in WORKER_THREADS and t.is_alive() for t in _threading.enumerate())


class FakeFtConn:
    def __init__(self, call: str, pac_len=128, max_frame=3):
        self.to_call_str = ''           # text call, ax25Connection overwrites it on '*** connected to'
        self.to_call_str_add = ''       # L2 call of the peer (fixed)
        self.is_incoming_conn = False
        self.my_call_str = call
        self.parm_PacLen = pac_len
        self.parm_MaxFrame = max_frame
        self.is_RNR = False
        self.tx_wire = bytearray()       # sent, not yet on the link
        self.ft_queue = []
        self.ft_obj = None
        self.ft_discard = None          # blocks of an aborted DIDADIT reception (ax25Connection, FT-QSO1)
        self.rx_buf_last_data = b''
        self.qso_rx = b''
        self.sent_blocked = b''         # non-FT data dropped while a transfer runs
        self.peer = None

    # -- TX side, as ax25Connection
    def send_data(self, data, file_trans=False):
        if self.ft_obj is not None and not file_trans:
            if self.ft_obj.send_chat(data):     # as ax25Connection: #BIN# operator chat
                return True
            self.sent_blocked += bytes(data)
            return False
        self.tx_wire += bytes(data)
        return True

    @property
    def get_tx_buff_len(self):
        return len(self.tx_wire)

    @property
    def get_tx_buff(self):
        return bytes(self.tx_wire)

    @property
    def is_tx_buff_empty(self):
        return not self.tx_wire

    def clear_tx_buff(self):
        self.tx_wire = bytearray()

    def set_RNR(self):
        self.is_RNR = True

    def unset_RNR(self):
        self.is_RNR = False

    # -- RX side, copy of ax25Connection._link_rx_data FT part
    def rx_frame(self, data: bytes):
        data = ft_discard_rx(self, data)        # as ax25Connection, before the FT header lookup
        if not data:
            return
        self._ft_check_incoming_ft(data)
        if not self._ft_handle_rx(data):
            self.qso_rx += data
        self.rx_buf_last_data = data

    def _ft_check_incoming_ft(self, data):
        if self.ft_obj is None:
            ret = ft_rx_header_lookup(data=data, last_pack=self.rx_buf_last_data)
            if ret:
                self.ft_obj = ret
                self.ft_obj.connection = self

    def _ft_handle_rx(self, data):
        if self.ft_obj is None:
            return False
        return self.ft_obj.ft_rx(data)

    def _ft_cron(self):
        if self._ft_queue_handling():
            return self.ft_obj.ft_crone()
        return False

    def _ft_queue_handling(self):
        if self.ft_obj is not None:
            if self.ft_obj.done:
                self.qso_rx += bytes(self.ft_obj.ft_rx_buf)
                self.ft_obj = None
                if self.ft_queue:
                    self.ft_obj = self.ft_queue[0]
                    self.ft_queue = self.ft_queue[1:]
                    return True
                return False
            return True
        if self.ft_queue:
            self.ft_obj = self.ft_queue[0]
            self.ft_queue = self.ft_queue[1:]
            return True
        return False


class FtLoopback:
    """ tx (call MD1TX) <-> rx (call MD2RX); synchronous pump, no real time needed """

    def __init__(self, pac_len=128, max_frame=3, frame_cut=None, link_frames=None):
        """ link_frames: at most this many frames per direction and step (a slow link), None = all """
        self.tx = FakeFtConn('MD1TX', pac_len, max_frame)
        self.rx = FakeFtConn('MD2RX', pac_len, max_frame)
        self.tx.to_call_str, self.rx.to_call_str = 'MD2RX', 'MD1TX'
        self.tx.to_call_str_add, self.rx.to_call_str_add = 'MD2RX', 'MD1TX'
        self.rx.is_incoming_conn = True     # MD1TX connected to us (MD2RX)
        self.tx.peer, self.rx.peer = self.rx, self.tx
        self.frame_cut = frame_cut or pac_len
        self.link_frames = link_frames
        self.wire_log = []              # (from_call, frame)

    def start_tx(self, path: str, protocol: str, tx_wait=0):
        ft = FileTransport(filename=path, protocol=protocol, connection=self.tx,
                           tx_wait=tx_wait, direction='TX')
        ft.ft_init()        # as the send dialog (gui/ft/guiFileTX.py _change_settings)
        self.tx.ft_queue.append(ft)
        return ft

    def inject_rx(self, data: bytes):
        """ a frame from a foreign station (no FT object on the TX side) """
        self.rx.rx_frame(data)

    def _move(self, src: FakeFtConn, dst: FakeFtConn):
        moved = False
        n = 0
        while src.tx_wire and (self.link_frames is None or n < self.link_frames):
            n += 1
            frame = bytes(src.tx_wire[:self.frame_cut])
            del src.tx_wire[:self.frame_cut]
            self.wire_log.append((src.my_call_str, frame))
            dst.rx_frame(frame)
            moved = True
        return moved

    def step(self):
        self.tx._ft_cron()
        self.rx._ft_cron()
        a = self._move(self.tx, self.rx)
        b = self._move(self.rx, self.tx)
        return a or b

    def run(self, max_steps=5000, max_wait_s=WORKER_WAIT_S):
        """ True when both sides are idle. A step without progress while an FT worker thread runs (DIDADIT MD5 /
            packing / file check, TX load) waits for the thread instead of counting: under full load the steps
            ran out before the worker was done (flake R66: 'lb.run() False : DIDADIT'). max_wait_s bounds that
            waiting in wall time, so a real hang still fails. """
        idle = 0
        steps = 0
        deadline = _time.monotonic() + max_wait_s
        while steps < max_steps:
            if self.step():
                idle = 0
                steps += 1
                continue
            if self.tx.ft_obj is None and self.rx.ft_obj is None \
                    and not self.tx.ft_queue and not self.rx.ft_queue:
                idle += 1
                if idle > 3:
                    return True
            else:
                idle = 0
                if worker_busy() and _time.monotonic() < deadline:
                    _time.sleep(0.002)      # the protocol waits for its worker: not a step of the link
                    continue
            steps += 1
        return False


# -- helpers for foreign (raw) senders and the download directory

def yapp_frame(typ: int, data: bytes = b'') -> bytes:
    return bytes([typ, len(data) & 0xFF]) + data


def yapp_hd(name: bytes, size: int) -> bytes:
    """ YAPP header (SOH) as a foreign station sends it """
    return yapp_frame(0x01, name + b'\x00' + str(size).encode() + b'\x00')


def yapp_raw_send(lb: FtLoopback, name: bytes, data: bytes, size=None, steps=4):
    """
    Plays a foreign YAPP sender against lb.rx: SI, HD, DT..., EF, ET.
    Returns what lb.rx answered (bytes, in order).
    """
    return yapp_raw_send_batch(lb, [(name, data, size)], steps)


def yapp_raw_send_batch(lb: FtLoopback, files, steps=4):
    """
    A foreign YAPP sender with several files after one SI (batch): SI, then HD/DT.../EF per file
    (files: (name, data, size or None)), ET. Returns what lb.rx answered.
    """
    answers = b''

    def pump(n=steps):
        nonlocal answers
        for _ in range(n):
            lb.rx._ft_cron()
            if lb.rx.tx_wire:
                answers += bytes(lb.rx.tx_wire)
                lb.rx.tx_wire = bytearray()

    lb.inject_rx(b'\x05\x01')                       # SI
    pump()
    for name, data, size in files:
        lb.inject_rx(yapp_hd(name, len(data) if size is None else size))
        pump()
        for i in range(0, len(data), 200):
            lb.inject_rx(yapp_frame(0x02, data[i:i + 200]))
            pump(1)
        lb.inject_rx(b'\x03\x01')                   # EF
        pump()
    lb.inject_rx(b'\x04\x01')                       # ET
    pump(10)
    return answers


def autobin_raw_send(lb: FtLoopback, name: bytes, data: bytes, size=None, crc=0, steps=4):
    """ Plays a foreign AutoBIN sender against lb.rx. Returns lb.rx's answers. """
    answers = b''

    def pump(n=steps):
        nonlocal answers
        for _ in range(n):
            lb.rx._ft_cron()
            if lb.rx.tx_wire:
                answers += bytes(lb.rx.tx_wire)
                lb.rx.tx_wire = bytearray()

    size = len(data) if size is None else size
    lb.inject_rx(b'#BIN#%d#|%d#$00000000#' % (size, crc) + name + b'\r')
    pump()
    if b'#OK#' in answers:
        for i in range(0, len(data), 200):
            lb.inject_rx(data[i:i + 200])
            pump(1)
    pump(10)
    return answers


def ft_env(dl_dir: str, **cfg):
    """
    Context manager: the FT core reads this configuration instead of POPT_CFG ft_cfg.
    The transfer history (ft_history) goes to a temp file, never to data/.
    Default for tests: receive into dl_dir, policy 'always', free space: only the fixed floor;
    keyword arguments override single keys (e.g. rx_policy='ask', rx_max_size_kb=1).
    """
    import contextlib
    from unittest import mock
    import ax25.ax25_ft.ax25FileTransfer as ft_mod
    import ax25.ax25_ft.ft_rx_guard as guard_mod
    from cfg.ft_cfg import normalize_ft_cfg
    raw = dict(rx_dir=dl_dir, rx_policy='always', rx_min_free_mb=0)
    raw.update(cfg)

    def load():
        return normalize_ft_cfg(raw)

    @contextlib.contextmanager
    def env():
        import os
        import tempfile
        from ax25.ax25_ft import ft_history
        hist_dir = tempfile.mkdtemp(prefix='ft_hist_')
        with mock.patch.object(ft_mod, 'load_ft_cfg', load), \
                mock.patch.object(guard_mod, 'load_ft_cfg', load), \
                mock.patch.object(ft_history, '_path', os.path.join(hist_dir, 'ft_history.json')), \
                mock.patch.object(ft_history, '_entries', None):
            try:
                yield raw
            finally:
                import shutil
                ft_history.flush()          # written by a background thread: done before the folder goes
                shutil.rmtree(hist_dir, ignore_errors=True)

    return env()


def tree_files(root: str):
    """ all files below root (relative paths), to see what a transfer wrote """
    import os
    out = []
    for base, _dirs, files in os.walk(root):
        for f in files:
            out.append(os.path.relpath(os.path.join(base, f), root))
    return sorted(out)
