"""
TCP server backend of the pipe tool (P3b S4). One client at a time (more clients = P8).

- Listens on (host, port), default 127.0.0.1 (PIPE_TCP_DEFAULT_ADDR, SECURITY-57); a bind error is retried with
  backoff (state 'waiting'), e.g. while an old socket still holds the address.
- core/security service 'pipe' as before: register_service, the warning for a server not on loopback, accept()
  (ban/allow list/flood), check_data() on the first data, allow()/allow_tx() and count() on every block.
- A client that leaves (or is closed by security) ends only the client: the server keeps listening (the old pipe
  closed the whole pipe and the listening socket, DOKU>CORE-2).
- When a client connects: send_at_init goes to the client, c_text goes to AX.25 (read()).
- Without a client, data from AX.25 is dropped (as before).
Everything non-blocking, called only from the PipeLoop thread. Tk-free, Python >= 3.8.
"""
import logging
import socket
import time

from cfg.log_helpers import log_throttled
from cfg.logger_config import logger
from core.pipe.backends.base import Backend, Backoff

RECV_MAX = 4096


def _security():
    from core.security import get_security
    return get_security()


class TcpServerBackend(Backend):
    kind = 'tcp-server'

    def __init__(self, host='127.0.0.1', port=8023, port_id=-1, send_at_init=b'', c_text=b'', security=None,
                 clock=time.time):
        super().__init__(clock=clock)
        self.host, self.port, self.port_id = str(host), int(port), int(port_id)
        self.send_at_init, self.c_text = bytes(send_at_init or b''), bytes(c_text or b'')
        self._sec = security
        self._srv = None
        self._cli = None
        self._cli_ip = ''
        self._checked = True
        self._to_ax25 = bytearray()
        self._out = bytearray()             # send_at_init not yet taken by the client
        self._backoff = Backoff()
        self.clients = 0

    # ------------------------------------------------------------------ helpers
    def sec(self):
        return self._sec if self._sec is not None else _security()

    @property
    def client_connected(self) -> bool:
        return self._cli is not None

    def fileno(self):
        sock = self._cli if self._cli is not None else self._srv
        return sock.fileno() if sock is not None else None

    def write_fileno(self):
        return self._cli.fileno() if self._cli is not None else None

    @property
    def wants_write(self) -> bool:
        return bool(self._out)

    def pending(self) -> bool:
        """ data for AX.25 waits here (c_text, or what did not fit): read() without a readable socket """
        return bool(self._to_ax25)

    # ------------------------------------------------------------------ life cycle
    def open(self):
        self._set_state('starting')
        self._bind()

    def _bind(self):
        try:
            srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            srv.bind((self.host, self.port))
            srv.listen(1)
            srv.setblocking(False)
        except OSError as ex:
            try:
                srv.close()
            except (OSError, UnboundLocalError):
                pass                        # socket never made / already closed
            wait = self._backoff.fail(self._clock())
            self._set_state('waiting', f'bind failed: {ex!r}, next try in {wait} s')
            return
        self._srv = srv
        self._backoff.reset()
        self._set_state('up')
        try:
            from ax25.ax25_util.ax25UI_Pipe import warn_pipe_server_not_loopback
            self.sec().register_service('pipe', proto='tcp', port_id=self.port_id, local=(self.host, self.port))
            warn_pipe_server_not_loopback(self.host, self.port, self.port_id)
        except Exception as ex:     # security bookkeeping must not stop the pipe
            logger.error(f"Pipe tcp-server: security registration failed: {ex!r}")

    def tick(self, now=None):
        now = self._clock() if now is None else now
        if self._srv is None and self.state == 'waiting' and now >= self._backoff.due:
            self._bind()

    def close(self):
        self._drop_client()
        if self._srv is not None:
            try:
                self._srv.close()
            except OSError:
                pass                        # already closed
            self._srv = None
            try:
                self.sec().unregister_service('pipe', port_id=self.port_id)
            except Exception as ex:     # security bookkeeping only (review NIT-6)
                logger.debug(f"Pipe tcp-server: unregister failed: {ex!r}")
        self._set_state('off')

    # ------------------------------------------------------------------ data
    def read(self, room: int) -> bytes:
        if self._cli is None:
            self._accept()
        elif room > 0:
            self._recv(room)
        if self._to_ax25 and room > 0:
            out = bytes(self._to_ax25[:room])
            del self._to_ax25[:room]
            return out
        return b''

    def _accept(self):
        if self._srv is None:
            return
        try:
            cli, addr = self._srv.accept()
        except (BlockingIOError, InterruptedError):
            return
        except OSError as ex:
            log_throttled(logger, logging.WARNING, ('pipe_srv_accept', self.port_id, type(ex).__name__),
                          f"Pipe tcp-server: accept failed: {ex!r}")
            return
        ip = addr[0] if addr else ''
        try:
            ok = self.sec().accept('pipe', ip, port_id=self.port_id)
        except Exception as ex:     # security down: refuse rather than let anyone in
            logger.error(f"Pipe tcp-server: security accept failed: {ex!r}")
            ok = False
        if not ok:
            # a server not on loopback can be flooded from outside: throttled (review SOLL-4)
            log_throttled(logger, logging.WARNING, ('pipe_srv_refused', self.port_id),
                          "Pipe tcp-server: client refused (security)")
            try:
                cli.close()
            except OSError:
                pass                        # already gone
            return
        cli.setblocking(False)
        self._cli, self._cli_ip, self._checked = cli, ip, False
        self.clients += 1
        logger.info("Pipe tcp-server: client connected")
        if self.send_at_init:
            self._out += self.send_at_init
        if self.c_text:
            self._to_ax25 += self.c_text

    def _recv(self, room):
        try:
            data = self._cli.recv(min(RECV_MAX, room))
        except (BlockingIOError, InterruptedError):
            return
        except OSError as ex:
            logger.info(f"Pipe tcp-server: client lost: {ex!r}")
            self._drop_client()
            return
        if not data:
            logger.info("Pipe tcp-server: client closed the connection, listening again")
            self._drop_client()
            return
        sec = self.sec()
        try:
            if not sec.allow('pipe', self._cli_ip):
                logger.warning("Pipe tcp-server: client banned, closing it")
                self._drop_client()
                return
            if not self._checked:
                self._checked = True
                if not sec.check_data('pipe', self._cli_ip, data, 'text', self.port_id):
                    logger.warning("Pipe tcp-server: foreign protocol from the client, closing it")
                    self._drop_client()
                    return
            sec.count('pipe', self._cli_ip, rx=len(data), port_id=self.port_id)
        except Exception as ex:     # security error: close the client, keep listening
            logger.error(f"Pipe tcp-server: security check failed: {ex!r}")
            self._drop_client()
            return
        self._to_ax25 += data

    def write(self, data: bytes) -> int:
        if self._cli is None:
            return len(data)                # no client: dropped (as before)
        try:
            if not self.sec().allow_tx('pipe', self._cli_ip):
                self._drop_client()
                return len(data)
        except Exception as ex:     # security error: close the client, drop the data
            logger.error(f"Pipe tcp-server: security send check failed: {ex!r}")
            self._drop_client()
            return len(data)
        if self._out:
            self.on_writable()
            if self._out:
                return 0                    # greeting first
        try:
            n = self._cli.send(data)
        except (BlockingIOError, InterruptedError):
            return 0
        except OSError as ex:
            logger.info(f"Pipe tcp-server: sending to the client failed: {ex!r}")
            self._drop_client()
            return len(data)
        try:
            self.sec().count('pipe', self._cli_ip, tx=n, port_id=self.port_id)
        except Exception:           # counting is statistics only
            pass
        return n

    def on_writable(self):
        """ the greeting (send_at_init) before any other data """
        if not self._out or self._cli is None:
            return
        try:
            n = self._cli.send(bytes(self._out))
            del self._out[:n]
        except (BlockingIOError, InterruptedError):
            return
        except OSError:
            self._drop_client()

    def _drop_client(self):
        """ _to_ax25 is kept on purpose: what the client sent before it left still goes to air (review NIT-4) """
        cli, self._cli, self._cli_ip = self._cli, None, ''
        self._out = bytearray()
        if cli is None:
            return
        try:
            cli.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass                            # not connected any more
        try:
            cli.close()
        except OSError:
            pass                            # already closed
