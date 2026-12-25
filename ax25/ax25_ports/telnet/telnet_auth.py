"""
Telnet login credentials (PoPT Telnet port).

Passwords are typed in plain text by the user (decision 3: normal prompt, usable by people and
scripts/agents) but only stored as salted PBKDF2-SHA256 hash in the user DB:

    'pbkdf2_sha256$<iterations>$<salt b64>$<hash b64>'

Access mode per user (UserDB field telnet_access):
    TN_ACCESS_OFF       no telnet login (default)
    TN_ACCESS_PASSWORD  call + password
    TN_ACCESS_CALL      call only (no password, the sysop knows the risk)

Verification costs ~50 ms on a desktop (100 000 iterations) – never call it in a port thread.
"""
import base64
import hashlib
import hmac
import os

HASH_ALGO = 'pbkdf2_sha256'
DEFAULT_ITERATIONS = 100000
MIN_ITERATIONS = 1000
MAX_ITERATIONS = 2000000
SALT_LEN = 16
MIN_PASSWORD_LEN = 6
MAX_PASSWORD_LEN = 128

TN_ACCESS_OFF = 'off'
TN_ACCESS_PASSWORD = 'password'
TN_ACCESS_CALL = 'call'
TN_ACCESS_MODES = (TN_ACCESS_OFF, TN_ACCESS_PASSWORD, TN_ACCESS_CALL)

# fixed hash for unknown users: same work, so the answer time does not tell whether a call exists
_DUMMY_SALT = b'PoPT-telnet-salt'


def _b64(data: bytes) -> str:
    return base64.b64encode(data).decode('ascii')


def _pbkdf2(password: str, salt: bytes, iterations: int) -> bytes:
    return hashlib.pbkdf2_hmac('sha256', str(password).encode('utf-8'), salt, int(iterations))


def check_password_rules(password: str, call: str = '') -> str:
    """ '' if the password may be set, else an error key (GUI translates it). call: the station the password is
    for - its base call (no SSID) must not be in the password, case ignored (SECURITY-294 KANN 1, like
    gui_pw_call / web_pw_call). Only checked when a password is set: stored ones stay valid. """
    if not isinstance(password, str) or not password:
        return 'tn_pw_empty'
    if len(password) < MIN_PASSWORD_LEN:
        return 'tn_pw_short'
    if len(password) > MAX_PASSWORD_LEN:
        return 'tn_pw_long'
    if any(ord(char) < 32 or ord(char) == 127 for char in password):
        return 'tn_pw_ctrl'
    if password != password.strip():
        return 'tn_pw_space'
    base = str(call or '').strip().upper().split('-')[0]
    if base and base in password.upper():
        return 'tn_pw_call'
    return ''


def hash_password(password: str, iterations: int = DEFAULT_ITERATIONS, salt: bytes = None) -> str:
    iterations = max(MIN_ITERATIONS, min(MAX_ITERATIONS, int(iterations)))
    salt = os.urandom(SALT_LEN) if salt is None else bytes(salt)
    digest = _pbkdf2(password, salt, iterations)
    return f'{HASH_ALGO}${iterations}${_b64(salt)}${_b64(digest)}'


def parse_hash(stored):
    """ -> (iterations, salt, digest) or None for an invalid entry. """
    if not isinstance(stored, str):
        return None
    parts = stored.split('$')
    if len(parts) != 4 or parts[0] != HASH_ALGO:
        return None
    try:
        iterations = int(parts[1])
        salt = base64.b64decode(parts[2].encode('ascii'), validate=True)
        digest = base64.b64decode(parts[3].encode('ascii'), validate=True)
    except (ValueError, TypeError):
        return None
    if not (MIN_ITERATIONS <= iterations <= MAX_ITERATIONS) or not salt or len(digest) != 32:
        return None
    return iterations, salt, digest


def verify_password(password, stored) -> bool:
    """ True if the password matches the stored hash. Invalid/missing hash: False (same work). """
    parsed = parse_hash(stored)
    if parsed is None or not isinstance(password, str):
        if parsed is None and stored:
            _log_bad_hash()     # a stored hash we cannot read: refused, never "no password" (B-0318)
        dummy_verify(password)
        return False
    iterations, salt, digest = parsed
    return hmac.compare_digest(_pbkdf2(password, salt, iterations), digest)


def _log_bad_hash():
    # imported here: this module stays usable without the PoPT logging set-up (tools, tests)
    import logging
    from cfg.log_helpers import log_throttled
    from cfg.logger_config import logger
    log_throttled(logger, logging.WARNING, ('telnet_bad_hash',),
                  'Telnet auth: stored password hash not readable - login refused (set a new password)')


def dummy_verify(password=''):
    """ Same cost as a real check (unknown call, no password set). """
    _pbkdf2(str(password or ''), _DUMMY_SALT, DEFAULT_ITERATIONS)
    return False


def normalize_access(mode) -> str:
    return mode if mode in TN_ACCESS_MODES else TN_ACCESS_OFF


# ---------------------------------------------------------------------- user DB entry helpers
def apply_password(entry, password: str, date_str: str = '', iterations: int = DEFAULT_ITERATIONS,
                   call: str = None) -> str:
    """ Set the telnet password of a user DB entry (sysop, GUI). '' = ok, else error key. call: the station
    (default: the entry's call_str) - its base call must not be in the password """
    if call is None:
        call = getattr(entry, 'call_str', '')
    error = check_password_rules(password, call)
    if error:
        return error
    entry.telnet_pw_hash = hash_password(password, iterations)
    entry.telnet_pw_set = str(date_str or '')
    return ''


def clear_password(entry):
    entry.telnet_pw_hash = None
    entry.telnet_pw_set = ''
    if getattr(entry, 'telnet_access', TN_ACCESS_OFF) == TN_ACCESS_PASSWORD:
        entry.telnet_access = TN_ACCESS_OFF


def access_configured(entry) -> bool:
    """ False for an entry the sysop never gave a telnet access (auto-created by a connect, e.g. a guest). """
    return getattr(entry, 'telnet_access', '') in TN_ACCESS_MODES


def set_access(entry, mode: str):
    entry.telnet_access = normalize_access(mode)


def access_state(entry) -> dict:
    """ For GUI/CLI: mode, password set?, date; 'usable' = a login is possible. """
    if entry is None:
        return dict(mode=TN_ACCESS_OFF, pw_set=False, pw_date='', usable=False, blocked=False)
    mode = normalize_access(getattr(entry, 'telnet_access', TN_ACCESS_OFF))
    pw_set = parse_hash(getattr(entry, 'telnet_pw_hash', None)) is not None
    blocked = bool(getattr(entry, 'blocked', False))
    usable = not blocked and (mode == TN_ACCESS_CALL or (mode == TN_ACCESS_PASSWORD and pw_set))
    return dict(mode=mode, pw_set=pw_set, pw_date=str(getattr(entry, 'telnet_pw_set', '') or ''),
                usable=usable, blocked=blocked)
