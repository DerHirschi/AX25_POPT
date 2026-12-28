"""
One POP3 connection without a socket (doc/protokolle/bbs_pop3.md 2.2, 3.4, 4, 5, 6.2): bytes in, bytes out.
Lines and their limits, the first-line check, PIPELINING in order, the 1 s PASS delay as a timer, idle and
session timeouts, STLS (input read before the handshake is dropped), revocation and shutdown. The command logic
is pop3_session.Pop3Session. Tk-free, standard library only. NNTP (nntp_conn.NntpConn) is the same class with
its own protocol module, line length and name (class attributes PROTO, LINE_MAX, NAME).

The server (pop3_server) runs every connection in its worker thread; tests run it directly:

    conn = Pop3Conn(ctx, ip, send=..., close=..., start_tls=..., call_later=..., clock=...)
    conn.start()                # greeting
    conn.feed(data)             # bytes from the client
    conn.tick()                 # every ~0.5 s: timeouts, revocation backstop
    conn.tls_ready()            # after the TLS handshake the server ran for STLS
    conn.connection_lost()      # the TCP connection broke

send(bytes) and close() are the server's; call_later(delay, fnc, *args) -> handle with cancel() is the timer of the
server loop (never a sleep). Every send asks allow_tx first, every received block allow (a ban ends the session
at once, nothing more is sent).
"""
import logging
import time
from collections import deque

from bbs.mail_server import pop3_session as ps
from cfg.log_helpers import log_throttled
from cfg.logger_config import logger

LINE_MAX = 255                  # bytes incl. CRLF (spec 2.2)
LONG_LINES_MAX = 3              # in a row: the session ends
READ_AHEAD = 16                 # PIPELINING: lines kept while an answer waits (the server stops reading)
SESSION_MAX = 2 * 3600.0
AUTH_MAX = 300.0                # AUTHORIZATION in all from the connection's start, at least idle_auth (spec 5)
TLS_WAIT_MAX = 20.0             # after '+OK Begin TLS' the handshake must be done in this time (L4b, spec 5)
RECHECK_EVERY = 30.0            # revocation backstop (6.16): access and password of a TRANSACTION session
E_TIMEOUT = b'-ERR [SYS/TEMP] timeout\r\n'


class Pop3Conn:
    PROTO = ps                  # the session module: Session class, states, the E_* answers
    NAME = 'POP3'
    LINE_MAX = LINE_MAX
    E_TIMEOUT = E_TIMEOUT
    E_TOO_LONG = None           # the line at SESSION_MAX; None: the service's E_TIMEOUT (NNTP has its own, nntp.md 5)

    def __init__(self, ctx, ip: str, port: int = 0, send=None, close=None, start_tls=None, call_later=None,
                 clock=None):
        self.ctx = ctx
        self.ip = str(ip)
        self.port = int(port or 0)
        self._send_cb = send
        self._close_cb = close
        self._start_tls_cb = start_tls
        self._call_later = call_later
        self._clock = clock or getattr(ctx, 'clock', None) or time.time
        self.session = self.PROTO.Session(ctx, self.ip)
        self.inbuf = b''
        self.lines = deque()
        self.skipping = False           # dropping the rest of a too long line
        self.long_lines = 0
        self.first = True               # the first line goes to check_data (6.2)
        self.waiting = None             # timer handle of an answer that waits for its delay (PASS)
        self.tls_wait = False           # +OK of STLS sent: nothing is taken until the handshake is done
        self.tls_since = 0.0            # when tls_wait began (TLS_WAIT_MAX)
        self.closed = False
        self.reason = ''
        now = self._clock()
        self.started = now
        self.last = now
        self._checked = now
        ctx.conns.add(self)

    # ------------------------------------------------------------------ state
    @property
    def state(self) -> str:
        return self.PROTO.CLOSED if self.closed else self.session.state

    @property
    def backlog(self) -> int:
        """ lines and bytes not answered yet: the server reads no more while it is high """
        return len(self.lines) * self.LINE_MAX + len(self.inbuf)

    @property
    def wants_input(self) -> bool:
        return not self.closed and not self.tls_wait and len(self.lines) < READ_AHEAD

    # ------------------------------------------------------------------ server side
    def start(self):
        self._send(self.session.greeting())

    def feed(self, data: bytes):
        if self.closed or not data:
            return
        if self.tls_wait:
            return                      # STLS: what came before the handshake is dropped (CVE-2011-0411 class)
        self.last = self._clock()
        sec = self.ctx.sec
        sec.count(self.ip, rx=len(data))
        if not sec.allowed_rx(self.ip):
            self._close('banned')
            return
        self.inbuf += bytes(data)
        if self._split():
            self._pump()

    def tick(self, now=None):
        if self.closed:
            return
        now = self._clock() if now is None else now
        if self.waiting is not None:
            return
        trans = self.session.state == self.PROTO.TRANSACTION
        idle = float(self.ctx.cfg.get('idle_trans' if trans else 'idle_auth', 600 if trans else 60))
        # L4b (KOORDINATION>BBS-136): the limits hold while waiting for the TLS handshake too; then the line is in
        # the middle of a handshake, so it is closed without the plain -ERR
        if now - self.last > idle:
            self._time_up('timeout')
            return
        if now - self.started > SESSION_MAX:
            self._time_up('timeout', self.E_TOO_LONG)
            return
        if self.session.state == self.PROTO.AUTHORIZATION and now - self.started > max(AUTH_MAX, idle):
            self._time_up('auth_deadline')
            return
        if self.tls_wait:
            if now - self.tls_since > TLS_WAIT_MAX:
                self._time_up('timeout')
            return
        if trans and now - self._checked >= RECHECK_EVERY:
            self._checked = now
            if not self.ctx.auth.still_allowed(self.session.call, self.session.fingerprint):
                self.revoke()

    def _time_up(self, reason: str, line: bytes = None):
        if not self.tls_wait:
            self._send(self.E_TIMEOUT if line is None else line)
        self._close(reason)

    def tls_ready(self):
        """ the handshake after STLS is done: AUTHORIZATION from the start (RFC 2595 4) """
        if self.closed:
            return
        self.tls_wait = False
        self.first = False              # check_data once per session, not again after STLS (6.2)
        self.inbuf, self.skipping = b'', False
        self.lines.clear()
        self.last = self._clock()
        self.session.tls_started()

    def connection_lost(self):
        self._close('closed')

    def revoke(self):
        """ 6.16: '-ERR [AUTH] access revoked', closed, no UPDATE """
        if self.closed:
            return
        self.lines.clear()
        self._cancel_wait()
        self._send(self.PROTO.E_REVOKED)
        self._close('revoked')

    def shutdown(self):
        """ server off / PoPT ends: '-ERR [SYS/TEMP] server shutting down', no UPDATE """
        if self.closed:
            return
        self.lines.clear()
        self._cancel_wait()
        self._send(self.PROTO.E_SHUTDOWN)
        self._close('shutdown')

    # ------------------------------------------------------------------ lines
    def _split(self) -> bool:
        """ inbuf -> lines; False if the connection was closed """
        while not self.closed:
            pos = self.inbuf.find(b'\n')
            if self.skipping:
                if pos < 0:
                    self.inbuf = b''
                    return True
                self.inbuf = self.inbuf[pos + 1:]
                self.skipping = False
                continue
            if pos < 0:
                if len(self.inbuf) >= self.LINE_MAX:
                    self.inbuf = b''
                    self.skipping = True
                    if not self._long_line():
                        return False
                return True
            raw, self.inbuf = self.inbuf[:pos + 1], self.inbuf[pos + 1:]
            if len(raw) > self.LINE_MAX:
                if not self._long_line():
                    return False
                continue
            self.long_lines = 0
            if self.first:
                self.first = False
                if not self.ctx.sec.check_first(self.ip, raw):
                    self._close('foreign')
                    return False
            line = raw[:-1]
            if line.endswith(b'\r'):
                line = line[:-1]
            self.lines.append(line)
        return False

    def _long_line(self) -> bool:
        self.long_lines += 1
        self.first = False
        if self.long_lines >= LONG_LINES_MAX:
            self._send(self.PROTO.E_LONG)
            self._close('long_lines')
            return False
        if self.waiting is None and not self.lines:
            self._send(self.session.long_line().data)
        else:
            self.lines.append(None)     # the answer in its place: PIPELINING keeps the order
        return True

    def _pump(self):
        """ answer the lines in order; stop while an answer waits for its delay """
        while self.lines and self.waiting is None and not self.closed and not self.tls_wait:
            line = self.lines.popleft()
            if line is None:
                self._send(self.session.long_line().data)
                continue
            reply = self.session.handle(line)
            self.last = self._clock()
            if reply.delay and self._call_later is not None:
                self.waiting = self._call_later(reply.delay, self._due, reply)
                return
            self._answer(reply)

    def _due(self, reply):
        self.waiting = None
        if self.closed:
            return
        self.last = self._clock()
        self._answer(reply)
        self._pump()

    def _answer(self, reply):
        if reply.starttls:
            self.lines.clear()
            self.inbuf, self.skipping = b'', False
            self.tls_wait = True
            self.tls_since = self._clock()
            self._send(reply.data)
            if not self.closed and self._start_tls_cb is not None:
                self._start_tls_cb()
            return
        self._send(reply.data)
        if reply.close:
            self._close('done')

    # ------------------------------------------------------------------ out
    def _send(self, data: bytes):
        if self.closed or not data:
            return
        sec = self.ctx.sec
        if not sec.allowed_tx(self.ip):
            self._close('banned')
            return
        try:
            self._send_cb(bytes(data))
        except Exception as ex:     # noqa: BLE001 - the connection is gone: ends only this session
            log_throttled(logger, logging.WARNING, ('pop3_send', type(ex).__name__),
                          f'{self.NAME}: send failed ({type(ex).__name__}), session closed')
            self._close('closed')
            return
        sec.count(self.ip, tx=len(data))

    def _cancel_wait(self):
        if self.waiting is not None:
            try:
                self.waiting.cancel()
            except Exception:     # noqa: BLE001 - a timer that is gone already
                pass
            self.waiting = None

    def _close(self, reason: str):
        if self.closed:
            return
        self.closed = True
        self.reason = reason
        self._cancel_wait()
        self.lines.clear()
        self.ctx.conns.discard(self)
        try:
            self.session.end(reason)
        except Exception as ex:     # noqa: BLE001 - the lock is freed in end() first
            log_throttled(logger, logging.ERROR, ('pop3_end', type(ex).__name__),
                          f'{self.NAME}: session end failed ({type(ex).__name__})')
        if self._close_cb is not None:
            self._close_cb()
