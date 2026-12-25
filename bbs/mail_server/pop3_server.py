"""
POP3 server of the BBS: TCP listener, STLS, limits, timers (doc/protokolle/bbs_pop3.md 2, 5, 6). Tk-free,
standard library only.

Two threads, like the Telnet server:
- the server thread (selectors) accepts, reads, writes, keeps the timers and asks the quick security checks
  (admit, check_first, allowed, count) - it never waits on a hash or the DB;
- the worker thread runs Pop3Session.handle() (password hash, UserDB, DB), one command at a time, in order,
  and the session ends (report, maildrop lock). Answers come back through a queue and a wake socket.
Every exception ends only its session (one ERROR line, throttled), never the server.
"""
import logging
import os
import queue
import selectors
import socket
import ssl
import threading
import time
from collections import deque

from bbs.mail_server import pop3_session as ps
from bbs.mail_server.mail_net import host, is_local_bind
from cfg.log_helpers import log_throttled
from cfg.logger_config import logger
from fnc.socket_fnc import set_listen_reuse

LINE_MAX = 255                  # bytes incl. CRLF (spec 2.2)
LONG_LINES_MAX = 3
READ_AHEAD = 16                 # PIPELINING: lines read ahead at most
INBUF_MAX = LINE_MAX * READ_AHEAD
OUT_MAX = 256 * 1024
SESSION_MAX = 2 * 3600.0
RECHECK_EVERY = 30.0            # revocation backstop (6.16): access and password of TRANSACTION sessions
TLS_HANDSHAKE_MAX = 20.0
ACCEPT_PAUSE = 1.0
SERVICE = 'pop3'


def tls_problem(cert: str, key: str) -> str:
    """ '' if STLS can be offered with these files, else a reason (setup and state line) """
    if not cert or not key:
        return 'tls_off'
    for path in (cert, key):
        if not os.path.isfile(path):
            return 'tls_missing'
    if os.name == 'posix':
        try:
            if os.stat(key).st_mode & 0o077:
                return 'tls_key_mode'
        except OSError:
            return 'tls_missing'
    return ''


def tls_context(cert: str, key: str):
    """ -> (ssl.SSLContext or None, reason) """
    reason = tls_problem(cert, key)
    if reason:
        return None, reason
    try:
        ctx = ssl.create_default_context(ssl.Purpose.CLIENT_AUTH)
        ctx.minimum_version = ssl.TLSVersion.TLSv1_2
        ctx.load_cert_chain(cert, key)
    except (OSError, ssl.SSLError, ValueError) as ex:
        logger.warning(f'POP3: TLS certificate not loaded ({type(ex).__name__}), STLS off')
        return None, 'tls_bad'
    return ctx, ''


def check_config(cfg: dict) -> str:
    if not cfg.get('on'):
        return 'off'
    port = cfg.get('port')
    if not isinstance(port, int) or not 1024 <= port <= 65535:
        return 'no_port'
    return ''


class _Client:
    __slots__ = ('sock', 'ip', 'session', 'inbuf', 'outbuf', 'lines', 'busy', 'due', 'close_after', 'skipping',
                 'long_lines', 'first', 'started', 'last', 'tls', 'handshake', 'closed', 'registered', 'tls_wait')

    def __init__(self, sock, ip, session, now):
        self.sock = sock
        self.ip = ip
        self.session = session
        self.inbuf = b''
        self.outbuf = bytearray()
        self.lines = deque()            # (line, t_recv) waiting for the worker
        self.busy = False               # one line at the worker
        self.due = None                 # (send_at, Reply): an answer waiting for its delay (PASS)
        self.close_after = False        # close when outbuf is empty
        self.skipping = False           # dropping the rest of a too long line
        self.long_lines = 0
        self.first = True
        self.started = now
        self.last = now
        self.tls = False
        self.handshake = 0.0            # > 0: TLS handshake running since
        self.closed = False
        self.registered = False         # in the selector (not while it may not read and has nothing to send)
        self.tls_wait = False           # +OK of STLS on its way: no line to the worker, nothing read


class Pop3Server:
    def __init__(self, cfg: dict, ctx, clock=time.time):
        self._cfg = dict(cfg or {})
        self.ctx = ctx
        self.sec = ctx.sec
        self._clock = clock
        self._sel = None
        self._lsock = None
        self._wake_r = self._wake_w = None
        self._thread = None
        self._worker = None
        self._stop = threading.Event()
        self._drained = threading.Event()     # listener closed by drain()
        self._draining = False
        self._jobs = queue.Queue()
        self._done = queue.Queue()
        self._clients = {}
        self._ssl = None
        self._accept_paused_until = 0.0
        self._last_recheck = 0.0
        self.counts = {'accepted': 0, 'refused': 0, 'busy': 0}
        self.problem = ''
        self.tls_reason = ''
        self.local = ('', 0)

    # ------------------------------------------------------------------ control
    @property
    def running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def start(self):
        """ -> (ok, reason) """
        if self.running:
            return True, ''
        reason = check_config(self._cfg)
        if reason:
            self.problem = reason
            return False, reason
        bind, port = str(self._cfg.get('bind') or '127.0.0.1'), int(self._cfg['port'])
        if bind == 'localhost':
            bind = '127.0.0.1'
        self._ssl, self.tls_reason = tls_context(self._cfg.get('tls_cert', ''), self._cfg.get('tls_key', ''))
        self.ctx.tls_ready = self._ssl is not None
        family = socket.AF_INET6 if ':' in bind else socket.AF_INET
        lsock = None
        try:
            lsock = socket.socket(family, socket.SOCK_STREAM)
            set_listen_reuse(lsock)
            lsock.bind((bind, port))
            lsock.listen(8)
            lsock.setblocking(False)
        except OSError as ex:
            if lsock is not None:
                lsock.close()
            self.problem = 'bind_failed'
            logger.warning(f'POP3: cannot listen on port {port}: {ex.strerror or type(ex).__name__}')
            return False, 'bind_failed'
        self._lsock = lsock
        self.local = (bind, port)
        self._wake_r, self._wake_w = socket.socketpair()
        self._wake_r.setblocking(False)
        self._sel = selectors.DefaultSelector()
        self._sel.register(lsock, selectors.EVENT_READ, None)
        self._sel.register(self._wake_r, selectors.EVENT_READ, 'wake')
        self._stop.clear()
        self.sec.register((bind, port))
        if self._cfg.get('allow_plain'):
            logger.warning('POP3: plain text logins allowed from every address (allow_plain): passwords go '
                           'unencrypted over the network')
        self.problem = ''
        self._last_recheck = self._clock()
        self._worker = threading.Thread(target=self._work, name='POP3-Worker', daemon=True)
        self._worker.start()
        self._thread = threading.Thread(target=self._run, name='POP3-Server', daemon=True)
        self._thread.start()
        logger.info(f"POP3: listening on {'loopback' if is_local_bind(bind) else 'network'} port {port}"
                    f"{', STLS' if self._ssl else ''}")
        return True, ''

    def stop(self, timeout: float = 3.0, unregister: bool = True):
        """ every session gets E_SHUTDOWN and is closed without UPDATE """
        if self._thread is None:
            return
        self._stop.set()
        self._wake()
        self._thread.join(timeout)
        self._thread = None
        self._jobs.put(None)
        if self._worker is not None:
            self._worker.join(timeout)
            self._worker = None
        if unregister:
            self.sec.unregister()
        logger.info('POP3: stopped')

    def drain(self, timeout: float = 2.0) -> bool:
        """ new settings (spec 9): close only the listener; the sessions run to their end, then the threads
        stop by themselves. Waits until the port is free for the new listener. """
        if not self.running:
            return True
        self._drained.clear()
        self._done.put(('drain', None, None))
        self._wake()
        return self._drained.wait(timeout)

    @property
    def draining(self) -> bool:
        return self._draining

    def revoke(self, call: str) -> int:
        """ access off / password changed (6.16): end the sessions of this call at once, without UPDATE """
        call = str(call or '').upper().split('-')[0]
        if not call or not self.running:
            return 0
        self._done.put(('revoke', call, None))
        self._wake()
        return sum(1 for c in list(self._clients.values()) if c.session.call == call)

    def status(self) -> dict:
        sessions = list(self._clients.values())
        return dict(self.counts, running=self.running, problem=self.problem, tls=self._ssl is not None,
                    tls_reason=self.tls_reason, clients=len(sessions),
                    logged_in=sum(1 for c in sessions if c.session.state == ps.TRANSACTION),
                    bind=self.local[0], port=self.local[1])

    # ------------------------------------------------------------------ worker thread
    def _work(self):
        while True:
            job = self._jobs.get()
            if job is None:
                return
            kind, client, arg = job
            try:
                if kind == 'line':
                    line, t_recv = arg
                    reply = client.session.handle(line)
                    self._done.put(('reply', client, (reply, t_recv)))
                elif kind == 'end':
                    client.session.end(arg)
                elif kind == 'recheck':
                    for other in arg:
                        session = other.session
                        if session.state == ps.TRANSACTION and \
                                not self.ctx.auth.still_allowed(session.call, session.fingerprint):
                            self._done.put(('revoke_client', other, None))
            except Exception as ex:     # noqa: BLE001 - one job, never the worker
                log_throttled(logger, logging.ERROR, ('pop3_worker', kind, type(ex).__name__),
                              f'POP3: worker error ({type(ex).__name__})')
                if kind == 'line':
                    self._done.put(('reply', client, (ps.Reply(b'-ERR [SYS/TEMP] try again later\r\n', True, 0.0,
                                                               False), arg[1])))
            self._wake()

    # ------------------------------------------------------------------ server thread
    def _wake(self):
        try:
            if self._wake_w is not None:
                self._wake_w.send(b'\0')
        except OSError:
            pass    # wake socket full or closed: the select timeout wakes the loop anyway

    def _run(self):
        try:
            while not self._stop.is_set() and not (self._draining and not self._clients):
                for key, mask in self._sel.select(timeout=self._next_timeout()):
                    if key.data is None:
                        self._accept()
                    elif key.data == 'wake':
                        self._drain_wake()
                    else:
                        self._guarded(key.data, mask)
                self._results()
                self._timers()
        except Exception as ex:     # noqa: BLE001 - the server thread must end cleanly and say why
            logger.error(f'POP3: server stopped by error ({type(ex).__name__})', exc_info=True)
            self.problem = 'error'
        finally:
            for client in list(self._clients.values()):
                self._send_now(client, ps.E_SHUTDOWN)
                self._close(client, 'shutdown')
            for sock in (self._lsock, self._wake_r, self._wake_w):
                try:
                    if sock is not None:
                        sock.close()
                except OSError:
                    pass    # closing anyway
            try:
                self._sel.close()
            except OSError:
                pass    # closing anyway
            self._lsock = self._wake_r = self._wake_w = None
            if self._draining:
                self._jobs.put(None)            # nobody calls stop() for a drained server

    def _guarded(self, client, mask):
        try:
            if client.handshake:
                self._handshake(client)
                return
            if mask & selectors.EVENT_READ:
                self._read(client)
            if not client.closed and mask & selectors.EVENT_WRITE:
                self._flush(client)
        except Exception as ex:     # noqa: BLE001 - ends only this session
            log_throttled(logger, logging.ERROR, ('pop3_conn', type(ex).__name__),
                          f'POP3: connection error ({type(ex).__name__}), session closed')
            self._close(client, 'error')

    def _next_timeout(self) -> float:
        now = self._clock()
        due = [c.due[0] - now for c in self._clients.values() if c.due]
        return max(0.05, min([1.0] + due))

    def _drain_wake(self):
        try:
            while self._wake_r.recv(4096):
                pass
        except (BlockingIOError, OSError):
            pass    # nothing more to read

    def _accept(self):
        now = self._clock()
        if now < self._accept_paused_until:
            return
        try:
            sock, addr = self._lsock.accept()
        except BlockingIOError:
            return
        except OSError as ex:
            # EMFILE and friends: pause accepting instead of spinning
            self._accept_paused_until = now + ACCEPT_PAUSE
            log_throttled(logger, logging.WARNING, ('pop3_accept', type(ex).__name__),
                          f'POP3: accept failed ({type(ex).__name__}), paused')
            return
        ip = str(addr[0])
        if not self.sec.admit(ip):
            self.counts['refused'] += 1
            self._drop_sock(sock)
            return
        total = len(self._clients)
        same = sum(1 for c in self._clients.values() if c.ip == ip)
        if total >= int(self._cfg.get('max_conn', 8)) or same >= int(self._cfg.get('max_conn_ip', 3)):
            self.counts['busy'] += 1
            try:
                sock.setblocking(False)
                sock.send(ps.E_BUSY)
            except OSError:
                pass    # closing anyway
            self._drop_sock(sock)
            return
        sock.setblocking(False)
        client = _Client(sock, ip, ps.Pop3Session(self.ctx, ip), now)
        self._clients[sock.fileno()] = client
        self.counts['accepted'] += 1
        self._sel.register(sock, selectors.EVENT_READ, client)
        client.registered = True
        self._queue(client, client.session.greeting())

    @staticmethod
    def _drop_sock(sock):
        try:
            sock.close()
        except OSError:
            pass    # closing anyway

    # ------------------------------------------------------------------ read
    def _recv(self, client) -> bytes:
        try:
            return client.sock.recv(4096)
        except (ssl.SSLWantReadError, ssl.SSLWantWriteError, BlockingIOError):
            return None
        except (ConnectionError, ssl.SSLError, OSError):
            return b''

    def _read(self, client):
        for _ in range(8):      # an SSL socket may hold more than select sees
            data = self._recv(client)
            if data is None:
                break
            if not data:
                self._close(client, 'closed')
                return
            client.last = self._clock()
            self.sec.count(client.ip, rx=len(data))
            if not self.sec.allowed(client.ip):
                self._close(client, 'banned')
                return
            client.inbuf += data
            if not self._split(client):
                return
            if len(client.inbuf) + LINE_MAX * len(client.lines) >= INBUF_MAX:
                break
        self._dispatch(client)
        self._interest(client)

    def _split(self, client) -> bool:
        """ inbuf -> lines; False if the client was closed """
        while True:
            pos = client.inbuf.find(b'\n')
            if client.skipping:
                if pos < 0:
                    client.inbuf = b''
                    return True
                client.inbuf = client.inbuf[pos + 1:]
                client.skipping = False
                continue
            if pos < 0:
                if len(client.inbuf) >= LINE_MAX:
                    client.inbuf = b''
                    client.skipping = True
                    return self._long_line(client)
                return True
            raw, client.inbuf = client.inbuf[:pos + 1], client.inbuf[pos + 1:]
            if len(raw) > LINE_MAX:
                if not self._long_line(client):
                    return False
                continue
            client.long_lines = 0
            line = raw[:-1]
            if line.endswith(b'\r'):
                line = line[:-1]
            if client.first:
                client.first = False
                if not self.sec.check_first(client.ip, raw):
                    self._close(client, 'foreign')
                    return False
            client.lines.append((line, self._clock()))

    def _long_line(self, client) -> bool:
        client.long_lines += 1
        client.first = False
        if client.long_lines >= LONG_LINES_MAX:
            self._send_now(client, ps.E_LONG)
            self._close(client, 'long_lines')
            return False
        self._queue(client, client.session.long_line().data)
        return True

    def _dispatch(self, client):
        """ next line to the worker: one at a time, not while an answer waits or the output is full """
        if client.closed or client.busy or client.due or client.close_after or not client.lines \
                or len(client.outbuf) > OUT_MAX or client.handshake or client.tls_wait:
            return
        line, t_recv = client.lines.popleft()
        client.busy = True
        self._jobs.put(('line', client, (line, t_recv)))

    # ------------------------------------------------------------------ results of the worker
    def _results(self):
        while True:
            try:
                kind, client, arg = self._done.get_nowait()
            except queue.Empty:
                return
            if kind == 'drain':
                self._close_listener()
                continue
            if kind == 'revoke':
                for other in list(self._clients.values()):
                    if other.session.call == client:
                        self._revoke_client(other)
                continue
            if client.closed:
                continue
            if kind == 'revoke_client':
                self._revoke_client(client)
            elif kind == 'reply':
                reply, t_recv = arg
                client.busy = False
                send_at = t_recv + reply.delay
                if reply.delay and send_at > self._clock():
                    client.due = (send_at, reply)
                else:
                    self._answer(client, reply)

    def _close_listener(self):
        if self._lsock is not None:
            try:
                self._sel.unregister(self._lsock)
            except (KeyError, ValueError, OSError):
                pass    # already gone
            try:
                self._lsock.close()
            except OSError:
                pass    # closing anyway
            self._lsock = None
        self._draining = True
        self._drained.set()

    def _revoke_client(self, client):
        client.lines.clear()
        client.due = None
        client.close_after = True           # before the queue: the flush closes when the text is out
        self._queue(client, ps.E_REVOKED)

    def _answer(self, client, reply):
        client.due = None
        if reply.starttls and self._ssl is not None:
            # STARTTLS injection (CVE-2011-0411 class): everything read before the handshake is dropped -
            # before the +OK goes out, so no pipelined line reaches the worker
            client.lines.clear()
            client.inbuf = b''
            client.skipping = False
            client.tls_wait = True          # nothing is dispatched or read until the handshake
            self._queue(client, reply.data)
            client.tls_wait = False
            if client.closed:
                return
            if client.outbuf:
                self._close(client, 'tls')
                return
            self._start_tls(client)
            return
        self._queue(client, reply.data)
        if reply.close:
            client.close_after = True
        self._flush(client)
        self._dispatch(client)
        self._interest(client)

    # ------------------------------------------------------------------ TLS
    def _start_tls(self, client):
        self._unregister(client)
        del self._clients[client.sock.fileno()]
        try:
            client.sock = self._ssl.wrap_socket(client.sock, server_side=True, do_handshake_on_connect=False)
        except (OSError, ssl.SSLError):
            client.closed = True
            self._jobs.put(('end', client, 'tls'))
            return
        client.handshake = self._clock()
        self._clients[client.sock.fileno()] = client
        self._sel.register(client.sock, selectors.EVENT_READ, client)
        client.registered = True
        self._handshake(client)

    def _handshake(self, client):
        try:
            client.sock.do_handshake()
        except ssl.SSLWantReadError:
            self._sel.modify(client.sock, selectors.EVENT_READ, client)
            return
        except ssl.SSLWantWriteError:
            self._sel.modify(client.sock, selectors.EVENT_WRITE, client)
            return
        except (ssl.SSLError, OSError):
            self._close(client, 'tls')
            return
        client.handshake = 0.0
        client.tls = True
        client.first = False
        client.session.tls_started()
        self._interest(client)

    # ------------------------------------------------------------------ write
    def _queue(self, client, data: bytes):
        if client.closed or not data:
            return
        client.outbuf += data
        self._flush(client)
        self._interest(client)

    def _flush(self, client):
        if client.closed or client.handshake:
            return
        while client.outbuf:
            if not self.sec.allowed(client.ip):
                self._close(client, 'banned')
                return
            try:
                sent = client.sock.send(bytes(client.outbuf[:65536]))
            except (BlockingIOError, ssl.SSLWantWriteError, ssl.SSLWantReadError):
                break
            except (ConnectionError, ssl.SSLError, OSError):
                self._close(client, 'closed')
                return
            if not sent:
                break
            self.sec.count(client.ip, tx=sent)
            del client.outbuf[:sent]
        if not client.outbuf:
            if client.close_after:
                self._close(client, 'done')
                return
            self._dispatch(client)
        self._interest(client)

    def _send_now(self, client, data: bytes):
        """ last words (shutdown, too many long lines): one try, never blocks """
        if client.closed or client.handshake:
            return
        try:
            client.sock.send(bytes(client.outbuf) + data)
        except (OSError, ssl.SSLError):
            pass    # closing anyway

    def _interest(self, client):
        if client.closed or client.handshake:
            return
        if client.close_after and not client.outbuf:
            self._close(client, 'done')
            return
        events = 0
        if not client.close_after and not client.tls_wait and len(client.inbuf) < INBUF_MAX \
                and len(client.lines) < READ_AHEAD:
            events |= selectors.EVENT_READ
        if client.outbuf:
            events |= selectors.EVENT_WRITE
        if not events:
            self._unregister(client)    # parked: nothing to read now, nothing to send (no busy loop)
            return
        try:
            if client.registered:
                self._sel.modify(client.sock, events, client)
            else:
                self._sel.register(client.sock, events, client)
                client.registered = True
        except (KeyError, ValueError, OSError):
            pass    # socket already gone: _close follows

    def _unregister(self, client):
        if client.registered:
            client.registered = False
            try:
                self._sel.unregister(client.sock)
            except (KeyError, ValueError, OSError):
                pass    # already gone

    # ------------------------------------------------------------------ timers
    def _timers(self):
        now = self._clock()
        for client in list(self._clients.values()):
            if client.closed:
                continue
            if client.due and client.due[0] <= now:
                self._answer(client, client.due[1])
                if client.closed:
                    continue
            if client.handshake:
                if now - client.handshake > TLS_HANDSHAKE_MAX:
                    self._close(client, 'tls')
                continue
            state = client.session.state
            idle = float(self._cfg.get('idle_trans' if state == ps.TRANSACTION else 'idle_auth', 60))
            if client.busy or client.due:
                continue
            if now - client.last > idle or now - client.started > SESSION_MAX:
                self._send_now(client, b'-ERR [SYS/TEMP] timeout\r\n')
                self._close(client, 'timeout')
        if now - self._last_recheck >= RECHECK_EVERY:
            self._last_recheck = now
            sessions = [c for c in self._clients.values() if c.session.state == ps.TRANSACTION]
            if sessions:
                self._jobs.put(('recheck', None, sessions))

    def _close(self, client, reason: str):
        if client.closed:
            return
        client.closed = True
        self._unregister(client)
        for key, value in list(self._clients.items()):
            if value is client:
                del self._clients[key]
        try:
            client.sock.close()
        except OSError:
            pass    # closing anyway
        # the session ends in the worker: it may be just handling a line of this client
        self._jobs.put(('end', client, reason))
        if reason not in ('done', 'closed', 'shutdown'):
            logger.debug(f'POP3: {host(client.ip)} closed ({reason})')
