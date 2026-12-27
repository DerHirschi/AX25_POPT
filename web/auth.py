"""
Login of the web areas (DEV-Web W1a; PLAN_WEB §3.4, §3.9; SECURITY_WEB_ANBINDUNG §4, §6).

* Password hash: PBKDF2-SHA256 in the format of ax25/ax25_ports/telnet/telnet_auth.py
  (pbkdf2_sha256$iter$salt$hash), 200 000 iterations for the web (Q8). DEV-UserDB moves the
  building block to a neutral pw_hash.py later; only the import changes then.
* Same work for every failed login: unknown call, no web password, account not active, locked
  call - all run a dummy PBKDF2 with the web iteration count, so the answer time does not tell
  which calls have an account. Every failure is reported to the security system as login_fail
  (also the dummy ones, SECURITY_WEB_ANBINDUNG §6.6).
* At most MAX_PARALLEL hash checks at a time (CPU of a Pi); more waiting logins get 'busy'.
* Rising wait per call (LoginBackoff: 5 free failures, then 30 s, 60 s, ... up to 15 min), not a
  hard lock: a stranger must not be able to lock the real owner out for long (DoS lever, N43f).
  The sysop can lift it (unlock). Kept here, not in the call block list of the security system
  (that would block the call on the radio ports). Per IP the security rule login_fail works.
  LoginBackoff has no web dependencies, so Telnet and PRP can use it as well (SECURITY>WEB-1 5).
* The client only learns ok / failed / busy, never the reason.

Accounts come from an object with lookup(call) -> Account | None. UserDBAccounts reads the
user DB (DEV-UserDB fields web_pw_hash, web_state, gui_role; until they exist nobody can log in).
"""
import hashlib
import logging
import re
import threading
import time

from cfg.log_helpers import log_throttled
from cfg.logger_config import logger
from web.session import ip_group
from ax25.ax25_ports.telnet.telnet_auth import check_password_rules, hash_password, parse_hash, verify_password

WEB_ITERATIONS = 200000
MIN_PASSWORD_LEN = 10
MAX_PARALLEL = 2
WAIT_SLOT = 5.0                 # seconds a login waits for a free hash slot
BACKOFF_FREE = 5                # failures without wait
BACKOFF_BASE = 30.0             # first wait (seconds), doubled per further failure
BACKOFF_MAX = 15 * 60.0
BACKOFF_FORGET = 60 * 60.0      # a call without failures for this long starts again at 0
BACKOFF_MAX_ENTRIES = 10000
IP_FREE = 20                    # failed logins of one client IP without wait (many users behind one NAT)
IP_BASE = 10.0
IP_MAX = 5 * 60.0

STATE_PENDING = 'pending'       # registered in the browser, radio confirmation missing
STATE_LIMITED = 'limited'       # confirmed, waits for the sysop (read only)
STATE_FULL = 'full'
STATE_OFF = 'off'
WEB_STATES = (STATE_PENDING, STATE_LIMITED, STATE_FULL, STATE_OFF)
LOGIN_STATES = (STATE_LIMITED, STATE_FULL)
WRITABLE_FIELDS = frozenset(('web_pw_hash', 'web_state', 'web_pw_set'))

_DUMMY_SALT = b'PoPT-web-dummy-salt'
_BASE_CALL_RE = re.compile(r'^(?=.*[A-Z])(?=.*[0-9])[A-Z0-9]{3,6}\Z')      # \Z: '$' lets a trailing '\n' through

RESULT_OK = 'ok'
RESULT_FAIL = 'fail'
RESULT_BUSY = 'busy'


def base_call(call) -> str:
    """ 'md1abc-7' -> 'MD1ABC'; '' if it is no call (letters and a digit, 3..6 characters). """
    if not isinstance(call, str):
        return ''
    call = call.strip().upper().split('-')[0]
    return call if _BASE_CALL_RE.match(call) else ''


def encodable(text) -> bool:
    """ str that is valid UTF-8 (a lone surrogate from JSON is not, R20b W-S1). """
    if not isinstance(text, str):
        return False
    try:
        text.encode('utf-8')
    except UnicodeEncodeError:
        return False
    return True


def check_web_password(call: str, password: str) -> str:
    """ '' if the password may be set, else an error key (the page translates it). """
    if isinstance(password, str) and not encodable(password):
        return 'web_pw_chars'
    err = check_password_rules(password)
    if err:
        return err.replace('tn_', 'web_')
    if len(password) < MIN_PASSWORD_LEN:
        return 'web_pw_short'
    if base_call(call) and base_call(call) in password.upper():
        return 'web_pw_call'
    return ''


def hash_web_password(password: str) -> str:
    return hash_password(password, WEB_ITERATIONS)


def dummy_verify(password='') -> bool:
    hashlib.pbkdf2_hmac('sha256', str(password or '').encode('utf-8', 'replace'), _DUMMY_SALT, WEB_ITERATIONS)
    return False


def _fail(what: str, ex: Exception):
    """ Error in a login/lock path (B-0318): the caller answers 'no access' / 'blocked'; one throttled
    ERROR line per path and error class, never a password, hash or host. """
    log_throttled(logger, logging.ERROR, ('web_auth', what, ex.__class__.__name__),
                  f'Web login: {what} failed ({ex.__class__.__name__}) - treated as no access')


def verify_web_password(password, stored) -> bool:
    """ Like telnet_auth.verify_password, but an invalid/missing hash costs the web iterations, and a
    password that is no valid UTF-8 counts as wrong after the same work (R20b W-S1). Never raises. """
    if not encodable(password):
        return dummy_verify('')
    if parse_hash(stored) is None:
        return dummy_verify(password)
    try:
        return verify_password(password, stored)
    except Exception as ex:
        _fail('password check', ex)
        dummy_verify('')
        return False


class LoginBackoff:
    """ Rising wait per key (call) after failed logins. Thread-safe, bounded, no I/O.

        wait(key) -> seconds until the next attempt may be checked (0.0 = now)
        fail(key) -> failures so far;  ok(key) / unlock(key) -> start again at 0 """

    def __init__(self, free: int = BACKOFF_FREE, base: float = BACKOFF_BASE, maximum: float = BACKOFF_MAX,
                 forget: float = BACKOFF_FORGET, max_entries: int = BACKOFF_MAX_ENTRIES, clock=time.time):
        self.free = int(free)
        self.base = float(base)
        self.maximum = float(maximum)
        self.forget = float(forget)
        self.max_entries = int(max_entries)
        self._clock = clock
        self._lock = threading.Lock()
        self._fails = {}            # key -> [count, time of the last failure]

    def _delay(self, count: int) -> float:
        over = count - self.free
        if over < 0:
            return 0.0
        return min(self.maximum, self.base * (2 ** min(over, 30)))

    def _get(self, key, now):
        rec = self._fails.get(key)
        if rec is not None and now - rec[1] > max(self.forget, self._delay(rec[0])):
            del self._fails[key]
            return None
        return rec

    def wait(self, key) -> float:
        now = self._clock()
        with self._lock:
            rec = self._get(key, now)
            if rec is None:
                return 0.0
            return max(0.0, rec[1] + self._delay(rec[0]) - now)

    def fail(self, key) -> int:
        now = self._clock()
        with self._lock:
            rec = self._get(key, now)
            if rec is None:
                rec = self._fails[key] = [0, now]
                if len(self._fails) > self.max_entries:
                    self._evict(now, key)
            rec[0] += 1
            rec[1] = now
            return rec[0]

    def _evict(self, now: float, keep):
        """ Full: drop entries without a running wait first, so trying many calls cannot reset the
        wait of a victim (R18 NIT); only if all wait, the oldest goes. """
        for k in list(self._fails):
            if len(self._fails) <= self.max_entries:
                return
            rec = self._fails[k]
            if k != keep and rec[1] + self._delay(rec[0]) <= now:
                del self._fails[k]
        while len(self._fails) > self.max_entries:
            oldest = next(k for k in self._fails if k != keep)
            del self._fails[oldest]

    def ok(self, key):
        with self._lock:
            self._fails.pop(key, None)

    unlock = ok

    def ok_all(self, match) -> int:
        """ Start again at 0 for every key with match(key) True (e.g. all ways of one call). -> keys dropped """
        with self._lock:
            keys = [k for k in self._fails if match(k)]
            for k in keys:
                del self._fails[k]
        return len(keys)

    def waiting(self) -> dict:
        """ For the sysop: key -> seconds still to wait (only keys that wait now). """
        now = self._clock()
        with self._lock:
            ret = {}
            for key in list(self._fails):
                rec = self._get(key, now)
                if rec is not None:
                    left = rec[1] + self._delay(rec[0]) - now
                    if left > 0:
                        ret[key] = left
            return ret


class Account:
    __slots__ = ('call', 'pw_hash', 'state', 'blocked', 'role', 'encoding')

    def __init__(self, call: str, pw_hash: str = '', state: str = STATE_OFF, blocked: bool = False, role: str = '',
                 encoding: str = ''):
        self.call = call
        self.encoding = str(encoding or '')
        self.pw_hash = pw_hash or ''
        self.state = state if state in WEB_STATES else STATE_OFF
        self.blocked = bool(blocked)
        self.role = role or ''

    @property
    def can_login(self) -> bool:
        return self.state in LOGIN_STATES and not self.blocked and parse_hash(self.pw_hash) is not None


class UserDBAccounts:
    """ Accounts from the user DB; writes only the web fields (W2, register.py). Field names agreed with DEV-UserDB
    (USERDB>WEB-1/-2: web_pw_hash, web_state, gui_role). Blocked: UserDB.rights_manager.is_blocked
    (feature/userdb@48044140); until that is merged the same check runs here. """

    def __init__(self, user_db=None, global_rights=None):
        self._user_db = user_db
        self._global_rights = global_rights

    def _db(self):
        if self._user_db is not None:
            return self._user_db
        from UserDB.UserDBmain import USER_DB
        return USER_DB

    def _block_list(self) -> list:
        rights = self._global_rights
        if rights is None:
            from cfg.popt_config import POPT_CFG
            rights = POPT_CFG.global_rights
        rights = rights() if callable(rights) else rights
        return [str(c).upper() for c in (rights or {}).get('block_list', []) or []]

    def is_blocked(self, call: str, entry=None) -> bool:
        """ Fail closed (B-0318): any error -> blocked, with a log line. """
        try:
            from UserDB.rights_manager import is_blocked
        except ImportError:
            is_blocked = None
        try:
            if is_blocked is not None and self._global_rights is None and self._user_db is None:
                return bool(is_blocked(call))
            base = base_call(call)
            for blocked in self._block_list():
                if blocked == base or blocked.split('-')[0] == base:
                    return True
            return bool(getattr(entry, 'blocked', False))
        except Exception as ex:
            _fail('block check', ex)
            return True

    def state(self, call: str):
        """ -> (web_state as stored, blocked) or None if the call is not in the user DB. """
        call = base_call(call)
        if not call:
            return None
        try:
            entry = self._db().get_entry(call, add_new=False)
        except Exception as ex:
            _fail('user DB read', ex)         # no entry = no account = no access
            return None
        if not entry:
            return None
        return str(getattr(entry, 'web_state', '') or ''), self.is_blocked(call, entry)

    def write(self, call: str, add_new: bool = False, **fields) -> bool:
        """ Sets web fields of the user DB entry and saves (W2). Only the fields of the web account. """
        call = base_call(call)
        if not call or not fields or any(key not in WRITABLE_FIELDS for key in fields):
            return False
        db = self._db()
        try:
            lock = getattr(db, '_lock', None)
            if lock is not None:
                with lock:
                    entry = db.get_entry(call, add_new=add_new)
                    if not entry:
                        return False
                    for key, value in fields.items():
                        setattr(entry, key, value)
            else:
                entry = db.get_entry(call, add_new=add_new)
                if not entry:
                    return False
                for key, value in fields.items():
                    setattr(entry, key, value)
            db.save_data()
        except Exception as ex:
            _fail('user DB write', ex)        # nothing changed for the caller (403/503)
            return False
        return True

    def list_accounts(self) -> list:
        """ For the sysop (WEBUSER, GUI): every entry with a web account, sorted by call.
        -> [{'call', 'state', 'pw_set', 'blocked'}]; never the hash. """
        db = self._db()
        lock = getattr(db, '_lock', None)
        entries = getattr(db, 'db', None)
        if not isinstance(entries, dict):
            return []
        if lock is not None:
            with lock:
                items = list(entries.items())
        else:
            items = list(entries.items())
        ret = []
        for key, entry in items:
            state = str(getattr(entry, 'web_state', '') or '')
            call = base_call(key)
            if not state or not call or call != str(key).upper():
                continue
            ret.append({'call': call, 'state': state, 'pw_set': str(getattr(entry, 'web_pw_set', '') or ''),
                        'blocked': self.is_blocked(call, entry)})
        ret.sort(key=lambda x: x['call'])
        return ret

    def lookup(self, call: str):
        call = base_call(call)
        if not call:
            return None
        try:
            entry = self._db().get_entry(call, add_new=False)
        except Exception as ex:
            _fail('user DB read', ex)         # unknown account: login refused (dummy hash, 401)
            return None
        if not entry:
            return None
        return Account(call,
                       pw_hash=getattr(entry, 'web_pw_hash', '') or '',
                       state=getattr(entry, 'web_state', STATE_OFF) or STATE_OFF,
                       blocked=self.is_blocked(call, entry),
                       role=getattr(entry, 'gui_role', '') or '',
                       encoding=getattr(entry, 'Encoding', '') or '')


class WebAuth:
    """ Password check of one area. login() blocks for one PBKDF2 (call it from the request thread,
    never from a port or the core thread). """

    def __init__(self, accounts, security, clock=time.time, max_parallel: int = MAX_PARALLEL,
                 wait_slot: float = WAIT_SLOT):
        self.accounts = accounts
        self.security = security
        self.backoff = LoginBackoff(clock=clock)
        # per client IP (R20b W-N4): generous, only against one source keeping both hash slots busy
        self.ip_backoff = LoginBackoff(free=IP_FREE, base=IP_BASE, maximum=IP_MAX, clock=clock)
        self._slots = threading.BoundedSemaphore(max_parallel)
        self.slots = self._slots        # shared with the registration (register.py): one PBKDF2 budget
        self._wait_slot = float(wait_slot)
        self._attempts = {}
        self._lock = threading.Lock()

    def login(self, call_raw, password, ip: str):
        """ -> (RESULT_OK | RESULT_FAIL | RESULT_BUSY, Account | None) """
        call = base_call(call_raw)
        if not call:
            # no call at all: answered without a hash (it tells nothing about accounts) - W-N4
            self.security.login_fail(ip, '', 'bad_call', attempt=0)
            self.ip_backoff.fail(ip_group(ip))
            return RESULT_FAIL, None
        # IPv6: one host holds a whole /64 - the limit counts per /64, like the sessions (SECURITY>WEB-23 W2)
        if self.ip_backoff.wait(ip_group(ip)) > 0:
            self.security.login_fail(ip, call, 'ip_wait', attempt=0)
            return RESULT_FAIL, None
        if not self._slots.acquire(timeout=self._wait_slot):
            return RESULT_BUSY, None
        try:
            account = None
            reason = ''
            if self.backoff.wait(call) > 0:
                reason = 'call_wait'
            else:
                account = self.accounts.lookup(call)
                if account is None:
                    reason = 'unknown'
                elif not account.can_login:
                    reason = 'no_access'
            if reason:
                dummy_verify(password)
            elif not verify_web_password(password, account.pw_hash):
                reason = 'password'
        finally:
            self._slots.release()
        if reason:
            attempt = self._count(call)
            self.security.login_fail(ip, call, reason, attempt=attempt)
            if reason != 'call_wait':
                self.backoff.fail(call)
            self.ip_backoff.fail(ip_group(ip))
            return RESULT_FAIL, None
        self._reset(call)
        self.backoff.ok(call)
        self.security.login_ok(ip, call)
        return RESULT_OK, account

    def _count(self, call: str) -> int:
        with self._lock:
            n = self._attempts.pop(call, 0) + 1
            self._attempts[call] = n
            while len(self._attempts) > 1000:
                self._attempts.pop(next(iter(self._attempts)))
            return n

    def _reset(self, call: str):
        with self._lock:
            self._attempts.pop(call, None)
