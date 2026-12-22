"""
TCP server backend of the pipe tool (P3b S4). One client at a time (more clients = P8).

- Listens on (host, port), default 127.0.0.1 (PIPE_TCP_DEFAULT_ADDR, SECURITY-57); a bind error is retried with
  backoff (state 'waiting'), e.g. while an old socket still holds the address.
- core/security service 'pipe' as before: register_service, the warning for a server not on loopback, accept()
  (ban/allow list/flood), check_data() on the first data, allow()/allow_tx() and count() on every block.
- A client that leaves (or is closed by security) ends only the client: the server keeps listening (the old pipe
  closed the whole pipe and the listening socket, DOKU>CORE-2).
- When a client connects: send_at_init goes to the client, c_text goes to AX.25 (read()).
- The first bytes of a session are held back until a line end, HEAD_MAX bytes or HEAD_WAIT s: only then
  check_data() sees a whole request line, whatever room AX.25 has (SECURITY>CORE-5 SOLL-3). An HTTP request line
  closes the client even while the security system is off (a web page can POST to 127.0.0.1).
- Not on loopback only with an active security whitelist 'pipe', checked at bind and at every accept (SOLL-6).
- Without a client, data from AX.25 is dropped (as before).
Everything non-blocking, called only from the PipeLoop thread. Tk-free, Python >= 3.8.
"""
import ipaddress
import logging
import socket
import time

from cfg.log_helpers import log_throttled
from cfg.logger_config import logger
from fnc.socket_fnc import set_listen_reuse
from core.pipe.backends.base import Backend, Backoff

RECV_MAX = 4096
HEAD_MAX = 256          # held back at most (core/security/detect.py BINARY_HEAD: a cut request line is HTTP too)
HEAD_WAIT = 1.0         # s: a typed start without line end goes on after this
SEC_SERVICE = 'pipe'
HTTP_METHODS = (b'GET', b'POST', b'HEAD', b'PUT', b'OPTIONS', b'CONNECT', b'DELETE', b'PATCH', b'PROPFIND',
                b'TRACE')
_HTTP_TARGETS = (b'/', b'*', b'http:', b'https:')


def _security():
    from core.security import get_security
    return get_security()


def loopback_ip(host) -> bool:
    """ an IP literal on loopback; no 'localhost' (/etc/hosts may point it elsewhere) """
    try:
        return ipaddress.ip_address(str(host).strip()).is_loopback
    except ValueError:
        return False


def whitelist_on(sec, service=SEC_SERVICE) -> bool:
    """ security system on and an enabled whitelist with networks for the service (as the TNC2 emulator).
        Security not running or not readable: False (fail closed). """
    try:
        if sec is None or not sec.is_active() or getattr(sec, 'admin', None) is None:
            return False
        ent = sec.admin.get_cfg().get('whitelist', {}).get(service) or {}
    except Exception as ex:
        log_throttled(logger, logging.ERROR, ('pipe_srv_whitelist', type(ex).__name__),
                      f"Pipe tcp-server: whitelist query failed: {ex!r}")
        return False
    return bool(ent.get('enabled')) and bool(ent.get('nets'))


def warn_pipe_server_not_loopback(host, port, port_id=-1) -> bool:
    """ SECURITY-57: a pipe TCP server that does not listen on loopback only is an open way to send on air
    (no login). Warning in the log and a security notice for the sysop; the address is masked, the
    wildcard is named as such. Returns True when it warned. Never raises. (moved here from the old
    ax25UI_Pipe, R40 MUSS-3) """
    if loopback_ip(host):
        return False
    try:
        unspecified = ipaddress.ip_address(str(host).strip()).is_unspecified
    except ValueError:
        unspecified = False
    try:
        from ax25.ax25Error import fmt_addr
        where = f'all addresses ({host}):{port}' if unspecified else fmt_addr((host, port))
    except Exception:           # masking helper missing: never the plain address
        where = 'a network address'
    text = (f"Pipe TCP server on port {port_id} listens on {where}, not only on loopback: whoever reaches it "
            f"can send on air with this station's call (no login). Use 127.0.0.1 or a whitelist.")
    logger.warning(text)
    try:
        _security().notice('pipe', 'open_service', text=text, severity='warn', ref=f'port:{port_id}',
                           key=f'pipe|open_service|{port_id}|{where}')
    except Exception as ex:
        logger.error(f"Pipe: security notice failed: {ex!r}")
    return True


def http_request_line(head: bytes) -> bool:
    """ first non-empty line starts like an HTTP request: METHOD /..., METHOD * or METHOD http(s):... """
    line = bytes(head).lstrip(b'\r\n')
    for method in HTTP_METHODS:
        if line.startswith(method + b' '):
            target = line[len(method) + 1:len(method) + 7].lower()
            return target.startswith(_HTTP_TARGETS)
    return False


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
        self._head = None                   # first bytes of the session, held back; None: checked
        self._head_since = 0.0
        self._to_ax25 = bytearray()
        self._out = bytearray()             # send_at_init not yet taken by the client
        self._backoff = Backoff()
        self.clients = 0
        self.refused = 0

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

    @property
    def local_only(self) -> bool:
        return loopback_ip(self.host)

    # ------------------------------------------------------------------ life cycle
    def open(self):
        self._set_state('starting')
        self._bind()

    def _bind(self):
        if not self.local_only and not whitelist_on(self.sec()):
            # SECURITY>CORE-5 SOLL-6: an open listener lets anybody send on air with this call (no login)
            log_throttled(logger, logging.WARNING, ('pipe_srv_no_whitelist', self.port_id),
                          f"Pipe tcp-server on port {self.port_id}: not on loopback, needs an active security "
                          f"whitelist '{SEC_SERVICE}': not started")
            self._set_state('error', f"not on loopback: needs an active security whitelist '{SEC_SERVICE}'")
            return
        try:
            srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            set_listen_reuse(srv)         # Windows: exclusive, a port in use fails (P11)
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
            self.sec().register_service('pipe', proto='tcp', port_id=self.port_id, local=(self.host, self.port))
            warn_pipe_server_not_loopback(self.host, self.port, self.port_id)
        except Exception as ex:     # security bookkeeping must not stop the pipe
            logger.error(f"Pipe tcp-server: security registration failed: {ex!r}")

    def tick(self, now=None):
        now = self._clock() if now is None else now
        if self._srv is None and self.state == 'waiting' and now >= self._backoff.due:
            self._bind()
        if self._head is not None and self._head and now - self._head_since >= HEAD_WAIT:
            self._release_head()            # typed start without line end: decide with what came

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
            sec = self.sec()
            # whitelist switched off (or security stopped) while listening: no client from outside (SOLL-6)
            ok = (self.local_only or whitelist_on(sec)) and sec.accept(SEC_SERVICE, ip, port_id=self.port_id)
        except Exception as ex:     # security down: refuse rather than let anyone in
            logger.error(f"Pipe tcp-server: security accept failed: {ex!r}")
            ok = False
        if not ok:
            self.refused += 1
            # a server not on loopback can be flooded from outside: throttled (review SOLL-4)
            log_throttled(logger, logging.WARNING, ('pipe_srv_refused', self.port_id),
                          "Pipe tcp-server: client refused (security)")
            try:
                cli.close()
            except OSError:
                pass                        # already gone
            return
        cli.setblocking(False)
        self._cli, self._cli_ip = cli, ip
        self._head, self._head_since = bytearray(), self._clock()
        self.clients += 1
        logger.info("Pipe tcp-server: client connected")
        if self.send_at_init:
            self._out += self.send_at_init
        if self.c_text:
            self._to_ax25 += self.c_text

    def _recv(self, room):
        if self._head is not None:
            room = HEAD_MAX - len(self._head)   # the head is checked whole, whatever room AX.25 has (SOLL-3)
        try:
            data = self._cli.recv(max(1, min(RECV_MAX, room)))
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
            sec.count('pipe', self._cli_ip, rx=len(data), port_id=self.port_id)
        except Exception as ex:     # security error: close the client, keep listening
            logger.error(f"Pipe tcp-server: security check failed: {ex!r}")
            self._drop_client()
            return
        if self._head is None:
            self._to_ax25 += data
            return
        self._head += data
        start = bytes(self._head).lstrip(b'\r\n')
        if len(self._head) >= HEAD_MAX or b'\r' in start or b'\n' in start:
            self._release_head()

    def _release_head(self):
        """ the held start of the session: HTTP request line or a foreign protocol closes the client,
            anything else goes to AX.25 """
        head, self._head = bytes(self._head or b''), None
        if not head or self._cli is None:
            return
        if http_request_line(head):
            self.refused += 1
            log_throttled(logger, logging.WARNING, ('pipe_srv_http', self.port_id),
                          "Pipe tcp-server: HTTP request from the client, closing it")
            try:
                self.sec().report(SEC_SERVICE, self._cli_ip, 'protocol_probe', self.port_id, probe='http',
                                  detail='HTTP request on the pipe server', head=head[:32].hex())
            except Exception as ex:     # reporting only
                logger.debug(f"Pipe tcp-server: security report failed: {ex!r}")
            self._drop_client()
            return
        try:
            ok = self.sec().check_data(SEC_SERVICE, self._cli_ip, head, 'text', self.port_id)
        except Exception as ex:     # security error: close the client, keep listening
            logger.error(f"Pipe tcp-server: security check failed: {ex!r}")
            ok = False
        if not ok:
            logger.warning("Pipe tcp-server: foreign protocol from the client, closing it")
            self._drop_client()
            return
        self._to_ax25 += head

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
        self._head = None                   # an unchecked start never goes on air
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
