"""
Global switch 'lock remote control for all connections' (user 22.12., KOORDINATION>SECURITY-43 point 5;
switch in the main window: side bar > Global > Betrieb > 'Remote zu', gui/guiMain/frames/side_global.py; console:
PoPT.py --remote-lock on|off).

    from core.security.remote_lock import is_remote_locked, set_remote_locked, lock_state
    set_remote_locked(on: bool, by: str) -> bool     persistent at once; True when it was stored on disk
    is_remote_locked() -> bool                       any thread (also Tk every second): no file I/O, no waiting
    lock_state() -> dict                             {'locked', 'by', 'since', 'error'} for the GUI / Security Center
    lock_generation() -> int                         changes at every switch to locked (ends older remote sessions)

Meaning (spec doc/specs/security_api.txt, 'Remote lock'): while on, no incoming connection gets sysop power:
- the SYS login of the CLI is refused, a SYS login of a running session ends at its next check (is_auth);
- every CLI sysop right through the rights manager (routing_sysop, beacon_sysop, ...) is refused;
- a PRP login is refused, a running one no longer counts (prp_auth.is_authenticated), PRP-Admin is refused.
The local console (the GUI of this station) is not touched. Normal use of the station (connect, mail, CQ,
reading commands) goes on. Not to be confused with the user rights' global 'remote_access_allowed', which
closes the remote CLI for everybody.

Fail closed: a file that is there but cannot be read or parsed counts as LOCKED (ERROR in the log, the GUI
shows it); a missing file is the factory state (unlocked). A failed save keeps the new state in memory (it
applies at once) and says so in the log and in lock_state()['error'].
File data/security/remote_lock.json, owner only (store.write_json_atomic). Tk-free, Python >= 3.8.
"""
import json
import logging
import os
import threading
import time

from cfg.constant import CFG_data_path
from cfg.log_helpers import log_throttled
from cfg.logger_config import logger

FILE_NAME = 'remote_lock.json'
BY_MAX = 40

_lock = threading.Lock()                # set / load; readers never take it
_path = os.path.join(CFG_data_path, 'security', FILE_NAME)
# one tuple, replaced as a whole (readers see an old or a new state, never a mix)
_state = None                           # (locked: bool, by: str, since: float, error: str) once loaded
# counts every switch to LOCKED (and a locked load): a session opened before it never counts again, even when
# it sent nothing while the lock was on (web review r42 SOLL: a waiting SYS-Web cookie was valid after unlock)
_generation = 0


def set_path(path: str):
    """ another file (tests, an other data folder); the state is read again at the next use """
    global _path, _state
    with _lock:
        _path = str(path)
        _state = None


def _read(path: str) -> tuple:
    """ (locked, by, since, error) from the file. Missing: unlocked. Unreadable or broken: LOCKED. """
    try:
        with open(path, encoding='utf-8') as file:
            data = json.load(file)
    except FileNotFoundError:
        return False, '', 0.0, ''
    except (OSError, ValueError) as ex:
        logger.error(f'Security: {FILE_NAME} not readable ({type(ex).__name__}) - remote control stays LOCKED '
                     f'until the sysop sets it again (side bar > Global > Betrieb, or PoPT.py --remote-lock off|on)')
        return True, 'error', time.time(), f'file not readable ({type(ex).__name__})'
    if not isinstance(data, dict) or not isinstance(data.get('locked'), bool):
        logger.error(f'Security: {FILE_NAME} has no valid state - remote control stays LOCKED until the sysop '
                     f'sets it again (side bar > Global > Betrieb, or PoPT.py --remote-lock off|on)')
        return True, 'error', time.time(), 'file without a valid state'
    try:
        since = float(data.get('since') or 0.0)
    except (TypeError, ValueError):
        since = 0.0
    return data['locked'], str(data.get('by') or '')[:BY_MAX], since, ''


def load() -> bool:
    """ read the stored state (start of PoPT, before the first connection). Returns the state. Never raises. """
    global _state, _generation
    with _lock:
        try:
            _state = _read(_path)
        except Exception as ex:                     # fail closed
            logger.error(f'Security: remote lock not loaded ({type(ex).__name__}) - LOCKED')
            _state = (True, 'error', time.time(), f'not loaded ({type(ex).__name__})')
        state = _state
        if state[0] is not False:
            _generation += 1
    if state[0]:
        logger.warning(f'Security: remote control for all connections is LOCKED (since {_fmt(state[2])}, '
                       f'by {state[1] or "?"})')
    return state[0]


def _fmt(ts: float) -> str:
    try:
        return time.strftime('%Y-%m-%d %H:%M', time.localtime(ts)) if ts else '?'
    except (OverflowError, OSError, ValueError):
        return '?'


def _current() -> tuple:
    state = _state
    if state is None:
        load()
        state = _state
    return state


def _current_locked() -> bool:
    """ the lock as it is now, for the audit of a switch (called under _lock: reads the file without the lock) """
    state = _state
    if state is None:
        state = _read(_path)
    return state[0] is not False


def is_remote_locked() -> bool:
    """ True while remote control is locked. Never raises: any error counts as locked (fail closed). """
    try:
        return _current()[0] is not False
    except Exception as ex:
        log_throttled(logger, logging.ERROR, ('remote_lock', type(ex).__name__),
                      f'Security: remote lock state not readable ({type(ex).__name__}) - LOCKED')
        return True


def lock_generation() -> int:
    """ Changes at every switch to locked. A remote session stores it when it starts and ends as soon as it
        differs (it was opened before a lock). Lock-free, never raises. """
    try:
        _current()
    except Exception:
        pass
    return _generation


def lock_state() -> dict:
    """ {'locked': bool, 'by': str, 'since': float, 'error': str} for the GUI; never raises """
    try:
        locked, by, since, error = _current()
        return {'locked': locked is not False, 'by': by, 'since': since, 'error': error}
    except Exception as ex:
        return {'locked': True, 'by': '', 'since': 0.0, 'error': type(ex).__name__}


def set_remote_locked(on: bool, by: str = 'gui') -> bool:
    """ Switch the lock (local only: the GUI / local console of this station, never from a connection).
        Applies at once, stores it (owner only). Returns True when it was stored. Logs and audits it. """
    global _state, _generation
    from core.security.store import make_private_dir, write_json_atomic
    on = bool(on)
    by = ''.join(ch for ch in str(by or '') if ' ' <= ch <= '~')[:BY_MAX] or '?'
    now = time.time()
    with _lock:
        try:
            old = _current_locked()
        except Exception:                           # unreadable: it counted as locked
            old = True
        if on:
            _generation += 1
        _state = (on, by, now, '')
        path = _path
        try:
            make_private_dir(os.path.dirname(path))
            write_json_atomic(path, {'locked': on, 'by': by, 'since': now})
            stored = True
        except Exception as ex:
            _state = (on, by, now, f'not saved ({type(ex).__name__})')
            stored = False
            logger.error(f'Security: remote lock {"ON" if on else "OFF"} applies now, but was not saved '
                         f'({type(ex).__name__}) - after a restart the old state comes back')
    if on:
        logger.warning(f'Security: remote control for all connections LOCKED by {by}')
    else:
        logger.warning(f'Security: remote control for all connections unlocked by {by}')
    try:
        from core.security import get_security
        # R62b: old and new value; a switch to the state it had is marked unchanged (RECHTE>KOORDINATION-80 KANN 3) -
        # still audited: locking again starts a new generation, every remote session opened before it ends
        detail = {'unchanged': True} if old == on else {}
        get_security().audit('security', 'remote_lock_on' if on else 'remote_lock_off', call=by,
                             old='on' if old else 'off', new='on' if on else 'off', **detail)
    except Exception as ex:                         # the audit never stops the switch
        log_throttled(logger, logging.WARNING, ('remote_lock_audit', type(ex).__name__),
                      f'Security: audit of the remote lock failed ({type(ex).__name__})')
    return stored


def refused(what: str, call: str = ''):
    """ one throttled INFO line per (what, call) when the lock refuses something """
    log_throttled(logger, logging.INFO, ('remote_lock_refused', what, str(call or '')[:12]),
                  f'Security: {what} of {call or "?"} refused - remote control is locked')
