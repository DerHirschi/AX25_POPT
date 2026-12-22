"""
Revoke access and lock remote control without GUI (DEV-Rechte, rights gap check R42 L-R1/L-R3, KOORDINATION 22.12.).

    python3 PoPT.py --set-password MD2XYZ --for prp --clear [--yes]       # remove the PRP login password
    python3 PoPT.py --set-password MD2XYZ --for telnet --clear [--yes]    # remove the Telnet password (mode -> off)
    python3 PoPT.py --telnet-mode MD2XYZ off|call|password [--dry-run]  # Telnet access mode of the base call
    python3 PoPT.py --block MD2XYZ on|off [--dry-run]                   # blocked flag of exactly this call
    python3 PoPT.py --remote-lock on|off [--dry-run]                    # remote control locked for all connections

Openings (SECURITY>RECHTE-12 MUSS): --telnet-mode call, --telnet-mode password from off, --block off and
--remote-lock off need a 'y' at the terminal or --yes, else rc 2 and nothing changes - the first steps of an
attacker with a shell or of a wrongly copied script. Revocations go without a question (fast in an incident);
--dry-run never asks.

Before, a headless station could not take back a leaked login or lock remote control (rights tab and GUI switch
only). The same setters as the GUI (UserDB/rights_manager, core/security/remote_lock); the console saves at once
(not save_data_soon), checks that the file was written and appends an audit line with audit_offline (the engine
is not running). Like core/console_access: local only (imported by PoPT.py alone), runs instead of the start
while no PoPT runs (instance lock). Passwords are never read here - only removed. Tk-free, Python >= 3.8.
"""
import os
import sys

from cfg.constant import CFG_user_db_json
from cfg.logger_config import logger
from core.console_access import (EXIT_ERROR, EXIT_OK, TARGET_PRP, TARGET_TELNET, _audit, _clean_call,
                                 _rights_manager, _save_now)
from core.console_files import FileWatch, check_writable
from fnc.ax25_fnc import validate_ax25Call

ON_OFF = {'on': True, 'off': False}
CLEAR_TARGETS = (TARGET_PRP, TARGET_TELNET)
NOT_CONFIRMED = 'not confirmed, nothing changed'


def confirm(question: str, yes=False, out=print, stdin=None, ask=input) -> bool:
    """ True with --yes or a 'y' at the terminal; without a terminal and without --yes: False (scripts stop) """
    if yes:
        return True
    stream = stdin or sys.stdin
    if not (hasattr(stream, 'isatty') and stream.isatty()):
        out("this opens access: without a terminal it needs --yes")
        return False
    try:
        answer = ask(question + ' [y/N] ')
    except (EOFError, KeyboardInterrupt):
        answer = ''
    return str(answer).strip().lower() in ('y', 'yes', 'j', 'ja')


def _user_db(user_db):
    if user_db is None:
        from UserDB.UserDBmain import USER_DB
        user_db = USER_DB
    return user_db


def _checked_call(call: str, user_db) -> tuple:
    """ -> (call, error): call upper case without blanks; error text for an invalid call or an unreadable DB """
    call = _clean_call(call)
    if not validate_ax25Call(call):
        return call, f"invalid call '{call}'"
    if getattr(user_db, '_save_blocked', False):
        return call, 'the user DB could not be read at start, it is not overwritten (see log)'
    return call, ''


def _write(user_db, change) -> str:
    """ change() under a FileWatch, then save at once; '' = on disk, else an error text """
    error = check_writable(os.path.dirname(CFG_user_db_json) or '.')
    if error:
        return error
    watch = FileWatch([CFG_user_db_json])
    error = change()
    if error:
        return error
    _save_now(user_db)
    if watch.not_written():
        return f'{CFG_user_db_json} not written (see log)'
    return ''


def _stored_entry(user_db, call: str):
    """ the stored entry of exactly call (SSID entries apart), None without one (never a held/volatile one) """
    db = getattr(user_db, 'db', None)
    return db.get(call) if isinstance(db, dict) else None


# ---------------------------------------------------------------- --clear for prp / telnet

def clear_password(call: str, target: str, user_db=None, notes=None) -> str:
    """ Removes the PRP or Telnet password of the base call (Telnet: mode 'password' -> 'off').
        '' = ok, else an error text """
    target = str(target or '').lower()
    if target not in CLEAR_TARGETS:
        return f"--clear here only for {'/'.join(CLEAR_TARGETS)}"
    user_db = _user_db(user_db)
    call, error = _checked_call(call, user_db)
    if error:
        return error
    base = call.split('-')[0]
    entry = _stored_entry(user_db, base)
    rights = _rights_manager(user_db)
    if target == TARGET_PRP:
        if entry is None or not getattr(entry, 'auth_password', None):
            return f'{base} has no PRP password'
        error = _write(user_db, lambda: rights.clear_prp_password(base) or '')
        if not error:
            _audit('prp_pw_removed', base, notes, service='rights')
        return error
    state = rights.get_telnet_state(base)
    if entry is None or not state.get('pw_set'):
        return f'{base} has no Telnet password'
    error = _write(user_db, lambda: rights.clear_telnet_password(base) or '')
    if not error:
        _audit('tn_pw_removed', base, notes, service='rights', mode=rights.get_telnet_state(base).get('mode'))
    return error


def run_clear_password(call: str, target: str, yes=False, out=print, stdin=None, ask=input) -> int:
    """ --set-password CALL --for prp|telnet --clear: only with --yes or a 'y' at the terminal (like --for web) """
    target = str(target or '').lower()
    base = _clean_call(call).split('-')[0]
    what = 'PRP' if target == TARGET_PRP else 'Telnet'
    if not yes:
        stream = stdin or sys.stdin
        if not (hasattr(stream, 'isatty') and stream.isatty()):
            out("--clear without a terminal needs --yes")
            return EXIT_ERROR
        if not confirm(f"Remove the {what} password of {base}?", out=out, stdin=stream, ask=ask):
            out("Nothing changed")
            return EXIT_ERROR
    notes = []
    error = clear_password(call, target, notes=notes)
    if error:
        out(f"Not removed: {error}")
        logger.error(f"Console-Rights: {what} password of {base} not removed: {error}")
        return EXIT_ERROR
    out(f"{what} password of {base} removed" + (" (Telnet access now off)" if target == TARGET_TELNET else ''))
    for note in notes:
        out(f"Warning: {note}")
    logger.info(f"Console-Rights: {what} password of {base} removed (console)")
    return EXIT_OK


# ---------------------------------------------------------------- --telnet-mode

def set_telnet_mode(call: str, mode: str, user_db=None, notes=None, dry_run=False, ok_to_open=None) -> str:
    """ Telnet access mode of the base call: off / call / password ('password' needs a stored password).
        '' = ok (dry_run: nothing written), else an error text. notes: what the console should say.
        ok_to_open(question) -> bool: asked before an opening (call; password from off), refused -> nothing """
    from ax25.ax25_ports.telnet.telnet_auth import TN_ACCESS_CALL, TN_ACCESS_MODES, TN_ACCESS_OFF, TN_ACCESS_PASSWORD
    mode = str(mode or '').strip().lower()
    if mode not in TN_ACCESS_MODES:
        return f"unknown Telnet mode '{mode}' ({'/'.join(TN_ACCESS_MODES)})"
    user_db = _user_db(user_db)
    call, error = _checked_call(call, user_db)
    if error:
        return error
    base = call.split('-')[0]
    rights = _rights_manager(user_db)
    old = rights.get_telnet_state(base)
    if mode == TN_ACCESS_PASSWORD and not old.get('pw_set'):
        return f'{base} has no Telnet password: set one first (--set-password {base} --for telnet)'
    if notes is not None:
        if old.get('mode') == mode:
            notes.append(f'Telnet mode of {base} is {mode} already')
        if mode == TN_ACCESS_CALL:
            notes.append('mode call: a Telnet login with this call needs no password')
    if dry_run or old.get('mode') == mode:
        return ''
    opens = mode == TN_ACCESS_CALL or (mode == TN_ACCESS_PASSWORD and old.get('mode') == TN_ACCESS_OFF)
    if opens and not (ok_to_open or (lambda _q: False))(f"Open the Telnet access of {base} (mode {mode})?"):
        return NOT_CONFIRMED
    error = _write(user_db, lambda: rights.set_telnet_access(base, mode) or '')
    if not error:
        _audit('tn_mode_set', base, notes, service='rights', mode=mode, old=old.get('mode'))
    return error


def run_telnet_mode(call: str, mode: str, dry_run=False, yes=False, out=print, stdin=None, ask=input) -> int:
    notes = []
    error = set_telnet_mode(call, mode, notes=notes, dry_run=dry_run,
                            ok_to_open=lambda q: confirm(q, yes, out, stdin, ask))
    base = _clean_call(call).split('-')[0]
    if error:
        out(f"Telnet mode not set: {error}")
        logger.error(f"Console-Rights: Telnet mode of {base} not set: {error}")
        return EXIT_ERROR
    out(f"{'Would set' if dry_run else 'Set'} Telnet mode of {base}: {str(mode).lower()}"
        + (" (dry run, nothing written)" if dry_run else ''))
    for note in notes:
        out(f"Note: {note}")
    if not dry_run:
        logger.info(f"Console-Rights: Telnet mode of {base}: {str(mode).lower()} (console)")
    return EXIT_OK


# ---------------------------------------------------------------- --block

def _own_calls() -> set:
    try:
        from cfg.popt_config import POPT_CFG
        return {str(c).upper().split('-')[0] for c in POPT_CFG.get_stat_CFG_keys()}
    except Exception:       # noqa: no config, no own calls to protect
        return set()


def set_block(call: str, on: bool, user_db=None, notes=None, dry_run=False, own_calls=None, ok_to_open=None) -> str:
    """ Blocked flag ('no remote access') of exactly this call, as in the rights tab (an SSID entry apart from its
        base call; the base call's flag blocks all its SSIDs). Never an own call (the sysop would lock himself out
        of PRP and web, like the rights block list A23). '' = ok, else an error text. """
    on = bool(on)
    user_db = _user_db(user_db)
    call, error = _checked_call(call, user_db)
    if error:
        return error
    own = _own_calls() if own_calls is None else {str(c).upper().split('-')[0] for c in own_calls}
    if on and call.split('-')[0] in own:
        return f'{call} is an own call: blocking it would lock the sysop out'
    entry = _stored_entry(user_db, call)
    old = bool(getattr(entry, 'blocked', False)) if entry is not None else False
    if notes is not None and old == on:
        notes.append(f"{call} is {'blocked' if on else 'not blocked'} already")
    if not dry_run and old != on and not on and \
            not (ok_to_open or (lambda _q: False))(f"Unblock {call} (remote access again)?"):
        return NOT_CONFIRMED
    if not dry_run and old != on:
        def change():
            ent = user_db.get_entry(call, add_new=True, with_ssid=True)
            if ent is None or _stored_entry(user_db, call) is not ent:
                return f'{call}: no user DB entry (held call?)'
            ent.blocked = on
            return ''
        error = _write(user_db, change)
        if error:
            return error
        _audit('call_block_set', call, notes, service='rights', blocked=on, old=old)
    if not on and notes is not None:
        try:
            from UserDB.rights_manager import blocked_reason
            reason = blocked_reason(call, user_db)
        except Exception:   # noqa: only a hint
            reason = ''
        if reason == 'block_list':
            notes.append(f'{call} stays blocked by the rights block list (level editor)')
        elif reason and call != call.split('-')[0]:
            notes.append(f'{call} stays blocked by its base call {call.split("-")[0]}')
    return ''


def run_block(call: str, on_off: str, dry_run=False, yes=False, out=print, stdin=None, ask=input) -> int:
    on_off = str(on_off or '').strip().lower()
    if on_off not in ON_OFF:
        out("--block CALL on|off")
        return EXIT_ERROR
    notes = []
    error = set_block(call, ON_OFF[on_off], notes=notes, dry_run=dry_run,
                      ok_to_open=lambda q: confirm(q, yes, out, stdin, ask))
    call = _clean_call(call)
    if error:
        out(f"Block not changed: {error}")
        logger.error(f"Console-Rights: block of {call} not changed: {error}")
        return EXIT_ERROR
    what = 'blocked (no remote access)' if ON_OFF[on_off] else 'not blocked'
    out(f"{'Would set' if dry_run else 'Set'} {call}: {what}" + (" (dry run, nothing written)" if dry_run else ''))
    for note in notes:
        out(f"Note: {note}")
    if not dry_run:
        logger.info(f"Console-Rights: {call} {what} (console)")
    return EXIT_OK


# ---------------------------------------------------------------- --remote-lock

def run_remote_lock(on_off: str, dry_run=False, yes=False, out=print, stdin=None, ask=input) -> int:
    """ Remote control for all connections locked / unlocked (the GUI switch of the group 'Dienste') """
    on_off = str(on_off or '').strip().lower()
    if on_off not in ON_OFF:
        out("--remote-lock on|off")
        return EXIT_ERROR
    on = ON_OFF[on_off]
    from core.security import remote_lock
    state = remote_lock.lock_state()
    if state.get('error') and state.get('locked'):
        out(f"Note: the stored lock could not be read ({state['error']}) - it counts as locked")
    if dry_run:
        out(f"Remote control is {'locked' if state.get('locked') else 'unlocked'}; would set it "
            f"{'locked' if on else 'unlocked'} (dry run, nothing written)")
        return EXIT_OK
    if bool(state.get('locked')) == on and not state.get('error'):
        out(f"Remote control is {'locked' if on else 'unlocked'} already")
        return EXIT_OK
    if not on and not confirm("Unlock remote control for all connections (SYS/PRP login again)?", yes, out, stdin,
                              ask):
        out(f"Remote lock not changed: {NOT_CONFIRMED}")
        return EXIT_ERROR
    if not remote_lock.set_remote_locked(on, by='console'):
        out("Remote lock NOT stored (see log) - after the start the old state applies")
        return EXIT_ERROR
    notes = []
    _audit('remote_lock_on' if on else 'remote_lock_off', 'console', notes, service='security')
    out(f"Remote control for all connections {'LOCKED' if on else 'unlocked'}")
    for note in notes:
        out(f"Warning: {note}")
    return EXIT_OK
