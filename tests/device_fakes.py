"""
PRIO 39 G0: test devices for the device ports (KISS TCP, AGWPE TCP, KISS serial, Linux kernel).
No hardware, no radio: the fakes run in threads on 127.0.0.1 (ports from 10093 on), a PTY stands in
for the serial line (Linux/macOS), the kernel socket is a mock.

* FakeKissTnc   - KISS TCP server: logs what the port sends (data frames, parameter frames), plays a
                  script of frames to the port, closes the link, accepts again (restart).
* FakeAgwpe     - AGWPE TCP server: answers R/G/k like a soundmodem, logs K frames, sends K frames.
* PtySerial     - pseudo terminal pair: the port opens .path with pyserial, the test is the TNC.
* FakeRawSocket - stand-in for the AF_PACKET socket of the kernel port (recv script, sendall log).
* make_port()   - builds a real port class with a config dict and a minimal handler.
"""
import os
import socket
import struct
import threading
import time
from types import SimpleNamespace
from unittest import mock

from ax25.ax25_l2.ax25dec_enc import AX25Frame
from ax25.ax25_l2.ax25Kiss import Kiss, KissDeframer
from ax25.ax25_l2.ax25AGWPE import AGWPEDeframer
from ax25.ax25_ports import ax25Port as port_mod

HOST = '127.0.0.1'
PORT_BASE = 10093
AGW_HEADER = 36


# ------------------------------------------------------------------ frames
def ui_frame_bytes(src='MD1ABC', dst='MD2XYZ', text=b'g0') -> bytes:
    f = AX25Frame()
    f.from_call.call = src
    f.to_call.call = dst
    f.ctl_byte.cmd = True
    f.ctl_byte.UIcByte()
    f.pid_byte.text()
    f.payload = text
    f.encode_ax25frame()
    return bytes(f.data_bytes)


def tx_frame(raw: bytes):
    """ object with .data_bytes like the frames the port loop hands to _tx_device """
    return SimpleNamespace(data_bytes=bytearray(raw))


def wait_for(cond, timeout=5.0, step=0.01) -> bool:
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if cond():
            return True
        time.sleep(step)
    return bool(cond())


# ------------------------------------------------------------------ ports
def minimal_handler():
    return SimpleNamespace(is_running=True, get_MH=None,
                           port_manager=SimpleNamespace(rx_echo={}, rx_echo_on=False))


def port_cfg(port_id: int, typ: str, param, **extra) -> dict:
    cfg = dict(parm_PortNr=port_id, parm_PortName=f'G0-{port_id}', parm_PortTyp=typ, parm_PortParm=param,
               parm_kiss_is_on=True, parm_baud=1200, parm_kiss_TXD=30, parm_kiss_Pers=160,
               parm_kiss_Slot=30, parm_kiss_Tail=15, parm_kiss_F_Duplex=0)
    cfg.update(extra)
    return cfg


def make_port(cls, cfg: dict, handler=None):
    """ the real constructor (it opens the device) with cfg as the port config """
    store = SimpleNamespace(get_port_CFG_fm_id=lambda port_id: cfg)
    with mock.patch.object(port_mod, 'POPT_CFG', store):
        return cls(cfg['parm_PortNr'], handler or minimal_handler())


def drain_rx(port, timeout=2.0, want=1) -> list:
    """ calls port._rx() like the port loop until `want` frames came (or timeout) -> [raw ax25 bytes] """
    got = []
    end = time.monotonic() + timeout
    while time.monotonic() < end and len(got) < want:
        buf = port._rx()
        if buf is not None and getattr(buf, 'raw_data', None):
            got.append(bytes(buf.raw_data))
    return got


# ------------------------------------------------------------------ TCP base
class _TcpFake:
    """ one client at a time; accept again after close_client() (a TNC/soundmodem restart) """

    def __init__(self, n_from=0):
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        for n in range(n_from, n_from + 200):
            try:
                self.sock.bind((HOST, PORT_BASE + n))
                break
            except OSError:
                continue
        else:
            self.sock.bind((HOST, 0))
        self.port = self.sock.getsockname()[1]
        self.address = (HOST, self.port)
        self.sock.listen(1)
        self.sock.settimeout(0.05)
        self.conn = None
        self.accepted = 0
        self.raw_in = bytearray()       # every byte the port sent
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._refusing = False
        self._th = threading.Thread(target=self._run, daemon=True)
        self._th.start()

    def _run(self):
        while not self._stop.is_set():
            if self.conn is None:
                if self._refusing:
                    time.sleep(0.02)
                    continue
                try:
                    conn, _addr = self.sock.accept()
                except (socket.timeout, OSError):
                    continue
                conn.settimeout(0.02)
                self._reset_stream()
                with self._lock:
                    self.conn = conn
                    self.accepted += 1
                self.on_connect(conn)
                continue
            try:
                data = self.conn.recv(4096)
            except socket.timeout:
                continue
            except OSError:
                self._drop()
                continue
            if not data:
                self._drop()
                continue
            with self._lock:
                self.raw_in += data
            self.on_data(data)

    def _drop(self):
        with self._lock:
            conn, self.conn = self.conn, None
        if conn is not None:
            try:
                conn.close()
            except OSError:
                pass

    # hooks
    def _reset_stream(self):
        pass

    def on_connect(self, conn):
        pass

    def on_data(self, data: bytes):
        pass

    # test side
    def send(self, data: bytes):
        conn = self.conn
        if conn is None:
            raise OSError('no client')
        conn.sendall(data)

    def close_client(self):
        """ the TNC/soundmodem drops the link (the port sees EOF) """
        conn = self.conn
        if conn is not None:
            try:
                conn.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
        self._drop()

    def refuse(self):
        """ the TNC/soundmodem is gone: listening socket closed, every connect is refused (G1 backoff) """
        self._refusing = True
        try:
            self.sock.close()
        except OSError:
            pass
        self.close_client()

    def wait_client(self, timeout=3.0, count=1) -> bool:
        return wait_for(lambda: self.conn is not None and self.accepted >= count, timeout)

    def close(self):
        self._stop.set()
        self.close_client()
        try:
            self.sock.close()
        except OSError:
            pass
        self._th.join(2)


# ------------------------------------------------------------------ KISS TCP
class FakeKissTnc(_TcpFake):
    """ KISS TNC on TCP. frames: data frames the port sent [(channel, raw)]; params: [(command, value bytes)] """

    def __init__(self, n_from=0):
        self.kiss = Kiss({'parm_kiss_is_on': True})
        self.frames = []
        self.params = []
        self._deframer = KissDeframer()
        super().__init__(n_from)

    def _reset_stream(self):
        self._deframer = KissDeframer()

    def on_data(self, data: bytes):
        for kiss_frame in self._deframer.feed(data):
            body = bytes(kiss_frame).strip(b'\xc0')     # the deframer keeps FEND ... FEND
            if not body:
                continue
            if body[0] & 0x0F == 0:
                raw, ch = self.kiss.decode_tnc_multi_ch(bytearray(kiss_frame))
                if raw is not None:
                    self.frames.append((ch, bytes(raw)))
            else:
                self.params.append((body[0] & 0x0F, body[1:]))

    def hear(self, raw: bytes, channel=0):
        """ the TNC heard raw on the air and hands it to the port """
        self.send(bytes(self.kiss.encode_tnc(bytearray(raw), channel)))


# ------------------------------------------------------------------ AGWPE TCP
def agw_frame(kind: str, port=0, data=b'', call_from=b'', call_to=b'', pid=0) -> bytes:
    header = bytearray(AGW_HEADER)
    header[0] = port
    header[4] = ord(kind)
    header[6] = pid
    header[8:18] = call_from[:10].ljust(10, b'\x00')
    header[18:28] = call_to[:10].ljust(10, b'\x00')
    header[28:32] = struct.pack('<I', len(data))
    return bytes(header) + data


class FakeAgwpe(_TcpFake):
    """ AGWPE server. requests: kinds the port asked for ('R', 'G', 'k', ...); k_frames: [(agw port, raw ax25)].
        G4: asked: [(kind, agw port)]; 'g' answers fixed capabilities, 'y' answers `outstanding` (None: no
        answer, like a server without 'y') """

    def __init__(self, n_from=0, ports=('Port1 fake soundmodem',), answer=True, outstanding=0):
        self.ports = list(ports)
        self.answer = answer
        self.outstanding = outstanding
        self.requests = []
        self.asked = []
        self.k_frames = []
        self._deframer = AGWPEDeframer()
        super().__init__(n_from)

    def _reset_stream(self):
        self._deframer = AGWPEDeframer()

    def on_data(self, data: bytes):
        for frame in self._deframer.feed(data):
            frame = bytes(frame)
            kind = chr(frame[4])
            self.requests.append(kind)
            self.asked.append((kind, frame[0]))
            if kind == 'K':
                self.k_frames.append((frame[0], frame[AGW_HEADER + 1:]))
            elif self.answer and kind == 'R':
                self.send(agw_frame('R', data=struct.pack('<II', 2005, 127)))
            elif self.answer and kind == 'G':
                text = f'{len(self.ports)};' + ''.join(f'{p};' for p in self.ports)
                self.send(agw_frame('G', data=text.encode() + b'\x00'))
            elif self.answer and kind == 'k':
                self.send(agw_frame('k', data=b''))
            elif self.answer and kind == 'g':
                # 9600 Bd, traffic, TX delay 30, tail 15, persistence 63, slot 10, MaxFrame 7, 0 links, rx bytes
                self.send(agw_frame('g', port=frame[0], data=bytes([3, 0, 30, 15, 63, 10, 7, 0]) + bytes(4)))
            elif self.answer and kind == 'y' and self.outstanding is not None:
                self.send(agw_frame('y', port=frame[0], data=struct.pack('<I', self.outstanding)))

    def hear(self, raw: bytes, port=0):
        """ the soundmodem heard raw (one KISS port byte + ax25, like 'K' frames) """
        self.send(agw_frame('K', port=port, data=b'\x00' + raw))


# ------------------------------------------------------------------ serial (PTY)
class PtySerial:
    """ PTY pair: the port opens .path with pyserial, the test reads/writes .master as the TNC.
        Linux/macOS only (os.openpty); skip the test elsewhere. """

    def __init__(self):
        self.master, self.slave = os.openpty()
        self.path = os.ttyname(self.slave)
        os.set_blocking(self.master, False)
        self.kiss = Kiss({'parm_kiss_is_on': True})
        self._deframer = KissDeframer()
        self.raw_in = bytearray()

    def read_all(self, wait=0.3) -> bytes:
        end = time.monotonic() + wait
        out = bytearray()
        while time.monotonic() < end:
            try:
                chunk = os.read(self.master, 4096)
            except (BlockingIOError, OSError):
                time.sleep(0.01)
                continue
            if chunk:
                out += chunk
        self.raw_in += out
        return bytes(out)

    def kiss_frames(self, wait=0.3) -> list:
        """ data frames the port sent since the last call [(channel, raw)] """
        out = []
        for kiss_frame in self._deframer.feed(self.read_all(wait)):
            body = bytes(kiss_frame).strip(b'\xc0')
            if body and body[0] & 0x0F == 0:
                raw, ch = self.kiss.decode_tnc_multi_ch(bytearray(kiss_frame))
                if raw is not None:
                    out.append((ch, bytes(raw)))
        return out

    def hear(self, raw: bytes, channel=0):
        os.write(self.master, bytes(self.kiss.encode_tnc(bytearray(raw), channel)))

    def unplug(self):
        """ the USB adapter is pulled: the TNC side goes away """
        for fd in (self.master, self.slave):
            try:
                os.close(fd)
            except OSError:
                pass
        self.master = self.slave = -1

    def close(self):
        self.unplug()


# ------------------------------------------------------------------ kernel (AF_PACKET)
class FakeRawSocket:
    """ stand-in for socket.socket(AF_PACKET, SOCK_RAW, ETH_P_ALL): recv() plays `script`
        (bytes, or an exception instance to raise), then socket.timeout. sendall() is logged.
        fileno(): a real descriptor (socketpair) that poll()/select() see readable while the script has
        items (R29: the kernel port waits with wait_readable() before recv) """
    instances = []

    def __init__(self, *args, script=(), bind_error=None, **kwargs):
        self.args = args
        self.script = list(script)
        self.bind_error = bind_error
        self.bound = None
        self.sent = []
        self.closed = False
        self.timeout = None
        self._ready_r, self._ready_w = socket.socketpair()
        self._ready = False
        FakeRawSocket.instances.append(self)

    def _sync_ready(self):
        if self.script and not self._ready:
            self._ready_w.send(b'r')
            self._ready = True
        elif not self.script and self._ready:
            self._ready_r.recv(1)
            self._ready = False

    def fileno(self):
        if self.closed:
            return -1
        self._sync_ready()
        return self._ready_r.fileno()

    def bind(self, address):
        if self.bind_error is not None:
            raise self.bind_error
        self.bound = address

    def settimeout(self, value):
        self.timeout = value

    def recv(self, n):
        if not self.script:
            raise socket.timeout
        item = self.script.pop(0)
        self._sync_ready()
        if isinstance(item, BaseException):
            raise item
        if isinstance(item, tuple):         # G5: (data, pkttype)
            item = item[0]
        return item[:n]

    def recvfrom(self, n):
        """ G5: (data, (ifname, proto, pkttype, hatype, hwaddr)); a script item (data, pkttype) sets pkttype """
        pkttype = 0                         # PACKET_HOST
        if self.script and isinstance(self.script[0], tuple):
            pkttype = self.script[0][1]
        data = self.recv(n)
        return data, (str((self.bound or ('ax0',))[0]), 3, pkttype, 3, b'')

    def sendall(self, data):
        self.sent.append(bytes(data))

    def close(self):
        self.closed = True
        for sock in (self._ready_r, self._ready_w):
            sock.close()
