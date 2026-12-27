"""
PRIO 104 (was PRIO 77): line shell over PRP-Admin, spec doc/protokolle/prp.md appendix D (SECURITY>PRP-29, -64).

Off by default and set locally only (prp_cfg 'admin_shell*': remote SET refused, an import never switches it
on and keeps the call list). A shell needs, for the pair admin call -> own station, a shell key entered by
hand at both ends (keys.py) AND the PRP password of the admin call (shorter than PASSWORD_MIN: a warning, K-4).

This module: settings with their limits, the checks on call list and password (Tk-free, fail-closed).
"""
import logging

from cfg.log_helpers import log_throttled
from cfg.logger_config import logger

PASSWORD_MIN = 10           # user decision N102 (a): login is challenge/hash, no single characters asked

# setting -> (default, min, max); values outside are clamped, unreadable ones take the default
LIMITS = {
    'admin_shell_idle_min':  (60, 10, 480),     # minutes without input until the shell ends
    'admin_shell_session_h': (8, 1, 24),        # hours a session lasts at most
    'admin_shell_out_kb':    (16, 1, 256),      # output per command line, then cut
    'admin_shell_rate_pct':  (30, 10, 50),      # share of the port's air time for output (SECURITY>PRP-29: <= 50)
}
NO_CALL_WILDCARDS = ('ALL', '*')


def limits(cfg) -> dict:
    """ the limits of prp_cfg, each clamped to its range """
    cfg = cfg if isinstance(cfg, dict) else {}
    out = {}
    for key, (default, low, high) in LIMITS.items():
        try:
            value = int(cfg.get(key, default))
        except (TypeError, ValueError):     # unreadable value: the default (always inside the range)
            value = default
        out[key] = min(high, max(low, value))
    return out


def shell_enabled(cfg) -> bool:
    return isinstance(cfg, dict) and cfg.get('admin_shell') is True


def root_allowed(cfg) -> bool:
    """ K-3: the shell while PoPT runs as root - only with its own local switch, exactly True """
    return isinstance(cfg, dict) and cfg.get('admin_shell_root_ok') is True


def transcript_on(cfg) -> bool:
    """ K-5: keep the output in a local transcript, exactly True """
    return isinstance(cfg, dict) and cfg.get('admin_shell_transcript') is True


def norm_calls(calls) -> list:
    """ admin calls with SSID, upper case; wildcards ('all', '*') and junk are dropped (never 'everyone') """
    if not isinstance(calls, (list, tuple)):
        return []
    out = []
    for call in calls:
        call = str(call or '').strip().upper()
        if call and call not in NO_CALL_WILDCARDS and call not in out:
            out.append(call)
    return out


def call_allowed(cfg, call) -> bool:
    """ exact call with SSID in admin_shell_calls """
    try:
        return str(call or '').strip().upper() in norm_calls(cfg.get('admin_shell_calls'))
    except Exception as ex:
        log_throttled(logger, logging.WARNING, ('prp_shell_calls', type(ex).__name__),
                      f"PRP shell: call list not readable ({type(ex).__name__}), refused")
        return False


def password_state(rights, call) -> str:
    """ K-4 (spec D.5): 'ok' / 'short' / 'unknown' for the PRP password of call. Since N169 only H is stored, not
    the length: the user DB keeps the flag prp_pw_len_ok (set where the password is set locally; never the length).
    rights.prp_pw_len_ok(call) -> True / False / None. Missing helper or any error: 'unknown' - it only warns. """
    try:
        getter = getattr(rights, 'prp_pw_len_ok', None)
        flag = getter(call) if callable(getter) else None
    except Exception as ex:
        log_throttled(logger, logging.WARNING, ('prp_shell_pw', type(ex).__name__),
                      f"PRP shell: password length of {call} not readable ({type(ex).__name__})")
        flag = None
    if flag is True:
        return 'ok'
    return 'short' if flag is False else 'unknown'
