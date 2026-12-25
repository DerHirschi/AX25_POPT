"""
A mail server (pop3; later nntp, smtp) <-> the PoPT security system (spec doc/protokolle/bbs_pop3.md chapter 6,
Security API 1 in doc/specs/security_api.txt; reviews SECURITY>KOORDINATION-273, SECURITY>BBS-54/-55).
Tk-free; called from the server thread (checks) and the worker thread (login, audit); never raises.

- One service key per server for lines, events, rules and bans; the login brake per call is asked under the
  group key 'mail' (login_wait('mail', call)) - failures are reported once, under the server's own key; the
  login guard maps pop3/nntp/smtp to the group itself (BBS-55).
- Fail closed on every path (B-0318): a raising call means 'refuse' (close the connection, refuse the login),
  never 'go on'.
- The own FailLock always counts; it locks only without an active security system (no double bans): 5 failed
  logins of one address or of one call in 10 min lock for 10 min (275 S3).
- The audit is written also when the security system is switched off.
"""
import logging
import time

from ax25.ax25_ports.telnet.security_hook import FailLock
from bbs.mail_server.mail_net import norm_ip
from cfg.log_helpers import log_throttled
from cfg.logger_config import logger

GROUP = 'mail'
FAIL_COUNT, FAIL_WINDOW, FAIL_LOCK = 5, 600.0, 600.0
CALL_MAX = 12
REFUSE = object()           # a check raised: refuse (B-0318)


# commands whose argument is a password (POP3 PASS, NNTP AUTHINFO PASS; later SMTP AUTH): keyword words only
_PASS_KEYS = ((b'PASS',), (b'AUTHINFO', b'PASS'), (b'AUTH',))


def first_sample(line) -> bytes:
    """ what of the first line may go to check_data (it may store samples in an event): the line up to 256
        bytes, but for a password command only its keyword(s) - never the password, not even a part of it """
    raw = bytes(line or b'')[:256]
    words = raw.split()
    upper = [w.upper() for w in words]
    for keys in _PASS_KEYS:
        if tuple(upper[:len(keys)]) == keys:
            return b' '.join(keys)
    return raw


def _load_security():
    try:
        from core.security import get_security
        return get_security
    except ImportError:
        return None


class MailSecurity:
    def __init__(self, service: str, clock=time.time, get_security=None):
        self.service = str(service)
        self._get_security = get_security if get_security is not None else _load_security()
        self._clock = clock
        self.ip_lock = FailLock(FAIL_COUNT, FAIL_WINDOW, FAIL_LOCK, clock)
        self.call_lock = FailLock(FAIL_COUNT, FAIL_WINDOW, FAIL_LOCK, clock)

    # ------------------------------------------------------------------ system
    def _system(self):
        """ the security object or None (not there); REFUSE if asking for it raised """
        if self._get_security is None:
            return None
        try:
            return self._get_security()
        except Exception as ex:     # noqa: BLE001 - fail closed (B-0318)
            log_throttled(logger, logging.ERROR, ('mail_sec_get', self.service, type(ex).__name__),
                          f'Mail server {self.service}: security system failed, refusing: {ex!r}')
            return REFUSE

    def _active(self):
        """ the security object when it brakes (master switch on), None when not, REFUSE if unreadable """
        sec = self._system()
        if sec is None or sec is REFUSE:
            return sec
        if not getattr(sec, 'active', True):
            return None
        is_active = getattr(sec, 'is_active', None)
        if callable(is_active):
            try:
                if is_active() is not True:
                    return None
            except Exception as ex:     # noqa: BLE001 - fail closed
                log_throttled(logger, logging.ERROR, ('mail_sec_active', self.service, type(ex).__name__),
                              f'Mail server {self.service}: security state not readable, refusing: {ex!r}')
                return REFUSE
        return sec

    def engine(self):
        """ the security object for reading its config (setup check), None if there is none """
        sec = self._system()
        if sec is None or sec is REFUSE:
            return None
        return getattr(sec, 'engine', None)

    @property
    def external(self) -> bool:
        sec = self._active()
        return sec is not None and sec is not REFUSE

    def _call(self, name: str, *args, sec=None, **kwargs):
        """ -> the result, None without a security system, REFUSE if the call raised or is missing """
        sec = self._active() if sec is None else sec
        if sec is None:
            return None
        if sec is REFUSE or not callable(getattr(sec, name, None)):
            return REFUSE
        try:
            return getattr(sec, name)(*args, **kwargs)
        except Exception as ex:     # noqa: BLE001 - the caller refuses
            log_throttled(logger, logging.ERROR, ('mail_sec', self.service, name, type(ex).__name__),
                          f'Mail server {self.service}: security {name} failed, refusing: {ex!r}')
            return REFUSE

    # ------------------------------------------------------------------ service
    def register(self, local: tuple):
        self._call('register_service', self.service, proto='tcp', port_id=-1, local=tuple(local))

    def unregister(self):
        self._call('unregister_service', self.service, -1)

    def register_check(self, name: str, fnc):
        sec = self._system()
        if sec is not None and sec is not REFUSE and callable(getattr(sec, 'register_check', None)):
            self._call('register_check', name, fnc, sec=sec)

    # ------------------------------------------------------------------ connection
    def admit(self, ip) -> bool:
        """ right after accept(): False = close without a word """
        ip = norm_ip(ip)
        if not self.external and self.ip_lock.is_locked(ip):
            return False
        return self._call('accept', self.service, ip, -1) not in (False, REFUSE)

    def check_first(self, ip, line: bytes) -> bool:
        """ the first command line: False = foreign protocol (HTTP, TLS, SSH ...) or an error, close.
            A password line never goes to check_data, not in part: only its keyword (BBS-140, SECURITY-280 S4) """
        return self._call('check_data', self.service, norm_ip(ip), first_sample(line), expect='text',
                          port_id=-1) not in (False, REFUSE)

    def allowed_rx(self, ip) -> bool:
        """ after a receive: a ban (or whitelist change) during the session ends it """
        return self._call('allow', self.service, norm_ip(ip)) not in (False, REFUSE)

    def allowed_tx(self, ip) -> bool:
        """ before every send: a banned address gets nothing more """
        return self._call('allow_tx', self.service, norm_ip(ip)) not in (False, REFUSE)

    # ------------------------------------------------------------------ config of the security system (6.6)
    def whitelist_on(self) -> bool:
        """ the admin whitelist of this service is switched on """
        engine = self.engine()
        whitelist = (getattr(engine, 'cfg', None) or {}).get('whitelist') or {}
        return bool((whitelist.get(self.service) or {}).get('enabled'))

    def rule_mode(self, rule: str) -> str:
        """ the mode of a rule for this service ('' if unknown) """
        rules = getattr(self.engine(), 'rules', None) or {}
        entry = rules.get(rule)
        return str(entry.at(self.service).mode) if entry is not None else ''

    def count(self, ip, rx: int = 0, tx: int = 0):
        self._call('count', self.service, norm_ip(ip), rx=int(rx), tx=int(tx), port_id=-1)

    def report(self, ip, kind: str, **detail):
        self._call('report', self.service, norm_ip(ip), kind, port_id=-1, **detail)

    # ------------------------------------------------------------------ login
    def login_wait(self, ip, call: str):
        """ seconds to wait before a password may be checked (0.0 = now); REFUSE if a check raised """
        ip, call = norm_ip(ip), str(call or '').upper()[:CALL_MAX]
        sec = self._active()
        if sec is REFUSE:
            return REFUSE
        if sec is None:
            locked = self.ip_lock.is_locked(ip) or (call and self.call_lock.is_locked(call))
            return FAIL_LOCK if locked else 0.0
        waits = [self._call('login_wait', GROUP, call, sec=sec) if call else 0.0,
                 self._call('login_wait_ip', self.service, ip, sec=sec)]
        if REFUSE in waits:
            return REFUSE
        try:
            return max(0.0, *(float(w or 0.0) for w in waits))
        except (TypeError, ValueError):
            return REFUSE

    def login_fail(self, ip, call: str, reason: str, attempt: int = 0):
        ip, call = norm_ip(ip), str(call or '').upper()[:CALL_MAX]
        lock = not self.external
        self.ip_lock.fail(ip, lock=lock)
        if call:
            self.call_lock.fail(call, lock=lock)
        self.report(ip, 'login_fail', call=call, attempt=int(attempt), reason=str(reason)[:16])

    def login_ok(self, ip, call: str):
        ip, call = norm_ip(ip), str(call or '').upper()[:CALL_MAX]
        self.ip_lock.ok(ip)
        self.call_lock.ok(call)
        self.report(ip, 'login_ok', call=call)

    # ------------------------------------------------------------------ audit
    def audit(self, action: str, call: str = '', ip: str = '', **detail):
        """ written also with the security system switched off (Security API A5) """
        sec = self._system()
        if sec is None or sec is REFUSE:
            return
        self._call('audit', self.service, str(action), call=str(call or '')[:CALL_MAX], ip=norm_ip(ip) if ip else '',
                   sec=sec, **detail)
