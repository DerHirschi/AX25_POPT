"""
The login of the FTP server over radio (PRIO 145, ftp_ipoax25.md §3): no plain password on air.

The password field takes a one-time code: RFC 6238 (TOTP), HMAC-SHA1, 30 s steps, 6 digits - what every
authenticator app shows. The secret (20 bytes per base call) is made and shown only at the core's computer and
never goes over radio (user DB field, DEV-UserDB: ftp_code_secret_of(base) -> bytes | None).

- every accepted code is used: the last accepted step of a base call is kept; that step and older ones are
  refused (a heard code is worthless). The steps are written to STEPS_FILE (0600, atomic) before the login is
  answered - a store that cannot be written refuses the login (PLAN-PROTOKOLL M3). After a start no step up to
  START_STEPS ahead is taken (also when the file was lost).
- brake (PLAN-PROTOKOLL S2): BRAKE_FAILS wrong logins of a call from one sender within BRAKE_S stop that pair for
  BRAKE_S; CALL_FAILS wrong logins of a call from all senders within CALL_WINDOW_S stop the call for CALL_WINDOW_S
  (the guess space: 10 guesses an hour hit with about 3e-5)
- who: after the code check, `refused(base)` (the server's rule: no sysop/admin/own call over radio, the right
  FS, no remote lock); True or an error refuses (fail closed)
- one answer for every refusal (the session says '530 Login incorrect.'); the reason is only for the audit

    auth = CodeAuth(secret_of, refused)
    call, reason = auth.check('MD1ABC', '123456')   # ('MD1ABC', '') or ('', reason)

Tk-free, standard library only.
"""
import base64
import hashlib
import hmac
import json
import logging
import os
import re
import struct
import threading
import time

from cfg.log_helpers import log_throttled
from cfg.logger_config import logger
from ax25.ax25_ft import share_upload
from cfg.constant import CFG_data_path

STEP_S = 30
DIGITS = 6
DRIFT = 1                       # steps before and after now
START_STEPS = 1                 # steps after the start taken by nobody (with DRIFT: about 60 s)
BRAKE_FAILS = 3                 # per call and sender
BRAKE_S = 15 * 60
CALL_FAILS = 10                 # per call, all senders
CALL_WINDOW_S = 3600
STEPS_FILE = os.path.join(CFG_data_path, 'ftp_code_steps.json')
STEPS_MAX = 50000               # calls kept in the file (the oldest go)
SECRET_BYTES = 20
_CODE_RE = re.compile(r'[0-9]{%d}' % DIGITS)

# reasons (audit only, never to the client)
R_CALL, R_FORM, R_SECRET, R_CODE, R_REUSE, R_BRAKE, R_WHO, R_STORE = \
    'call', 'code_form', 'no_secret', 'code', 'code_reuse', 'brake', 'who', 'store'


def hotp(secret: bytes, counter: int, digits: int = DIGITS) -> str:
    """ RFC 4226 with SHA-1 (RFC 6238 uses it with counter = time step) """
    mac = hmac.new(bytes(secret), struct.pack('>Q', int(counter)), hashlib.sha1).digest()
    offset = mac[-1] & 0x0F
    value = struct.unpack('>I', mac[offset:offset + 4])[0] & 0x7FFFFFFF
    return str(value % (10 ** digits)).zfill(digits)


def step_of(now: float) -> int:
    return int(now // STEP_S)


def secret_text(secret: bytes) -> str:
    """ Base32 without padding (what apps take) """
    return base64.b32encode(bytes(secret)).decode('ascii').rstrip('=')


def otpauth_line(secret: bytes, call: str, issuer: str = 'PoPT') -> str:
    """ the line an authenticator app takes (typed or pasted; PoPT makes no QR code) """
    return f'otpauth://totp/{issuer}:{call}?secret={secret_text(secret)}&issuer={issuer}&digits={DIGITS}&period={STEP_S}'


def _user_db_secret(base: str):
    """ the field of DEV-UserDB (ftp_code_secret_of); not there yet or an error: None (no code login) """
    try:
        from UserDB.UserDBmain import get_user_db
        fnc = getattr(get_user_db(), 'ftp_code_secret_of', None)
        return fnc(base) if callable(fnc) else None
    except Exception as ex:     # noqa: BLE001  no secret readable: no login (fail closed)
        log_throttled(logger, logging.WARNING, ('ftp_secret', type(ex).__name__),
                      f'FTP: code secret not readable ({type(ex).__name__})')
        return None


def load_steps(path: str) -> dict:
    """ {base call: last step} of the file; {} when there is none or it cannot be read (logged) """
    try:
        with open(path, encoding='utf-8') as fh:
            raw = json.load(fh)
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as ex:
        logger.warning(f'FTP: code steps not readable ({type(ex).__name__}): only the start floor holds')
        return {}
    if not isinstance(raw, dict):
        return {}
    return {str(k): int(v) for k, v in raw.items()
            if share_upload.call_dir_name(k) == k and isinstance(v, int) and not isinstance(v, bool)}


def save_steps(path: str, steps: dict) -> bool:
    """ atomic, 0600; False when it could not be written """
    items = sorted(steps.items(), key=lambda kv: kv[1])[-STEPS_MAX:]
    tmp = f'{path}.{os.getpid()}.tmp'
    try:
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | getattr(os, 'O_NOFOLLOW', 0), 0o600)
        with os.fdopen(fd, 'w', encoding='utf-8') as fh:
            json.dump(dict(items), fh)
            fh.flush()
            os.fsync(fh.fileno())
        os.chmod(tmp, 0o600)
        os.replace(tmp, path)
        return True
    except OSError as ex:
        logger.error(f'FTP: code steps not written ({ex.strerror or ex}): code logins refused')
        try:
            os.unlink(tmp)
        except OSError:
            pass            # never made
        return False


class CodeAuth:
    def __init__(self, secret_of=None, refused=None, clock=time.time, mono=time.monotonic, steps_file=None):
        self._secret_of = secret_of or _user_db_secret
        self._refused = refused
        self._clock = clock
        self._mono = mono
        self._lock = threading.Lock()
        self._steps_file = steps_file or STEPS_FILE
        self._last = load_steps(self._steps_file)   # base call -> last accepted step
        self._fails = {}            # (base call, sender) -> [monotonic]
        self._call_fails = {}       # base call -> [monotonic]
        self._braked = {}           # (base call, sender) or base call -> monotonic until
        self._floor = step_of(clock()) + START_STEPS

    # ----------------------------------------------------------- brake
    def _held(self, key) -> bool:
        until = self._braked.get(key)
        if until is None:
            return False
        if self._mono() >= until:
            del self._braked[key]
            return False
        return True

    def braked(self, base: str, ip: str = '') -> bool:
        with self._lock:
            return self._held(base) or self._held((base, str(ip)))

    def _fail(self, base: str, ip: str = ''):
        if not base:
            return
        now = self._mono()
        pair = (base, str(ip))
        with self._lock:
            fails = [t for t in self._fails.get(pair, []) if now - t < BRAKE_S] + [now]
            if len(fails) >= BRAKE_FAILS:
                self._braked[pair] = now + BRAKE_S
                fails = []
            self._fails[pair] = fails
            calls = [t for t in self._call_fails.get(base, []) if now - t < CALL_WINDOW_S] + [now]
            if len(calls) >= CALL_FAILS:
                self._braked[base] = now + CALL_WINDOW_S
                calls = []
            self._call_fails[base] = calls
            for store in (self._fails, self._call_fails):
                for old in [k for k, v in store.items() if not v]:
                    del store[old]

    # ----------------------------------------------------------- login
    def _match(self, secret: bytes, code: str):
        """ the step of the code within the drift, or None """
        now = step_of(self._clock())
        found = None
        for step in range(now - DRIFT, now + DRIFT + 1):
            if hmac.compare_digest(hotp(secret, step), code):
                found = step            # no early return: the same work for every code
        return found

    def check(self, user, code, ip: str = '') -> tuple:
        base = share_upload.call_dir_name(user)
        if not base:
            return '', R_CALL
        if self.braked(base, ip):
            return '', R_BRAKE
        code = str(code or '').strip()
        if not _CODE_RE.fullmatch(code):
            self._fail(base, ip)
            return '', R_FORM           # never looked up: a password typed by mistake is not used
        secret = self._secret_of(base)
        if not secret:
            self._fail(base, ip)
            return '', R_SECRET
        step = self._match(bytes(secret), code)
        if step is None:
            self._fail(base, ip)
            return '', R_CODE
        with self._lock:
            if step <= self._floor or step <= self._last.get(base, -1):
                reuse, stored = True, True
            else:
                reuse = False
                self._last[base] = step     # used, also when `refused` refuses below
                stored = save_steps(self._steps_file, self._last)
        if reuse:
            self._fail(base, ip)
            return '', R_REUSE
        if not stored:
            return '', R_STORE          # the step is used in memory; without the file no login (M3)
        try:
            refused = self._refused(base) if self._refused is not None else True
        except Exception as ex:     # noqa: BLE001  fail closed
            log_throttled(logger, logging.WARNING, ('ftp_who', type(ex).__name__),
                          f'FTP: login check failed, refused ({type(ex).__name__})')
            refused = True
        if refused is not False:
            return '', R_WHO
        return base, ''
