"""
POP3 server of the BBS: TCP listener, connection limits, STLS handshake, sockets (doc/protokolle/bbs_pop3.md 2, 5,
6). Tk-free, standard library only.

Two threads, like the Telnet server:
- the server thread (selectors) accepts (admit, limits), reads, writes and runs the TLS handshake - it never
  waits on a hash or the DB;
- the worker thread runs every connection (pop3_conn.Pop3Conn: lines, limits, timers, the session with its
  password hash and DB reads), its timers (the 1 s PASS delay) and the revocation. What a connection sends comes
  back to the server thread through a queue and a wake socket.
Every exception ends only its session (one ERROR line, throttled), never the server.
"""
import heapq
import itertools
import logging
import queue
import selectors
import socket
import ssl
import threading
import time

from bbs.mail_server import pop3_session as ps
from bbs.mail_server.mail_net import host, is_local_bind
from bbs.mail_server.mail_tls import tls_context, tls_problem
from bbs.mail_server.pop3_conn import LINE_MAX, READ_AHEAD, Pop3Conn
from cfg.log_helpers import log_throttled
from cfg.logger_config import logger
from fnc.socket_fnc import set_listen_reuse

INBUF_MAX = LINE_MAX * READ_AHEAD       # bytes handed to the worker and not answered yet: no more reading
OUT_MAX = 256 * 1024                    # answer bytes not sent yet: no more reading
TLS_HANDSHAKE_MAX = 20.0
ACCEPT_PAUSE = 1.0
TICK_EVERY = 0.5
SERVICE = 'pop3'

__all__ = ('Pop3Server', 'check_config', 'tls_context', 'tls_problem')


def check_config(cfg: dict) -> str:
    if not cfg.get('on'):
        return 'off'
    port = cfg.get('port')
    if not isinstance(port, int) or isinstance(port, bool) or not 1024 <= port <= 65535:
        return 'no_port'
    return ''


class _Timer:
    __slots__ = ('cancelled',)

    def __init__(self):
        self.cancelled = False

    def cancel(self):
        self.cancelled = True


class _Client:
    """ the socket side of one connection (server thread); conn lives in the worker """
    __slots__ = ('sock', 'ip', 'port', 'conn', 'outbuf', 'pending', 'backlog', 'close_after', 'tls_after',
                 'handshake', 'closed', 'registered', 'lost')

    def __init__(self, sock, ip, port):
        self.sock = sock
        self.ip = ip
        self.port = port
        self.conn = None                # set by the worker
        self.outbuf = bytearray()
        self.pending = 0                # bytes given to the worker, not taken yet
        self.backlog = 0                # bytes the connection keeps (lines waiting behind a PASS delay)
        self.close_after = False        # the connection closed: close the socket when outbuf is out
        self.tls_after = False          # STLS: start the handshake when outbuf is out
        self.handshake = 0.0            # > 0: TLS handshake running since
        self.closed = False
        self.registered = False
        self.lost = False               # the worker knows the connection is over


class Pop3Server:
    """ NNTP (nntp_server.NntpServer) is the same server with its own connection class and names """
    CONN_CLS = Pop3Conn
    NAME = 'POP3'
    E_BUSY = ps.E_BUSY
    LOGGED_IN = ps.TRANSACTION
    TLS_WORD = 'STLS'
    INBUF_MAX = INBUF_MAX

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
        self._shut = threading.Event()        # the worker sent every connection its last words
        self._draining = False
        self._jobs = queue.Queue()
        self._done = queue.Queue()
        self._clients = {}
        self._conns = set()                   # worker: the connections of this server
        self._timers = []                     # worker: heap of (due, n, handle, fnc, args)
        self._seq = itertools.count()
        self._accept_paused_until = 0.0
        self.counts = {'accepted': 0, 'refused': 0, 'busy': 0}
        self.problem = ''
        self.local = ('', 0)

    @property
    def cfg(self) -> dict:
        return dict(self._cfg)

    @property
    def tls_reason(self) -> str:
        return self.ctx.tls_reason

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
            logger.warning(f'{self.NAME}: cannot listen on port {port}: {ex.strerror or type(ex).__name__}')
            return False, 'bind_failed'
        self._lsock = lsock
        self.local = (bind, port)
        self._wake_r, self._wake_w = socket.socketpair()
        self._wake_r.setblocking(False)
        self._sel = selectors.DefaultSelector()
        self._sel.register(lsock, selectors.EVENT_READ, None)
        self._sel.register(self._wake_r, selectors.EVENT_READ, 'wake')
        self._stop.clear()
        self._shut.clear()
        self.sec.register((bind, port))
        if self._cfg.get('allow_plain'):
            if is_local_bind(bind):     # R68: only this computer can reach it, logins from it are allowed anyway
                logger.info(f'{self.NAME}: allow_plain is on, the server listens on loopback only: plain text '
                            'logins come from this computer only')
            else:
                logger.warning(f'{self.NAME}: plain text logins allowed from every address (allow_plain): '
                               'passwords go unencrypted over the network')
        self.problem = ''
        self._worker = threading.Thread(target=self._work, name=f'{self.NAME}-Worker', daemon=True)
        self._worker.start()
        self._thread = threading.Thread(target=self._run, name=f'{self.NAME}-Server', daemon=True)
        self._thread.start()
        logger.info(f"{self.NAME}: listening on {'loopback' if is_local_bind(bind) else 'network'} port {port}"
                    f"{', ' + self.TLS_WORD if self.ctx.ssl is not None else ''}")
        return True, ''

    def stop(self, timeout: float = 3.0, unregister: bool = True):
        """ every session gets '-ERR [SYS/TEMP] server shutting down' and is closed without UPDATE """
        if self._thread is None:
            return
        if self._worker is not None and self._worker.is_alive():
            self._jobs.put(('shutdown', None, None))
            self._shut.wait(timeout)
        self._stop.set()
        self._wake()
        self._thread.join(timeout)
        self._thread = None
        self._jobs.put(None)
        if self._worker is not None:
            self._worker.join(timeout)
            self._worker = None
        if unregister and not self._draining:
            self.sec.unregister()
        logger.info(f'{self.NAME}: stopped')

    def shutdown(self, timeout: float = 3.0):
        """ PoPT ends (bbs close): the same as stop """
        self.stop(timeout)

    def drain(self, timeout: float = 2.0) -> bool:
        """ new settings (spec 9): close only the listener (and its registration); the sessions run to their
        end, then the threads stop by themselves. Waits until the port is free for the new listener. """
        if not self.running:
            return True
        self._drained.clear()
        self._done.put(('drain', None, None))
        self._wake()
        done = self._drained.wait(timeout)
        self.sec.unregister()
        return done

    @property
    def draining(self) -> bool:
        return self._draining

    def revoke(self, call: str) -> int:
        """ access off / password changed (6.16): the sessions of this call end at once, without UPDATE """
        call = str(call or '').upper().split('-')[0]
        if not call or not self.running:
            return 0
        self._jobs.put(('revoke', call, None))
        return sum(1 for c in list(self._clients.values()) if c.conn is not None and c.conn.session.call == call)

    def status(self) -> dict:
        clients = list(self._clients.values())
        return dict(self.counts, running=self.running, problem=self.problem, tls=self.ctx.ssl is not None,
                    tls_reason=self.ctx.tls_reason, clients=len(clients),
                    logged_in=sum(1 for c in clients if c.conn is not None and c.conn.state == self.LOGGED_IN),
                    bind=self.local[0], port=self.local[1])

    # ------------------------------------------------------------------ worker thread
    def _call_later(self, delay, fnc, *args):
        handle = _Timer()
        heapq.heappush(self._timers, (self._clock() + float(delay), next(self._seq), handle, fnc, args))
        return handle

    def _run_timers(self):
        now = self._clock()
        while self._timers and self._timers[0][0] <= now:
            _due, _n, handle, fnc, args = heapq.heappop(self._timers)
            if not handle.cancelled:
                self._guard('timer', None, fnc, *args)

    def _guard(self, kind, conn, fnc, *args):
        try:
            fnc(*args)
        except Exception as ex:     # noqa: BLE001 - one connection, never the worker
            log_throttled(logger, logging.ERROR, ('pop3_worker', kind, type(ex).__name__),
                          f'{self.NAME}: worker error ({type(ex).__name__}), session closed')
            if conn is not None and not conn.closed:
                try:
                    conn.connection_lost()
                except Exception:     # noqa: BLE001 - it is closed anyway
                    pass

    def _new_conn(self, client):
        def send(data, c=client):
            self._done.put(('send', c, data))

        def close(c=client):
            self._conns.discard(c.conn)
            self._done.put(('close', c, None))

        def start_tls(c=client):
            self._done.put(('tls', c, None))
        conn = self.CONN_CLS(self.ctx, client.ip, client.port, send=send, close=close, start_tls=start_tls,
                        call_later=self._call_later, clock=self._clock)
        client.conn = conn
        self._conns.add(conn)
        conn.start()

    def _work(self):
        next_tick = self._clock() + TICK_EVERY
        while True:
            wait = next_tick - self._clock()
            if self._timers:
                wait = min(wait, self._timers[0][0] - self._clock())
            try:
                job = self._jobs.get(timeout=max(0.01, wait))
            except queue.Empty:
                job = False
            if job is None:
                return
            if job:
                self._job(*job)
            self._run_timers()
            if self._clock() >= next_tick:
                next_tick = self._clock() + TICK_EVERY
                for conn in list(self._conns):
                    self._guard('tick', conn, conn.tick)
            self._wake()

    def _job(self, kind, client, arg):
        if kind == 'open':
            try:
                self._new_conn(client)
            except Exception as ex:     # noqa: BLE001 - this connection only
                log_throttled(logger, logging.ERROR, ('pop3_open', type(ex).__name__),
                              f'{self.NAME}: connection not started ({type(ex).__name__})')
                self._done.put(('close', client, None))
            return
        if kind == 'revoke':
            for other in list(self._conns):
                if other.session.call == client:        # here client is the base call
                    self._guard(kind, other, other.revoke)
            return
        if kind == 'shutdown':
            for other in list(self._conns):
                self._guard(kind, other, other.shutdown)
            self._done.put(('shut', None, None))
            return
        conn = client.conn if client is not None else None
        if kind == 'feed':
            if conn is not None:
                self._guard(kind, conn, conn.feed, arg)
                self._done.put(('taken', client, (len(arg), conn.backlog)))
            else:
                self._done.put(('taken', client, (len(arg), 0)))
        elif kind == 'lost':
            if conn is not None:
                self._guard(kind, conn, conn.connection_lost)
        elif kind == 'tls_ready':
            if conn is not None:
                self._guard(kind, conn, conn.tls_ready)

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
                for key, mask in self._sel.select(timeout=0.25):
                    if key.data is None:
                        self._accept()
                    elif key.data == 'wake':
                        self._drain_wake()
                    else:
                        self._guarded(key.data, mask)
                self._results()
                self._timeouts()
        except Exception as ex:     # noqa: BLE001 - the server thread must end cleanly and say why
            logger.error(f'{self.NAME}: server stopped by error ({type(ex).__name__})', exc_info=True)
            self.problem = 'error'
        finally:
            self._results()
            for client in list(self._clients.values()):
                self._send_now(client)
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
                          f'{self.NAME}: connection error ({type(ex).__name__}), session closed')
            self._close(client, 'error')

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
                          f'{self.NAME}: accept failed ({type(ex).__name__}), paused')
            return
        ip = str(addr[0])
        if not self._admit(ip):
            self.counts['refused'] += 1
            self._drop_sock(sock)
            return
        if not self.sec.admit(ip):
            self._left(ip)
            self.counts['refused'] += 1
            self._drop_sock(sock)
            return
        total = len(self._clients)
        same = sum(1 for c in self._clients.values() if c.ip == ip)
        if total >= int(self._cfg.get('max_conn', 8)) or same >= int(self._cfg.get('max_conn_ip', 3)):
            self._left(ip)
            self.counts['busy'] += 1        # a limit of spec 5: no security event (6.5)
            try:
                sock.setblocking(False)
                sock.send(self.E_BUSY)
            except OSError:
                pass    # closing anyway
            self._drop_sock(sock)
            return
        client = _Client(sock, ip, int(addr[1]))
        try:
            sock.setblocking(False)
            self._clients[sock.fileno()] = client
            self._sel.register(sock, selectors.EVENT_READ, client)
        except (OSError, ValueError, KeyError) as ex:
            # SECURITY>BBS-73 KANN 2: the socket went before it was registered - _close frees its places (_left)
            log_throttled(logger, logging.WARNING, ('pop3_register', type(ex).__name__),
                          f'{self.NAME}: connection not registered ({type(ex).__name__})')
            client.lost = True          # the worker never heard of it
            self._close(client, 'register')
            return
        self.counts['accepted'] += 1
        client.registered = True
        self._jobs.put(('open', client, None))

    def _admit(self, ip) -> bool:
        """ before the security system and the limits: the server's own say (radio.RadioMixin, PRIO 105); True
        here. A True is followed by exactly one _left(ip) (a refusal after it or the end of the connection) """
        return True

    def _left(self, ip):
        """ the counterpart of a True _admit (radio.RadioMixin) """

    @staticmethod
    def _drop_sock(sock):
        try:
            sock.close()
        except OSError:
            pass    # closing anyway

    # ------------------------------------------------------------------ read
    def _recv(self, client):
        try:
            return client.sock.recv(4096)
        except (ssl.SSLWantReadError, ssl.SSLWantWriteError, BlockingIOError):
            return None
        except (ConnectionError, ssl.SSLError, OSError):
            return b''

    def _read(self, client):
        for _ in range(8):      # an SSL socket may hold more than select sees
            if not self._may_read(client):
                break
            data = self._recv(client)
            if data is None:
                break
            if not data:
                self._close(client, 'closed')
                return
            client.pending += len(data)
            self._jobs.put(('feed', client, data))
        self._interest(client)

    def _may_read(self, client) -> bool:
        return not client.closed and not client.close_after and not client.tls_after and not client.handshake \
            and client.pending + client.backlog < self.INBUF_MAX and len(client.outbuf) < OUT_MAX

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
            if kind == 'shut':
                self._shut.set()
                continue
            if client is None or client.closed:
                continue
            if kind == 'send':
                client.outbuf += arg
                self._flush(client)
            elif kind == 'taken':
                taken, backlog = arg
                client.pending = max(0, client.pending - taken)
                client.backlog = backlog
            elif kind == 'close':
                client.lost = True              # the connection ended itself: nothing to tell the worker
                client.close_after = True
                self._flush(client)
            elif kind == 'tls':
                if self.ctx.ssl is None:
                    client.close_after = True
                else:
                    client.tls_after = True
                self._flush(client)
            if not client.closed:
                self._interest(client)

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

    # ------------------------------------------------------------------ TLS
    def _start_tls(self, client):
        client.tls_after = False
        self._unregister(client)
        self._clients.pop(client.sock.fileno(), None)
        try:
            client.sock = self.ctx.ssl.wrap_socket(client.sock, server_side=True, do_handshake_on_connect=False)
        except (OSError, ssl.SSLError):
            self._close(client, 'tls')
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
        self._jobs.put(('tls_ready', client, None))
        self._interest(client)

    # ------------------------------------------------------------------ write
    def _flush(self, client):
        if client.closed or client.handshake:
            return
        while client.outbuf:
            try:
                sent = client.sock.send(bytes(client.outbuf[:65536]))
            except (BlockingIOError, ssl.SSLWantWriteError, ssl.SSLWantReadError):
                break
            except (ConnectionError, ssl.SSLError, OSError):
                self._close(client, 'closed')
                return
            if not sent:
                break
            del client.outbuf[:sent]
        if not client.outbuf:
            if client.close_after:
                self._close(client, 'done')
                return
            if client.tls_after:
                self._start_tls(client)
                return
        self._interest(client)

    @staticmethod
    def _send_now(client):
        """ last words (shutdown): one try, never blocks """
        if client.closed or client.handshake or not client.outbuf:
            return
        try:
            client.sock.send(bytes(client.outbuf))
        except (OSError, ssl.SSLError):
            pass    # closing anyway

    def _interest(self, client):
        if client.closed or client.handshake:
            return
        events = selectors.EVENT_READ if self._may_read(client) else 0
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

    # ------------------------------------------------------------------ timers of the server thread
    def _timeouts(self):
        now = self._clock()
        for client in list(self._clients.values()):
            if client.handshake and now - client.handshake > TLS_HANDSHAKE_MAX:
                self._close(client, 'tls')
            elif not client.closed and not client.registered and self._may_read(client):
                self._interest(client)  # room again after the worker took its lines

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
        self._left(client.ip)
        if not client.lost:
            client.lost = True
            self._jobs.put(('lost', client, None))
        if reason not in ('done', 'closed', 'shutdown'):
            logger.debug(f'{self.NAME}: {host(client.ip)} closed ({reason})')
