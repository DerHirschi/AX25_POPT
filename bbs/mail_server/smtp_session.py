"""
SMTP submission state machine without sockets (RFC 6409, RFC 5321 subset, RFC 3207 STARTTLS, RFC 4954 AUTH PLAIN /
LOGIN; doc/protokolle/bbs_smtp.md 2, 3, 6, 8). Tk-free. The byte side is smtp_conn.SmtpConn: it hands every line
WITH its line end (CRLF, or a bare LF), so DATA can tell CRLF.CRLF from a bare LF (SECURITY>BBS-65 SOLL 5).

    reply = session.handle(raw_line)        # bytes incl. the line end
    reply.data, reply.close, reply.delay, reply.starttls

States as POP3 for the connection (AUTHORIZATION before the login, TRANSACTION after it, CLOSED); inside them the
SMTP steps: greeted (EHLO/HELO), mail (MAIL FROM), rcpt (RCPT TO), data. Never a bounce (spec 1).
"""
import base64
import binascii
import logging
import time

from bbs.mail_server import mail_auth
from bbs.mail_server.mail_net import is_local, norm_ip
from bbs.mail_server.mail_submit import RawLimits, Refused, parse_message
from bbs.mail_server.mail_tls import tls_context
from bbs.mail_server.pop3_session import Reply
from cfg.log_helpers import log_throttled, mask_host, safe_text
from cfg.logger_config import logger

AUTHORIZATION, TRANSACTION, CLOSED = 'auth', 'trans', 'closed'
HOST = 'popt.invalid'
CMD_MAX = 512                   # bytes incl. CRLF (RFC 5321 4.5.3.1.4)
MAX_LOGIN_FAILS = 3
MAX_ERRORS = 5                  # syntax and sequence errors (5.5.x, 530): the session ends
AUTH_DELAY = 1.0
LOG_TEXT = 40
GARBAGE_KIND = 'decode_error'
NO_REPORT = ('shutdown', 'banned', 'revoked', 'foreign')

GREETING = f'220 {HOST} ESMTP PoPT ready\r\n'.encode('ascii')
E_SHUTDOWN = b'421 4.3.2 server shutting down\r\n'
E_REVOKED = b'421 4.7.0 access revoked\r\n'
E_LONG = b'500 5.5.6 line too long\r\n'
E_BUSY = b'421 4.3.2 too many connections\r\n'
E_TIMEOUT = b'421 4.4.2 timeout\r\n'
E_TEMP = '451 4.3.0 try again later'
E_LOGIN = '535 5.7.8 authentication failed'
E_AUTH_FIRST = '530 5.7.0 authentication required'
E_PLAIN = '538 5.7.11 encryption required for this login'
E_SEQ = '503 5.5.1 bad sequence of commands'
E_SYNTAX = '501 5.5.4 syntax error in parameters'
E_UNKNOWN = '502 5.5.1 command not implemented'


def _line(text: str) -> bytes:
    return text.encode('ascii', 'replace') + b'\r\n'


def _reply(data, close=False, delay=0.0, starttls=False) -> Reply:
    return Reply(data if isinstance(data, bytes) else _line(data), close, delay, starttls)


def _b64(text: str):
    """ base64 text -> bytes, None if it is no valid base64 """
    try:
        return base64.b64decode(text.strip().encode('ascii'), validate=True)
    except (binascii.Error, UnicodeEncodeError, ValueError):
        return None


class SmtpContext:
    """ what the sessions of one server share: the security binding, the login check, the acceptance
    (mail_submit.Submitter), the config (read live), the TLS context and the running connections (revocation) """

    def __init__(self, sec, auth, submitter, cfg: dict, clock=time.time):
        self.sec = sec                          # mail_security.MailSecurity('smtp')
        self.auth = auth                        # mail_auth.MailAuth
        self.submitter = submitter              # mail_submit.Submitter
        self.cfg = cfg
        self.clock = clock
        self.ssl, self.tls_reason = tls_context(str(cfg.get('tls_cert', '') or ''), str(cfg.get('tls_key', '') or ''))
        self.conns = set()

    @property
    def tls_ready(self) -> bool:
        return self.ssl is not None

    def revoke(self, call: str) -> int:
        call = mail_auth.base_call(call)
        hit = [c for c in list(self.conns) if call and c.session.call == call]
        for conn in hit:
            conn.revoke()
        return len(hit)


class SmtpSession:
    def __init__(self, ctx: SmtpContext, ip: str):
        self.ctx = ctx
        self.ip = str(ip)
        self.state = AUTHORIZATION
        self.tls_active = False
        self.greeted = False
        self.login_fails = 0
        self.errors = 0
        self.logged_in = False
        self.auth_seen = False
        self.reported = False
        self.call = ''
        self.fingerprint = ''
        self.auth_step = None           # AUTH LOGIN / PLAIN without initial answer: ('login_user'|'login_pw'|'plain')
        self.auth_user = ''
        self._reset_mail()

    def _reset_mail(self):
        self.mail_from = None
        self.rcpts = []
        self.pending = {}
        self.data = None                # RawLimits while DATA is read
        self.prev_crlf = True

    # ------------------------------------------------------------------ rules
    @property
    def plain_ok(self) -> bool:
        return self.tls_active or is_local(self.ip) or bool(self.ctx.cfg.get('allow_plain'))

    @property
    def in_data(self) -> bool:
        return self.data is not None

    def greeting(self) -> bytes:
        return GREETING

    def ehlo_lines(self) -> bytes:
        lines = [HOST, f"SIZE {int(self.ctx.cfg.get('max_size', 2 * 1024 * 1024))}", '8BITMIME',
                 'ENHANCEDSTATUSCODES']
        if self.ctx.tls_ready and not self.tls_active:
            lines.append('STARTTLS')
        if self.state == AUTHORIZATION and self.plain_ok:
            lines.append('AUTH PLAIN LOGIN')
        lines.append('HELP')
        out = [f'250-{x}' for x in lines[:-1]] + [f'250 {lines[-1]}']
        return ('\r\n'.join(out) + '\r\n').encode('ascii')

    # ------------------------------------------------------------------ entry
    def handle(self, raw: bytes) -> Reply:
        try:
            reply = self._handle(bytes(raw))
        except Exception as ex:     # noqa: BLE001 - ends only this session
            log_throttled(logger, logging.ERROR, ('smtp_session', type(ex).__name__),
                          f'SMTP: session error ({type(ex).__name__}), session closed')
            self.end()
            return _reply(E_TEMP, close=True)
        if reply.data[:3] in (b'500', b'501', b'502', b'503', b'530', b'555'):
            self.errors += 1
            if self.errors >= MAX_ERRORS and not reply.close:
                self.end()
                return _reply(reply.data + b'421 4.7.0 too many errors\r\n', close=True)
        return reply

    def long_line(self) -> Reply:
        """ the connection dropped a line over its limit: in DATA the mail is refused at its end """
        if self.in_data:
            self.data.bad('long_line')
            self.prev_crlf = True
            return _reply(b'')
        return _reply(E_LONG)

    def _handle(self, raw: bytes) -> Reply:
        if self.in_data:
            return self._data_line(raw)
        if len(raw) > CMD_MAX:
            return _reply(E_LONG)
        line = raw[:-1] if raw.endswith(b'\n') else raw
        line = line[:-1] if line.endswith(b'\r') else line
        if self.auth_step is not None:
            return self._auth_answer(line)
        try:
            text = line.decode('ascii')
        except UnicodeDecodeError:
            return _reply('500 5.5.2 8 bit characters in a command')
        word, _sep, arg = text.partition(' ')
        cmd = word.upper()
        if cmd in ('EHLO', 'HELO'):
            return self._ehlo(cmd, arg)
        if cmd == 'QUIT':
            self.end()
            return _reply('221 2.0.0 bye', close=True)
        if cmd == 'NOOP':
            return _reply('250 2.0.0 ok')
        if cmd == 'RSET':
            self._reset_mail()
            return _reply('250 2.0.0 ok')
        if cmd == 'VRFY':
            return _reply('252 2.1.5 cannot verify, send and see')
        if cmd == 'STARTTLS':
            return self._starttls(arg)
        if cmd == 'AUTH':
            return self._auth(arg)
        if cmd in ('MAIL', 'RCPT', 'DATA'):
            if self.state != TRANSACTION:
                return _reply(E_AUTH_FIRST)
            return getattr(self, '_' + cmd.lower())(arg)
        if self.state != TRANSACTION:
            return _reply(E_AUTH_FIRST if cmd.isalpha() and cmd in ('EXPN', 'HELP', 'BDAT') else E_UNKNOWN)
        return _reply(E_UNKNOWN)

    # ------------------------------------------------------------------ greeting, TLS
    def _ehlo(self, cmd: str, arg: str) -> Reply:
        if not arg.strip():
            return _reply('501 5.5.4 EHLO needs a host')
        self.greeted = True
        self._reset_mail()
        if cmd == 'HELO':
            return _reply(f'250 {HOST}')
        return _reply(self.ehlo_lines())

    def _starttls(self, arg: str) -> Reply:
        if arg.strip():
            return _reply(E_SYNTAX)
        if not self.ctx.tls_ready or self.tls_active:
            return _reply('454 4.7.0 TLS not available')
        if self.state != AUTHORIZATION:
            return _reply(E_SEQ)
        return _reply('220 2.0.0 ready to start TLS', starttls=True)

    def tls_started(self):
        """ after the handshake: from the start (RFC 3207 4.2), EHLO again; the connection dropped the old input """
        self.tls_active = True
        self.greeted = False
        self.auth_step = None
        self._reset_mail()

    # ------------------------------------------------------------------ AUTH (spec 2.2, SOLL 4)
    def _auth(self, arg: str) -> Reply:
        if self.state != AUTHORIZATION:
            return _reply(E_SEQ)
        if not self.greeted:
            return _reply(E_SEQ)
        if not self.plain_ok:
            return _reply(E_PLAIN)
        mech, _sep, initial = arg.strip().partition(' ')
        mech = mech.upper()
        self.auth_seen = True
        if mech == 'PLAIN':
            if initial:
                return self._plain(initial)
            self.auth_step = 'plain'
            return _reply('334 ')
        if mech == 'LOGIN':
            if initial:
                user = _b64(initial)
                if user is None:
                    return _reply(E_SYNTAX)
                self.auth_user = user.decode('utf-8', 'replace')
                self.auth_step = 'login_pw'
                return _reply('334 UGFzc3dvcmQ6')
            self.auth_step = 'login_user'
            return _reply('334 VXNlcm5hbWU6')
        return _reply('504 5.5.4 unknown authentication mechanism')

    def _auth_answer(self, line: bytes) -> Reply:
        step, self.auth_step = self.auth_step, None
        text = line.decode('ascii', 'replace').strip()
        if text == '*':
            return _reply('501 5.7.0 authentication cancelled')
        if step == 'plain':
            return self._plain(text)
        data = _b64(text)
        if data is None:
            return _reply(E_SYNTAX)
        if step == 'login_user':
            self.auth_user = data.decode('utf-8', 'replace')
            self.auth_step = 'login_pw'
            return _reply('334 UGFzc3dvcmQ6')
        user, self.auth_user = self.auth_user, ''
        return self._login(user, data, '')

    def _plain(self, text: str) -> Reply:
        data = _b64(text)
        if data is None or data.count(b'\0') != 2:
            return _reply(E_SYNTAX)
        authzid, authcid, password = data.split(b'\0')
        return self._login(authcid.decode('utf-8', 'replace'), password, authzid.decode('utf-8', 'replace'))

    def _fail(self, call: str, reason: str, count=True) -> Reply:
        self.login_fails += 1
        logger.info(f"SMTP: login {call or '-'} from {mask_host(norm_ip(self.ip))} refused")
        if count:
            self.ctx.sec.login_fail(self.ip, call, reason, attempt=self.login_fails)
        if self.login_fails >= MAX_LOGIN_FAILS:
            self.end()
            return _reply(E_LOGIN, close=True, delay=AUTH_DELAY)
        return _reply(E_LOGIN, delay=AUTH_DELAY)

    def _login(self, user: str, password: bytes, authzid: str) -> Reply:
        raw_user = str(user or '').strip()
        call = mail_auth.base_call(raw_user) if mail_auth.valid_call(raw_user) else ''
        if call and not _ax25_ok(call):
            call = ''
        sec = self.ctx.sec
        wait = sec.login_wait(self.ip, call)
        if not isinstance(wait, float) or wait > 0:
            return self._fail(call, 'wait', count=False)
        try:
            pw = password.decode('utf-8')
        except UnicodeDecodeError:
            pw = None
        zid = str(authzid or '').strip()
        if not call or pw is None or (zid and mail_auth.base_call(zid) != call):
            # SOLL 4: an authzid other than the login call is refused like a wrong password (one text, one time)
            mail_auth.dummy_verify(pw or '')
            return self._fail(call, mail_auth.R_UNKNOWN if not call else mail_auth.R_PASSWORD)
        ok, reason = self.ctx.auth.check(call, pw)
        if not ok:
            return self._fail(call, reason)
        sec.login_ok(self.ip, call)
        logger.info(f'SMTP: login {call} from {mask_host(norm_ip(self.ip))} ok')
        self.call, self.state, self.logged_in = call, TRANSACTION, True
        self.fingerprint = self.ctx.auth.fingerprint(call)
        return _reply('235 2.7.0 authentication successful', delay=AUTH_DELAY)

    # ------------------------------------------------------------------ mail (spec 2.2, 3)
    def _mail(self, arg: str) -> Reply:
        if self.mail_from is not None:
            return _reply(E_SEQ)
        head, sep, rest = arg.partition(':')
        if head.strip().upper() != 'FROM' or not sep:
            return _reply(E_SYNTAX)
        path, _sp, params = rest.strip().partition(' ')
        if not (path.startswith('<') and path.endswith('>')) or len(path) > 258 or not path.isprintable():
            return _reply(E_SYNTAX)
        for param in params.split():
            key, _eq, value = param.partition('=')
            key = key.upper()
            if key == 'SIZE':
                if not value.isdigit() or len(value) > 12:
                    return _reply(E_SYNTAX)
                if int(value) > int(self.ctx.cfg.get('max_size', 0)):
                    return _reply('552 5.3.4 message too big')
            elif key == 'BODY' and value.upper() in ('7BIT', '8BITMIME'):
                continue
            else:
                return _reply('555 5.5.4 unknown MAIL parameter')
        local = path[1:-1].partition('@')[0].upper()
        if mail_auth.base_call(local) != self.call:
            # decided 4: taken, the sender of the BBS mail is the login call anyway
            logger.info(f'SMTP: MAIL FROM {safe_text(path, LOG_TEXT)} differs, the sender is {self.call}')
        self.mail_from = path
        return _reply('250 2.1.0 ok')

    def _rcpt(self, arg: str) -> Reply:
        if self.mail_from is None:
            return _reply(E_SEQ)
        head, sep, rest = arg.partition(':')
        if head.strip().upper() != 'TO' or not sep:
            return _reply(E_SYNTAX)
        rest = rest.strip()
        if ' ' in rest:
            return _reply('555 5.5.4 unknown RCPT parameter')
        if len(self.rcpts) >= int(self.ctx.cfg.get('max_rcpt', 5)):
            return _reply('452 4.5.3 too many recipients')
        try:
            entry = self.ctx.submitter.rcpt(self.call, rest, self.pending)
        except Refused as ref:
            logger.info(f'SMTP: RCPT {safe_text(rest, LOG_TEXT)} of {self.call} refused ({ref.status})')
            if ref.event:
                # cmd_denied counts (rule cmd_probe), it does not ban at once: an Internet address from the
                # address book is a slip, not an attack (SECURITY>BBS-66 SOLL 1)
                self.ctx.sec.report(self.ip, 'cmd_denied', reason=ref.event, call=self.call)
            return _reply(ref.line)
        self.rcpts.append(entry)
        self.pending[entry.typ] = self.pending.get(entry.typ, 0) + 1
        return _reply('250 2.1.5 ok')

    def _data(self, arg: str) -> Reply:
        if arg.strip():
            return _reply(E_SYNTAX)
        if not self.rcpts:
            return _reply('554 5.5.1 no valid recipients' if self.mail_from is not None else E_SEQ)
        self.data = RawLimits(int(self.ctx.cfg.get('max_size', 2 * 1024 * 1024)))
        self.prev_crlf = True
        return _reply('354 end data with <CR><LF>.<CR><LF>')

    def _data_line(self, raw: bytes) -> Reply:
        """ one line of DATA with its end; only CRLF.CRLF after a CRLF ends it (SOLL 5) """
        if raw == b'.\r\n' and self.prev_crlf:
            return self._data_end()
        if raw.endswith(b'\r\n'):
            body, self.prev_crlf = raw[:-2], True
        else:
            body, self.prev_crlf = (raw[:-1] if raw.endswith(b'\n') else raw), False
            self.data.bad('bare_lf')
        if b'\r' in body:
            self.data.bad('bare_cr')
        if body.startswith(b'.'):
            body = body[1:]
        self.data.add(body)
        return _reply(b'')

    def _data_end(self) -> Reply:
        data, rcpts = self.data, list(self.rcpts)
        self._reset_mail()
        if data.problem == 'size':
            return _reply('552 5.3.4 message too big')
        if data.problem:
            log_throttled(logger, logging.INFO, ('smtp_raw', data.problem),
                          f'SMTP: mail of {self.call} refused ({data.problem})')
            return _reply('554 5.6.0 message refused (format)')
        try:
            subject, text, files = parse_message(data.data(), files=True)
            # spec 5: the files are checked for every recipient before anything is stored (whole mail refused)
            att = self.ctx.submitter.attach_plan(self.call, rcpts, files)
            stored, failed = self.ctx.submitter.store(self.call, rcpts, subject, text, att)
        except Refused as ref:
            if ref.event:
                self.ctx.sec.report(self.ip, 'cmd_denied', reason=ref.event, call=self.call)
            return _reply(ref.line)
        extra = {} if att is None else dict(files=len(files), parts=len(att.parts), air_min=att.minutes)
        self.ctx.sec.audit('smtp_submit', call=self.call, ip=self.ip, stored=stored, failed=failed,
                           size=data.size, types=''.join(sorted({e.typ for e in rcpts})),
                           to=','.join(e.to for e in rcpts[:5]), **extra)  # calls / rubrics only (BBS-66 KANN 3)
        if not stored:
            return _reply('554 5.0.0 refused by the box')
        if failed:
            return _reply(f'250 2.0.0 {stored} of {stored + failed} mails stored')
        return _reply(f"250 2.0.0 {stored} mail{'' if stored == 1 else 's'} stored")

    # ------------------------------------------------------------------ end
    def end(self, reason: str = ''):
        if self.state == CLOSED:
            return
        if not self.logged_in and not self.reported and reason not in NO_REPORT:
            self.reported = True
            if self.auth_seen:
                self.ctx.sec.report(self.ip, GARBAGE_KIND, reason='no_pass')
            else:
                self.ctx.sec.report(self.ip, 'tcp_connect', reason='no_login')
        self.state = CLOSED


def _ax25_ok(call: str) -> bool:
    try:
        from fnc.ax25_fnc import validate_ax25Call
        return bool(validate_ax25Call(call))
    except Exception:     # noqa: BLE001 - not checkable: refused (fail closed)
        return False


Session = SmtpSession
