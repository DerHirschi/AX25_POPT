"""
The login of the FTP server over radio (PRIO 145, ftp_ipoax25.md §3): no plain password on air.

The password field takes a one-time code: RFC 6238 (TOTP), HMAC-SHA1, 30 s steps, 6 digits - what every
authenticator app shows. The secret (20 bytes per base call) is made and shown only at the core's computer and
never goes over radio (user DB field, DEV-UserDB: ftp_code_secret_of(base) -> bytes | None).

- every accepted code is used: the last accepted step of a base call is kept; that step and older ones are
  refused (a heard code is worthless). After a start no step up to START_STEPS ahead is taken (the store is in
  memory; a code used just before a restart cannot come back).
- brake: BRAKE_FAILS wrong logins of a call within BRAKE_S stop its code logins for BRAKE_S (all senders)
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
import logging
import re
import struct
import threading
import time

from cfg.log_helpers import log_throttled
from cfg.logger_config import logger
from ax25.ax25_ft import share_upload

STEP_S = 30
DIGITS = 6
DRIFT = 1                       # steps before and after now
START_STEPS = 1                 # steps after the start taken by nobody (with DRIFT: about 60 s)
BRAKE_FAILS = 3
BRAKE_S = 15 * 60
SECRET_BYTES = 20
_CODE_RE = re.compile(r'[0-9]{%d}' % DIGITS)

# reasons (audit only, never to the client)
R_CALL, R_FORM, R_SECRET, R_CODE, R_REUSE, R_BRAKE, R_WHO = \
    'call', 'code_form', 'no_secret', 'code', 'code_reuse', 'brake', 'who'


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


class CodeAuth:
    def __init__(self, secret_of=None, refused=None, clock=time.time, mono=time.monotonic):
        self._secret_of = secret_of or _user_db_secret
        self._refused = refused
        self._clock = clock
        self._mono = mono
        self._lock = threading.Lock()
        self._last = {}             # base call -> last accepted step
        self._fails = {}            # base call -> [monotonic]
        self._braked = {}           # base call -> monotonic until
        self._floor = step_of(clock()) + START_STEPS

    # ----------------------------------------------------------- brake
    def braked(self, base: str) -> bool:
        with self._lock:
            until = self._braked.get(base)
            if until is None:
                return False
            if self._mono() >= until:
                del self._braked[base]
                return False
            return True

    def _fail(self, base: str):
        if not base:
            return
        now = self._mono()
        with self._lock:
            fails = [t for t in self._fails.get(base, []) if now - t < BRAKE_S] + [now]
            if len(fails) >= BRAKE_FAILS:
                self._braked[base] = now + BRAKE_S
                fails = []
            self._fails[base] = fails
            for old in [k for k, v in self._fails.items() if not v]:
                del self._fails[old]

    # ----------------------------------------------------------- login
    def _match(self, secret: bytes, code: str):
        """ the step of the code within the drift, or None """
        now = step_of(self._clock())
        found = None
        for step in range(now - DRIFT, now + DRIFT + 1):
            if hmac.compare_digest(hotp(secret, step), code):
                found = step            # no early return: the same work for every code
        return found

    def check(self, user, code) -> tuple:
        base = share_upload.call_dir_name(user)
        if not base:
            return '', R_CALL
        if self.braked(base):
            return '', R_BRAKE
        code = str(code or '').strip()
        if not _CODE_RE.fullmatch(code):
            self._fail(base)
            return '', R_FORM           # never looked up: a password typed by mistake is not used
        secret = self._secret_of(base)
        if not secret:
            self._fail(base)
            return '', R_SECRET
        step = self._match(bytes(secret), code)
        if step is None:
            self._fail(base)
            return '', R_CODE
        with self._lock:
            if step <= self._floor or step <= self._last.get(base, -1):
                reuse = True
            else:
                reuse = False
                self._last[base] = step     # used, also when `refused` refuses below
        if reuse:
            self._fail(base)
            return '', R_REUSE
        try:
            refused = self._refused(base) if self._refused is not None else True
        except Exception as ex:     # noqa: BLE001  fail closed
            log_throttled(logger, logging.WARNING, ('ftp_who', type(ex).__name__),
                          f'FTP: login check failed, refused ({type(ex).__name__})')
            refused = True
        if refused is not False:
            return '', R_WHO
        return base, ''
