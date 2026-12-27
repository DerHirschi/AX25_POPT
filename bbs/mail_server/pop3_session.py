"""
POP3 state machine without sockets (RFC 1939, RFC 2449 CAPA, RFC 2595 STLS; doc/protokolle/bbs_pop3.md 3, 4).
Tk-free. The byte side (lines, limits, timers) is pop3_conn.Pop3Conn; handle() runs in its thread (the worker
of the server: a hash and the DB may take time), one command of a session at a time, in order.

    reply = session.handle(line)        # line: bytes without CRLF
    reply.data, reply.close, reply.delay, reply.starttls

delay: seconds after the receipt of the line before the answer may go (PASS: 1 s, a timer of the server loop).
"""
import logging
import re
import threading
import time
from collections import namedtuple

from bbs.mail_server import mail_auth
from bbs.mail_server.maildrop import MaildropOff, dot_stuff, top_lines
from bbs.mail_server.mail_net import is_local, norm_ip
from bbs.mail_server.mail_tls import tls_context
from cfg.log_helpers import log_throttled, mask_host
from cfg.logger_config import logger

Reply = namedtuple('Reply', 'data close delay starttls')

AUTHORIZATION, TRANSACTION, CLOSED = 'auth', 'trans', 'closed'
MAX_LOGIN_FAILS = 3
MAX_ERRORS = 5
TOP_MAX = 10000
PASS_DELAY = 1.0
USER_RE = re.compile(r'^[A-Za-z0-9-]{1,12}\Z')
# scanner patterns of 3.2.6 (USER no call, end before PASS): the event of the security system for undecodable
# input (SECURITY>BBS-56: there is no event 'protocol_garbage')
GARBAGE_KIND = 'decode_error'

GREETING = b'+OK PoPT POP3 ready\r\n'
E_LOGIN = '-ERR [AUTH] login failed'
E_STLS_FIRST = '-ERR [AUTH] use STLS first'
E_IN_USE = '-ERR [IN-USE] mailbox in use'
E_NO_DROP = '-ERR [SYS/TEMP] mailbox not available'
E_TEMP = '-ERR [SYS/TEMP] try again later'
E_GONE = '-ERR [SYS/TEMP] message no longer available'
E_UPDATE = '-ERR [SYS/TEMP] not all mails could be removed'
E_SHUTDOWN = b'-ERR [SYS/TEMP] server shutting down\r\n'
E_REVOKED = b'-ERR [AUTH] access revoked\r\n'
E_LONG = b'-ERR [SYS/PERM] line too long\r\n'
E_BUSY = b'-ERR [SYS/TEMP] too many connections\r\n'
E_NO_MSG = '-ERR no such message'


def _ok(text: str = '') -> bytes:
    return (f'+OK {text}' if text else '+OK').encode('ascii') + b'\r\n'


def _err(text: str) -> bytes:
    return text.encode('ascii') + b'\r\n'


def _reply(data, close=False, delay=0.0, starttls=False) -> Reply:
    return Reply(data if isinstance(data, bytes) else _err(data), close, delay, starttls)


class MaildropLocks:
    """ one TRANSACTION session per call (RFC 1939 8); in memory, ends with the session """

    def __init__(self):
        self._lock = threading.Lock()
        self._owners = {}

    def take(self, call: str, owner) -> bool:
        with self._lock:
            if self._owners.get(call, owner) is not owner:
                return False
            self._owners[call] = owner
            return True

    def give(self, call: str, owner):
        with self._lock:
            if self._owners.get(call) is owner:
                del self._owners[call]

    def calls(self) -> list:
        with self._lock:
            return sorted(self._owners)


class Pop3Context:
    """ what the sessions of one server share: the security binding, the login check, the maildrop, the config
    (read live), the maildrop locks (shared with a drained server), the TLS context and the running connections
    (revocation 6.16). revoke() and the connections run in one thread (the worker of the server). """

    def __init__(self, sec, auth, open_maildrop, cfg: dict, locks=None, clock=time.time):
        self.sec = sec                          # mail_security.MailSecurity('pop3')
        self.auth = auth                        # mail_auth.MailAuth
        self.open_maildrop = open_maildrop      # (call) -> maildrop.Maildrop, raises MaildropOff
        self.cfg = cfg
        self.clock = clock
        self.locks = locks if locks is not None else MaildropLocks()
        self.ssl, self.tls_reason = tls_context(str(cfg.get('tls_cert', '') or ''), str(cfg.get('tls_key', '') or ''))
        self.conns = set()                      # pop3_conn.Pop3Conn objects still open

    @property
    def tls_ready(self) -> bool:
        return self.ssl is not None

    def tls_usable(self) -> bool:
        return self.ssl is not None

    def revoke(self, call: str) -> int:
        """ access off / password changed (6.16): the sessions of this base call end at once, without UPDATE """
        call = mail_auth.base_call(call)
        hit = [c for c in list(self.conns) if call and c.session.call == call]
        for conn in hit:
            conn.revoke()
        return len(hit)


NO_REPORT = ('shutdown', 'banned', 'revoked', 'foreign')     # ends that say nothing about the client (BBS-138)

class Pop3Session:
    def __init__(self, ctx: Pop3Context, ip: str):
        self.ctx = ctx
        self.ip = str(ip)
        self.state = AUTHORIZATION
        self.tls_active = False
        self.user = ''                  # base call of USER
        self.user_garbage = False
        self.pass_seen = False
        self.user_seen = False          # a valid USER came (BBS-138: then every end without login is no_pass)
        self.login_fails = 0
        self.errors = 0
        self.logged_in = False
        self.call = ''                  # after login
        self.fingerprint = ''           # mail_pw hash at login (revocation, 6.16)
        self.drop = None
        self.deleted = set()
        self.reported = False

    # ------------------------------------------------------------------ rules
    @property
    def plain_ok(self) -> bool:
        """ USER/PASS allowed on this connection (6.11) """
        return self.tls_active or is_local(self.ip) or bool(self.ctx.cfg.get('allow_plain'))

    def greeting(self) -> bytes:
        return GREETING

    def capa(self) -> bytes:
        lines = ['+OK']
        if self.state == TRANSACTION or self.plain_ok:
            lines.append('USER')
        lines += ['UIDL', 'TOP', 'RESP-CODES', 'AUTH-RESP-CODE', 'PIPELINING']
        if self.state == AUTHORIZATION and self.ctx.tls_ready and not self.tls_active:
            lines.append('STLS')
        lines += ['IMPLEMENTATION PoPT', 'EXPIRE NEVER', 'LOGIN-DELAY 0', '.']
        return ('\r\n'.join(lines) + '\r\n').encode('ascii')

    # ------------------------------------------------------------------ entry
    def handle(self, line: bytes) -> Reply:
        try:
            reply = self._handle(bytes(line))
        except Exception as ex:     # noqa: BLE001 - ends only this session (spec 5)
            log_throttled(logger, logging.ERROR, ('pop3_session', type(ex).__name__),
                          f'POP3: session error ({type(ex).__name__}), session closed')
            self.end()
            return _reply(E_TEMP, close=True)
        if reply.data.startswith(b'-ERR'):
            self.errors += 1
            if self.errors >= MAX_ERRORS and not reply.close:
                self.end()
                return reply._replace(close=True)
        elif self.state == TRANSACTION:
            self.errors = 0                 # before the login nothing resets it: CAPA/NOOP in between (L3)
        return reply

    def long_line(self) -> Reply:
        """ the server dropped a line over 255 bytes """
        return _reply(E_LONG)

    def _handle(self, line: bytes) -> Reply:
        word, _sep, rest = line.partition(b' ')
        try:
            cmd = word.decode('ascii').upper()
        except UnicodeDecodeError:
            return _reply('-ERR unknown command')
        if cmd == 'PASS':
            return self._pass(rest)
        try:
            arg = rest.decode('ascii')
        except UnicodeDecodeError:
            return _reply('-ERR 8 bit characters only in PASS')
        if cmd == 'CAPA':
            return _reply(self.capa())
        if cmd == 'NOOP' and self.state == TRANSACTION:
            return _reply(_ok())
        if cmd == 'QUIT':
            return self._quit()
        if self.state == AUTHORIZATION:
            if cmd == 'STLS':
                return self._stls()
            if cmd == 'USER':
                return self._user(arg)
            if cmd in ('APOP', 'AUTH'):
                return _reply('-ERR not supported')
        elif self.state == TRANSACTION:
            handler = getattr(self, '_t_' + cmd.lower(), None) if cmd.isalpha() else None
            if handler is not None:
                return handler(arg.split())
        if cmd in ('STAT', 'LIST', 'UIDL', 'RETR', 'TOP', 'DELE', 'RSET', 'NOOP', 'USER', 'PASS', 'STLS'):
            return _reply('-ERR not in this state')
        return _reply('-ERR unknown command')

    # ------------------------------------------------------------------ AUTHORIZATION
    def _stls(self) -> Reply:
        if not self.ctx.tls_ready or self.tls_active:
            return _reply('-ERR STLS not available')
        if self.user:
            return _reply('-ERR STLS only before USER')
        return _reply(_ok('Begin TLS negotiation'), starttls=True)

    def tls_started(self):
        """ after the handshake: AUTHORIZATION again from the start (RFC 2595) """
        self.tls_active = True
        self.user = ''
        self.user_garbage = False

    def _user(self, arg: str) -> Reply:
        if not self.plain_ok:
            return _reply(E_STLS_FIRST)
        text = arg.strip()
        if USER_RE.match(text):
            self.user = mail_auth.base_call(text)
            self.user_garbage = False
            self.user_seen = True
        else:
            self.user = '?'
            self.user_garbage = True
            if not self.reported:           # one report per connection, also when USER lines alternate
                self.reported = True
                self.ctx.sec.report(self.ip, GARBAGE_KIND, reason='bad_user')
        return _reply(_ok())                # always +OK: no user enumeration

    def _pass(self, rest: bytes) -> Reply:
        if self.state != AUTHORIZATION:
            return _reply('-ERR not in this state')
        if not self.plain_ok:
            return _reply(E_STLS_FIRST)
        if not self.user:
            return _reply('-ERR USER first')
        self.pass_seen = True
        call, self.user = self.user, ''
        try:
            password = rest.decode('utf-8')
        except UnicodeDecodeError:
            password = None
        reply = self._login(call, password)
        return reply._replace(delay=PASS_DELAY)

    def _fail(self, call: str, reason: str, count=True) -> Reply:
        self.login_fails += 1
        logger.info(f"POP3: login {call if call != '?' else '-'} from {mask_host(norm_ip(self.ip))} refused")
        if count:
            self.ctx.sec.login_fail(self.ip, call if call != '?' else '', reason, attempt=self.login_fails)
        if self.login_fails >= MAX_LOGIN_FAILS:
            self.end()
            return _reply(E_LOGIN, close=True)
        return _reply(E_LOGIN)

    def _login(self, call: str, password) -> Reply:
        sec = self.ctx.sec
        wait = sec.login_wait(self.ip, '' if call == '?' else call)
        if not isinstance(wait, float) or wait > 0:
            # a wait (or a failing check): the password is not checked, nothing more is counted
            return self._fail(call, 'wait', count=False)
        if call == '?' or password is None:
            mail_auth.dummy_verify(password or '')
            return self._fail(call, mail_auth.R_UNKNOWN if call == '?' else mail_auth.R_PASSWORD)
        ok, reason = self.ctx.auth.check(call, password)
        if not ok:
            return self._fail(call, reason)
        if not self.ctx.locks.take(call, self):
            sec.login_ok(self.ip, call)
            self.end()
            return _reply(E_IN_USE, close=True)
        try:
            drop = self.ctx.open_maildrop(call)
        except MaildropOff:
            self.ctx.locks.give(call, self)
            return _reply(E_NO_DROP)         # not counted as a failed login (spec 5)
        except Exception as ex:     # noqa: BLE001 - fail closed
            self.ctx.locks.give(call, self)
            log_throttled(logger, logging.ERROR, ('pop3_drop', type(ex).__name__),
                          f'POP3: maildrop not readable ({type(ex).__name__})')
            return _reply(E_NO_DROP)
        sec.login_ok(self.ip, call)
        logger.info(f'POP3: login {call} from {mask_host(norm_ip(self.ip))} ok')
        self.call, self.drop, self.state, self.logged_in = call, drop, TRANSACTION, True
        self.fingerprint = self.ctx.auth.fingerprint(call)
        count = len(drop)
        if drop.total > count:
            return _reply(_ok(f'{count} messages ({drop.total} in the mailbox, the rest later)'))
        return _reply(_ok(f"{count} message{'' if count == 1 else 's'}"))

    # ------------------------------------------------------------------ TRANSACTION
    def _number(self, args, index=0):
        """ -> message number of args[index] or None (missing, not a number, out of range, deleted) """
        if len(args) <= index or not args[index].isdigit() or len(args[index]) > 6:
            return None
        n = int(args[index])
        if not 1 <= n <= len(self.drop) or n in self.deleted:
            return None
        return n

    def _live(self):
        return [n for n in range(1, len(self.drop) + 1) if n not in self.deleted]

    def _t_stat(self, args) -> Reply:
        try:
            live = self._live()
            return _reply(_ok(f'{len(live)} {sum(self.drop.size(n) for n in live)}'))
        except MaildropOff:
            return _reply(E_TEMP)

    def _t_list(self, args) -> Reply:
        return self._listing(args, lambda n: str(self.drop.size(n)))

    def _t_uidl(self, args) -> Reply:
        return self._listing(args, self.drop.uidl)

    def _listing(self, args, value) -> Reply:
        try:
            if args:
                n = self._number(args)
                if n is None:
                    return _reply(E_NO_MSG)
                return _reply(_ok(f'{n} {value(n)}'))
            lines = ['+OK'] + [f'{n} {value(n)}' for n in self._live()] + ['.']
            return _reply(('\r\n'.join(lines) + '\r\n').encode('ascii'))
        except MaildropOff:
            return _reply(E_TEMP)

    def _t_retr(self, args) -> Reply:
        n = self._number(args)
        if n is None or len(args) != 1:
            return _reply(E_NO_MSG)
        try:
            data = self.drop.message(n)
            if data is None:
                return _reply(E_GONE)
            self.drop.set_read(n)
        except MaildropOff:
            return _reply(E_TEMP)
        return _reply(_ok(f'{len(data)} octets') + dot_stuff(data))

    def _t_top(self, args) -> Reply:
        n = self._number(args)
        if n is None or len(args) != 2 or not args[1].isdigit() or int(args[1]) > TOP_MAX:
            return _reply(E_NO_MSG if n is None else '-ERR bad line count')
        try:
            data = self.drop.message(n)
        except MaildropOff:
            return _reply(E_TEMP)
        if data is None:
            return _reply(E_GONE)
        return _reply(_ok() + dot_stuff(top_lines(data, int(args[1]))))

    def _t_dele(self, args) -> Reply:
        n = self._number(args)
        if n is None or len(args) != 1:
            return _reply(E_NO_MSG)
        self.deleted.add(n)
        return _reply(_ok(f'message {n} deleted'))

    def _t_rset(self, args) -> Reply:
        self.deleted.clear()
        return _reply(_ok(f'{len(self.drop)} messages'))

    def _t_noop(self, args) -> Reply:
        return _reply(_ok())

    def _quit(self) -> Reply:
        if self.state != TRANSACTION:
            self.end()
            return _reply(_ok('bye'), close=True)
        try:
            changed = self.drop.update(self.deleted) if self.deleted else []
        except Exception as ex:     # noqa: BLE001 - one transaction: nothing changed
            if not isinstance(ex, MaildropOff):
                log_throttled(logger, logging.ERROR, ('pop3_update', type(ex).__name__),
                              f'POP3: UPDATE failed ({type(ex).__name__}), nothing changed')
            self.end()
            return _reply(E_UPDATE, close=True)
        if changed:
            self.ctx.sec.audit('dele', call=self.call, ip=self.ip, count=len(changed),
                               mode=self.drop.dele_mode)
        self.end()
        return _reply(_ok(f'{len(changed)} deleted'), close=True)

    # ------------------------------------------------------------------ end
    def end(self, reason: str = ''):
        """ the session is over (any way): maildrop lock free; a scanner pattern reported at most once per
        connection (bad_user in _user counts). BBS-138, the same for every end (deadline, idle timeout, the client
        leaves): a USER came but no login (with or without PASS) -> decode_error no_pass; no USER -> tcp_connect
        no_login. Ends by the server itself (NO_REPORT) and a foreign first line (check_first reports it) do not """
        if self.state == CLOSED:
            return
        if self.call:
            self.ctx.locks.give(self.call, self)
        if not self.logged_in and not self.reported and reason not in NO_REPORT:
            self.reported = True
            if self.user_seen:
                self.ctx.sec.report(self.ip, GARBAGE_KIND, reason='no_pass')
            else:
                self.ctx.sec.report(self.ip, 'tcp_connect', reason='no_login')
        self.state = CLOSED


Session = Pop3Session      # the session class of this protocol (pop3_conn.Pop3Conn.PROTO)
