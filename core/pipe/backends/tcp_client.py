"""
TCP client backend of the pipe tool (P3b S4; fixes S2 'no reconnect').

- Name resolution in a short helper thread (getaddrinfo has no timeout), the connect is non-blocking: the loop
  never waits for the network. A resolution that takes longer than RESOLVE_TIMEOUT_S counts as failed.
- After a lost or refused connection: reconnect with backoff 2, 4, ... 60 s (state 'waiting'), when reconnect is
  on; else state 'error' and the backend stays closed.
- On connect: send_at_init goes to the server, c_text goes to AX.25; flush_rx_at_init drops what the server sends in
  the first FLUSH_S seconds (its greeting).
Called only from the PipeLoop thread. Tk-free, Python >= 3.8.
"""
import errno
import ipaddress
import socket
import threading
import time

from cfg.logger_config import logger
from core.pipe.backends.base import Backend, Backoff

RECV_MAX = 4096
RESOLVE_TIMEOUT_S = 10.0
CONNECT_TIMEOUT_S = 20.0        # a target that drops SYNs: give up before the kernel's ~2 min (review SOLL-3)
FLUSH_S = 0.4


class TcpClientBackend(Backend):
    kind = 'tcp-client'

    def __init__(self, host='', port=0, send_at_init=b'', c_text=b'', flush_rx_at_init=False, reconnect=True,
                 clock=time.time):
        super().__init__(clock=clock)
        self.host, self.port = str(host or ''), int(port or 0)
        self.send_at_init, self.c_text = bytes(send_at_init or b''), bytes(c_text or b'')
        self.flush_rx_at_init, self.reconnect = bool(flush_rx_at_init), bool(reconnect)
        self._sock = None
        self._connecting = False
        self._connected_at = 0.0
        self._connect_started = 0.0
        self._resolve = None            # [thread, result ip or '', error, started]
        self._resolver = None           # last helper thread: a new one only after it ended (review NIT-1)
        self._to_ax25 = bytearray()
        self._out = bytearray()
        self._backoff = Backoff()
        self.connects = 0

    @property
    def client_connected(self) -> bool:
        return self._sock is not None and not self._connecting

    def fileno(self):
        return self._sock.fileno() if self._sock is not None and not self._connecting else None

    def write_fileno(self):
        return self._sock.fileno() if self._sock is not None else None

    @property
    def wants_write(self) -> bool:
        return self._connecting or bool(self._out)

    def pending(self) -> bool:
        """ data for AX.25 waits here (c_text): the loop asks read() without the socket being readable """
        return bool(self._to_ax25)

    # ------------------------------------------------------------------ life cycle
    def open(self):
        if not self.host or not 0 < self.port < 65536:
            self._set_state('error', 'no valid server address/port')
            return
        self._set_state('starting')
        self._start_resolve()

    def _start_resolve(self):
        try:
            ipaddress.ip_address(self.host)
            self._resolve = [None, self.host, '', self._clock()]
            return
        except ValueError:
            pass                        # a name: resolve it in a helper thread
        res = [None, '', '', self._clock()]

        def work():
            try:
                info = socket.getaddrinfo(self.host, self.port, socket.AF_INET, socket.SOCK_STREAM)
                res[1] = info[0][4][0] if info else ''
            except OSError as ex:
                res[2] = repr(ex)
        th = threading.Thread(target=work, name='PoPT-PipeResolve', daemon=True)
        res[0] = th
        self._resolve = res
        self._resolver = th
        th.start()

    def tick(self, now=None):
        now = self._clock() if now is None else now
        if self._connecting and now - self._connect_started > CONNECT_TIMEOUT_S:
            self._lost('connect timed out')
            return
        if self.state == 'waiting' and self._sock is None and self._resolve is None and now >= self._backoff.due:
            if self._resolver is not None and self._resolver.is_alive():
                return                  # the hanging lookup of the last try still runs: no second helper
            self._set_state('starting')
            self._start_resolve()
        res = self._resolve
        if res is None:
            return
        th = res[0]
        if th is not None and th.is_alive():
            if now - res[3] > RESOLVE_TIMEOUT_S:
                self._resolve = None
                self._fail(now, 'name resolution timed out')
            return
        ip, err = res[1], res[2]            # read only after the helper ended (it writes them)
        self._resolve = None
        if not ip:
            self._fail(now, f'name not resolved: {err}')
            return
        self._connect(ip, now)

    def _connect(self, ip, now):
        sock = None
        try:
            sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            sock.setblocking(False)
            rc = sock.connect_ex((ip, self.port))
        except OSError as ex:
            if sock is not None:
                sock.close()            # review NIT-2: no fd until the GC
            self._fail(now, f'connect failed: {ex!r}')
            return
        if rc not in (0, errno.EINPROGRESS, errno.EWOULDBLOCK, getattr(errno, 'WSAEWOULDBLOCK', -1)):
            sock.close()
            self._fail(now, f'connect failed: {errno.errorcode.get(rc, rc)}')
            return
        self._sock, self._connecting = sock, rc != 0
        self._connect_started = now
        if rc == 0:
            self._up(now)

    def on_writable(self):
        if self._connecting and self._sock is not None:
            err = self._sock.getsockopt(socket.SOL_SOCKET, socket.SO_ERROR)
            if err:
                self._lost(f'connect failed: {errno.errorcode.get(err, err)}')
                return
            self._connecting = False
            self._up(self._clock())
        if self._out and self._sock is not None and not self._connecting:
            try:
                n = self._sock.send(bytes(self._out))
                del self._out[:n]
            except (BlockingIOError, InterruptedError):
                return
            except OSError as ex:
                self._lost(f'send failed: {ex!r}')

    def _up(self, now):
        self._connected_at = now
        self._backoff.reset()
        self.connects += 1
        self._set_state('up')
        logger.info("Pipe tcp-client: connected")
        if self.send_at_init:
            self._out += self.send_at_init
        if self.c_text:
            self._to_ax25 += self.c_text

    def _fail(self, now, error):
        if self.reconnect:
            wait = self._backoff.fail(now)
            self._set_state('waiting', f'{error}, next try in {wait} s')
        else:
            self._set_state('error', error)
        logger.info(f"Pipe tcp-client: {error}")

    def _lost(self, error):
        self._close_sock()
        self._fail(self._clock(), error)

    def close(self):
        self._resolve = None
        self._close_sock()
        self._set_state('off')

    def _close_sock(self):
        sock, self._sock, self._connecting = self._sock, None, False
        self._out = bytearray()
        if sock is None:
            return
        try:
            sock.close()
        except OSError:
            pass                        # already closed

    # ------------------------------------------------------------------ data
    def read(self, room: int) -> bytes:
        if self._sock is not None and not self._connecting and room > 0:
            try:
                data = self._sock.recv(min(RECV_MAX, room))
            except (BlockingIOError, InterruptedError):
                data = None
            except OSError as ex:
                self._lost(f'receive failed: {ex!r}')
                data = None
            if data == b'':
                self._lost('server closed the connection')
            elif data:
                if self.flush_rx_at_init and self._clock() - self._connected_at < FLUSH_S:
                    data = b''              # greeting of the server: dropped
                self._to_ax25 += data
        if self._to_ax25 and room > 0:
            out = bytes(self._to_ax25[:room])
            del self._to_ax25[:room]
            return out
        return b''

    def write(self, data: bytes) -> int:
        if self._sock is None or self._connecting:
            return 0 if self.state in ('starting', 'waiting') else len(data)   # keep while (re)connecting
        if self._out:
            self.on_writable()
            if self._out:
                return 0
        try:
            return self._sock.send(data)
        except (BlockingIOError, InterruptedError):
            return 0
        except OSError as ex:
            self._lost(f'send failed: {ex!r}')
            return 0
