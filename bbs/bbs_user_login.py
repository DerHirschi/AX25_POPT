"""
BBS user login with BayCom or MD5 password (PLAN_BBS_LOGIN S3, KOORDINATION>BBS-27/-28).

Off by default and per user (UserDB bbs_pw / bbs_pw_type, always on the entry of the base call,
so another SSID does not get around it). A wrong answer ends the connection (OpenBCM). 5 failed
logins of one call within 1 h lock that call for 1 h (user decision F1). Own station calls (sysop
at the terminal, loopback) are never asked and never locked.
No Tk, no core objects; the BOX CLI (cli/cli_frontends/cliBOX.py) drives it.
"""
import logging
import threading
import time
from collections import OrderedDict

from cfg.log_helpers import log_throttled
from cfg.logger_config import logger
from cli.cli_main import login_pw as lp

LOCK_FAILS = 5
LOCK_WINDOW = 3600
LOCK_TIME = 3600
_FAILS_MAX_CALLS = 1000         # oldest calls drop out. Not a flood risk (review P19 NIT-2): a failed login
                                # only counts for a call with a password set and switched on, so made-up
                                # calls never get here. The lock is kept in memory only: a restart lifts it,
                                # the waiting times of the security system stay (NIT-1).

_FAILS = OrderedDict()          # base call -> [timestamps of failed logins]
_FAILS_LOCK = threading.Lock()


def base_call(call: str) -> str:
    return str(call or '').upper().split('-')[0]


PW_DB_ERROR = 'DB_ERROR'         # not a procedure: the UserDB failed, no login (AP-10 A1)


def user_pw_cfg(user_db, call: str):
    """ -> (pw_type, password) for the base call; ('OFF', '') without a usable password.
        (PW_DB_ERROR, '') when the UserDB cannot be read: fail closed, the caller ends the session
        instead of letting the user in without a check (AP-10 A1, like sf_pw_cfg). """
    try:
        ent = user_db.get_entry(base_call(call), add_new=False)
    except Exception as ex:
        log_throttled(logger, logging.ERROR, ('bbs_user_pw_cfg', type(ex).__name__),
                      f"BBS login: UserDB entry of {base_call(call)} not readable ({type(ex).__name__}), "
                      f"login refused")
        return PW_DB_ERROR, ''
    if not ent:
        return lp.PW_TYPE_OFF, ''
    password = str(getattr(ent, 'bbs_pw', '') or '')
    pw_type = lp.norm_pw_type(getattr(ent, 'bbs_pw_type', lp.PW_TYPE_OFF))
    if not password or pw_type == lp.PW_TYPE_OFF:
        return lp.PW_TYPE_OFF, ''
    if pw_type == lp.PW_TYPE_BAYCOM and not lp.baycom_challenge(password):
        return lp.PW_TYPE_OFF, ''           # only blanks: nothing to ask for
    return pw_type, password


def _recent(call: str, now: float):
    stamps = [stamp for stamp in _FAILS.get(call, []) if now - stamp < LOCK_WINDOW + LOCK_TIME]
    if stamps:
        _FAILS[call] = stamps
    else:
        _FAILS.pop(call, None)
    return stamps


def is_locked(call: str, now=None) -> bool:
    now = time.time() if now is None else now
    call = base_call(call)
    with _FAILS_LOCK:
        stamps = _recent(call, now)
        in_window = [stamp for stamp in stamps if now - stamp < LOCK_WINDOW]
        if len(in_window) >= LOCK_FAILS:
            return True
        # locked until LOCK_TIME after the failed login that completed a series of LOCK_FAILS
        for i in range(len(stamps) - LOCK_FAILS + 1):
            series = stamps[i:i + LOCK_FAILS]
            if series[-1] - series[0] < LOCK_WINDOW and now - series[-1] < LOCK_TIME:
                return True
        return False


def note_fail(call: str, now=None) -> int:
    """ -> number of failed logins of the call within LOCK_WINDOW. """
    now = time.time() if now is None else now
    call = base_call(call)
    with _FAILS_LOCK:
        stamps = _recent(call, now)
        stamps.append(now)
        _FAILS[call] = stamps
        _FAILS.move_to_end(call)
        while len(_FAILS) > _FAILS_MAX_CALLS:
            _FAILS.popitem(last=False)
        return len([stamp for stamp in stamps if now - stamp < LOCK_WINDOW])


def note_ok(call: str):
    with _FAILS_LOCK:
        _FAILS.pop(base_call(call), None)


LOCK_PROVIDER = 'bbs_call'      # service name in the security window (SKIZZE_CALL_SPERRE_GUI, variant A)


def locked_calls(now=None) -> list:
    """ Calls with failed BBS logins, for the security window: [{'call', 'fails', 'left'}].
        fails: failed logins within LOCK_WINDOW; left: seconds the call is still locked (0 = not locked).
        Own station calls never get here (never counted, BBS-28). No password, no answer. """
    now = time.time() if now is None else now
    with _FAILS_LOCK:
        calls = list(_FAILS)
    rows = []
    for call in calls:
        with _FAILS_LOCK:
            stamps = list(_recent(call, now))
        if not stamps:
            continue
        left = 0
        if is_locked(call, now=now):
            ends = [stamps[i + LOCK_FAILS - 1] + LOCK_TIME for i in range(len(stamps) - LOCK_FAILS + 1)
                    if stamps[i + LOCK_FAILS - 1] - stamps[i] < LOCK_WINDOW]
            left = max(1, int(max(ends, default=now) - now + 0.999))
        rows.append({'call': call, 'fails': len([s for s in stamps if now - s < LOCK_WINDOW]), 'left': left})
    rows.sort(key=lambda row: (-row['left'], row['call']))
    return rows


def unlock(call) -> bool:
    """ The sysop lifts the lock of a call (security window). True if there was something to lift. """
    call = base_call(call)
    with _FAILS_LOCK:
        return _FAILS.pop(call, None) is not None


def register_lock_provider(sec) -> bool:
    """ Shows the BBS call locks in the security window, if the security system offers it
        (sec.register_lock_provider by DEV-Security, R28). Older/Null security: nothing. """
    fnc = getattr(sec, 'register_lock_provider', None)
    if not callable(fnc):
        return False
    try:
        fnc(LOCK_PROVIDER, locked_calls, unlock)
    except Exception as ex:
        log_throttled(logger, logging.ERROR, ('bbs_lock_provider', type(ex).__name__),
                      f"BBS: call locks not shown in the security window ({type(ex).__name__})")
        return False
    return True


def reset():
    """ Tests only. """
    with _FAILS_LOCK:
        _FAILS.clear()


class UserLogin:
    """ One login of one connection: challenge, collect the answer line, check it once. """
    def __init__(self, pw_type: str, password: str, prompt_call: str, rng=None):
        self.pw_type = lp.norm_pw_type(pw_type)
        self._password = password
        self._prompt_call = prompt_call
        self._rng = rng
        self._positions = None
        self._md5_challenge = ''
        self._buffer = ''

    def challenge(self) -> str:
        """ Prompt line with CR: 'MD1BBS> 9 19 27 12 38' or 'MD1BBS> [1234567890]'. """
        if self.pw_type == lp.PW_TYPE_MD5:
            self._md5_challenge = lp.md5_challenge(rng=self._rng)
            return f"{self._prompt_call}> [{self._md5_challenge}]\r"
        self._positions = lp.baycom_challenge(self._password, rng=self._rng)
        return f"{self._prompt_call}> {lp.format_baycom_challenge(self._positions)}\r"

    def feed(self, text: str):
        """ -> None while the answer line is not complete, then (ok: bool, rest: str). """
        self._buffer += (text or '').replace('\n', '\r')
        if '\r' not in self._buffer:
            if len(self._buffer) > 1024:            # no line end at all: judge what came
                line, rest = self._buffer, ''
            else:
                return None
        else:
            line, rest = self._buffer.split('\r', 1)
        self._buffer = ''
        return self.check(line), rest

    def check(self, answer: str) -> bool:
        if self.pw_type == lp.PW_TYPE_MD5:
            return lp.md5_check(self._md5_challenge, self._password, answer)
        if self.pw_type == lp.PW_TYPE_BAYCOM and self._positions:
            return lp.baycom_check(self._password, self._positions, answer)
        return False
