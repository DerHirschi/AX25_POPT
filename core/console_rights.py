"""
Revoke access and lock remote control without GUI (DEV-Rechte, rights gap check R42 L-R1/L-R3, KOORDINATION 22.12.).

    python3 PoPT.py --set-password MD2XYZ --for prp --clear [--yes]       # remove the PRP login password
    python3 PoPT.py --set-password MD2XYZ --for telnet --clear [--yes]    # remove the Telnet password (mode -> off)
    python3 PoPT.py --telnet-mode MD2XYZ off|call|password [--dry-run]  # Telnet access mode of the base call
    python3 PoPT.py --block MD2XYZ on|off [--dry-run]                   # blocked flag of exactly this call
    python3 PoPT.py --remote-lock on|off [--dry-run]                    # remote control locked for all connections
    python3 PoPT.py --set-rights MD2XYZ --no-login A,B --with-login C [--dry-run] [--yes]  # own rights (L-R2)
    python3 PoPT.py --default-level LEVEL [--dry-run] [--yes]            # level of stations without own rights (L-R4)
    python3 PoPT.py --rights-block CALL[,CALL] add|remove [--dry-run] [--yes]   # rights block list (L-R4)

R43 (KOORDINATION 22.12.): --set-rights, a higher --default-level and --rights-block remove open access as well
and ask like the openings above. Lists are checked against the registry (rights_manager.custom_rights_items).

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
from core.console_access import (EXIT_ERROR, EXIT_OK, TARGET_PRP, TARGET_SYS, TARGET_TELNET, _audit, _clean_call,
                                 _rights_manager, _save_now)
from core.console_files import FileWatch, check_writable
from fnc.ax25_fnc import validate_ax25Call

ON_OFF = {'on': True, 'off': False}
CLEAR_TARGETS = (TARGET_PRP, TARGET_SYS, TARGET_TELNET)       # N169: sys apart from prp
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

def _same_as_sys(rights, base: str) -> bool:
    """ R68: PRP and SYS password of base are the same one (the N169 migration leaves them so); False if unknown """
    check = getattr(rights, 'prp_same_as_sys', None)
    try:
        return bool(check(base)) if callable(check) else False
    except Exception:       # noqa: BLE001 - only the note; the removal goes on
        return False


def _note_other(rights, base: str, other: str, same: bool, notes):
    """ R68 (SECURITY>KOORDINATION-405 S6): removing one of the two N169 passwords leaves the other - say so; when
    both were the same password (migrated), name the command that removes the other one too """
    if notes is None:
        return
    has = rights.has_sys_login_password if other == TARGET_SYS else rights.has_prp_password
    if not has(base):
        return
    what = 'SYS' if other == TARGET_SYS else 'PRP'
    text = f'the {what} password of {base} is still set'
    if same:
        text += (f' - it was the same password (N169 migration); remove it too with '
                 f'--set-password {base} --for {other} --clear')
    notes.append(text)


def clear_password(call: str, target: str, user_db=None, notes=None) -> str:
    """ Removes the PRP, SYS (N169) or Telnet password of the base call (Telnet: mode 'password' -> 'off').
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
        if not rights.has_prp_password(base):         # U7: an SSID entry's counts too
            return f'{base} has no PRP password'
        same = _same_as_sys(rights, base)
        error = _write(user_db, lambda: rights.clear_prp_password(base, by='console') or '')
        if not error:
            _audit('prp_pw_removed', base, notes, service='rights')
            _note_other(rights, base, TARGET_SYS, same, notes)
        return error
    if target == TARGET_SYS:
        if not rights.has_sys_login_password(base):
            return f'{base} has no SYS password'
        same = _same_as_sys(rights, base)
        error = _write(user_db, lambda: rights.clear_sys_login_password(base, by='console') or '')
        if not error:
            _audit('sys_pw_removed', base, notes, service='rights')
            _note_other(rights, base, TARGET_PRP, same, notes)
        return error
    state = rights.get_telnet_state(base)
    if entry is None or not state.get('pw_set'):
        return f'{base} has no Telnet password'
    error = _write(user_db, lambda: rights.clear_telnet_password(base) or '')
    if not error:
        _audit('tn_pw_removed', base, notes, service='rights', mode=rights.get_telnet_state(base).get('mode'))
    return error


def run_clear_password(call: str, target: str, yes=False, out=print, stdin=None, ask=input) -> int:
    """ --set-password CALL --for prp|sys|telnet --clear: only with --yes or a 'y' at the terminal (like --for web) """
    target = str(target or '').lower()
    base = _clean_call(call).split('-')[0]
    what = {TARGET_PRP: 'PRP', TARGET_SYS: 'SYS'}.get(target, 'Telnet')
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

def _own_calls():
    """ the base calls of the own stations; None when the station config cannot be read (E12.58 follow-up: the
        callers refuse a block then - fail closed, one rule with rights_manager.own_station_call) """
    try:
        from cfg.popt_config import POPT_CFG
        return {str(c).upper().split('-')[0] for c in POPT_CFG.get_stat_CFG_keys()}
    except Exception as ex:     # noqa: BLE001 - refused by the callers, see above
        logger.warning(f"Console-Rights: own calls not known ({type(ex).__name__}), block refused")
        return None


def set_block(call: str, on: bool, user_db=None, notes=None, dry_run=False, own_calls=None, ok_to_open=None) -> str:
    """ Blocked flag ('no remote access') of exactly this call, as in the rights tab (an SSID entry apart from its
        base call; the base call's flag blocks all its SSIDs). Never an own call (the sysop would lock himself out
        of PRP and web, like the rights block list A23). '' = ok, else an error text. """
    on = bool(on)
    user_db = _user_db(user_db)
    call, error = _checked_call(call, user_db)
    if error:
        return error
    if on and own_calls is None:
        from UserDB.rights_manager import own_station_call
        if own_station_call(call):          # also an unreadable station config (fail closed)
            return f'{call} is an own call: blocking it would lock the sysop out'
    elif on and call.split('-')[0] in {str(c).upper().split('-')[0] for c in own_calls}:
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
    """ Remote control for all connections locked / unlocked (like the switch 'Remote zu' in the main window,
        side bar > Global > Betrieb) """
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


# ---------------------------------------------------------------- --set-rights (L-R2)

def _split_items(text) -> list:
    """ 'A,B C' -> ['A', 'B', 'C']; None, '' and '-' -> [] (no right in this list) """
    if text is None or str(text).strip() in ('', '-'):
        return []
    return [item for item in str(text).replace(';', ',').replace(' ', ',').split(',') if item.strip()]


def run_set_rights(call: str, no_login=None, with_login=None, dry_run=False, yes=False, out=print, stdin=None,
                   ask=input, user_db=None) -> int:
    """ Own rights of exactly this call, as 'Custom' in the rights tab; replaces what the call had (level or
    custom). A right given that the call did not have before asks first (or --yes). """
    from cfg.popt_config import POPT_CFG
    from UserDB import rights_manager as rm
    if no_login is None and with_login is None:
        out("--set-rights needs --no-login and/or --with-login (comma list, '-' for none)")
        return EXIT_ERROR
    wo, bad_wo = rm.normalize_custom_items(_split_items(no_login))
    w, bad_w = rm.normalize_custom_items(_split_items(with_login))
    if bad_wo or bad_w:
        out(f"Rights not set: unknown right(s) {', '.join(bad_wo + bad_w)} (see the rights tab)")
        return EXIT_ERROR
    both = sorted(set(wo) & set(w))
    if both:
        out(f"Rights not set: {', '.join(both)} in both lists (without login counts with login too)")
        return EXIT_ERROR
    user_db = _user_db(user_db)
    call, error = _checked_call(call, user_db)
    if error:
        out(f"Rights not set: {error}")
        return EXIT_ERROR
    entry = _stored_entry(user_db, call)
    old = rm._explicit_rights(entry) if entry is not None else None
    if old is None:
        level, custom = rm.inherited_rights(user_db, call)
        old = custom if custom is not None else level
    new = {'no_login': sorted(wo), 'with_login': sorted(w)}
    levels = POPT_CFG.right_level_tab
    opened = rm.rights_opened(old, new, levels)
    old_name = 'custom' if isinstance(old, dict) else old
    out(f"{call}: {old_name} -> custom: without login {', '.join(new['no_login']) or '-'};"
        f" with login {', '.join(new['with_login']) or '-'}")
    if opened:
        out(f"Gives {call} new: {', '.join(opened)}")
    from core.rights.legacy import no_login_warn_rights
    warn = no_login_warn_rights(new['no_login'])     # F-RM1: like the question of the rights tab
    if warn:
        out(f"Note: {', '.join(warn)} without login - anyone using this call may change things")
    if dry_run:
        out("(dry run, nothing written)")
        return EXIT_OK
    if opened and not confirm(f"Give {call} these rights?", yes, out, stdin, ask):
        out(f"Rights not set: {NOT_CONFIRMED}")
        return EXIT_ERROR
    notes = []

    def change():
        key = rm.set_custom_rights(call, new['no_login'], new['with_login'], user_db=user_db, by='console')
        return {'rights_err_call': f'{call}: no user DB entry (held call?)'}.get(key, key)
    error = _write(user_db, change)
    if error:
        out(f"Rights not set: {error}")
        logger.error(f"Console-Rights: custom rights of {call} not set: {error}")
        return EXIT_ERROR
    # detail values are text of at most 200 characters (audit_file): the lists comma separated, counts apart
    _audit('custom_set', call, notes, service='rights', no_login=','.join(new['no_login']),
           with_login=','.join(new['with_login']), n_no_login=len(new['no_login']),
           n_with_login=len(new['with_login']), old=old_name)
    out(f"Set own rights of {call}")
    for note in notes:
        out(f"Warning: {note}")
    logger.info(f"Console-Rights: custom rights of {call} set (console)")
    return EXIT_OK


# ---------------------------------------------------------------- global rights (L-R4)

SAVE_WAIT_S = 10


def _store_global_rights(cfg, new_glb: dict) -> str:
    """ glb_rights into the main config at once, checked; '' = on disk """
    from cfg.constant import CFG_data_path, CFG_MAIN_data_file
    error = check_writable()
    if error:
        return error
    main_file = CFG_data_path + CFG_MAIN_data_file
    watch = FileWatch([main_file], cfg)       # the same bytes already: done (S4, KOORDINATION>CORE-249)
    cfg.set_global_rights(new_glb)
    cfg.save_MAIN_CFG_to_file()
    if not cfg.flush_saves(SAVE_WAIT_S) or watch.not_written():
        return f'{main_file} not written (see log)'
    return ''


def run_default_level(level: str, dry_run=False, yes=False, out=print, stdin=None, ask=input, cfg=None) -> int:
    """ Level of every station without own rights (glb_rights['default_level']); a level that gives more asks """
    from UserDB import rights_manager as rm
    if cfg is None:
        from cfg.popt_config import POPT_CFG as cfg
    level = str(level or '').strip()
    levels = rm.known_rights_levels()
    if level not in levels:
        out(f"Default level not set: unknown level '{level}' ({', '.join(levels)})")
        return EXIT_ERROR
    glb = dict(cfg.global_rights)
    old = str(glb.get('default_level', 'basic') or 'basic')
    if old == level:
        out(f"Default level is {level} already")
        return EXIT_OK
    opened = rm.rights_opened(old, level, cfg.right_level_tab)
    out(f"Default level: {old} -> {level}")
    if opened:
        out(f"Gives every station without own rights new: {', '.join(opened[:12])}"
            + (f" and {len(opened) - 12} more" if len(opened) > 12 else ''))
    if dry_run:
        out("(dry run, nothing written)")
        return EXIT_OK
    if opened and not confirm(f"Raise the default level to {level}?", yes, out, stdin, ask):
        out(f"Default level not set: {NOT_CONFIRMED}")
        return EXIT_ERROR
    glb['default_level'] = level
    error = _store_global_rights(cfg, glb)
    if error:
        out(f"Default level not set: {error}")
        return EXIT_ERROR
    notes = []
    _audit('default_level_set', 'console', notes, service='rights', level=level, old=old)
    out(f"Set default level: {level}")
    for note in notes:
        out(f"Warning: {note}")
    logger.info(f"Console-Rights: default level {old} -> {level} (console)")
    return EXIT_OK


ADD_REMOVE = ('add', 'remove')


def run_rights_block(calls: str, action: str, dry_run=False, yes=False, out=print, stdin=None, ask=input,
                     cfg=None) -> int:
    """ Rights block list (glb_rights['block_list'], A23): add never takes an own call; remove asks """
    from gui import rights_block_list as rbl
    if cfg is None:
        from cfg.popt_config import POPT_CFG as cfg
    action = str(action or '').strip().lower()
    if action not in ADD_REMOVE:
        out("--rights-block CALL[,CALL] add|remove")
        return EXIT_ERROR
    own_calls = _own_calls() if action == 'add' else ()
    if own_calls is None:
        out("Block list not changed: the own calls are not known (station config not readable)")
        return EXIT_ERROR
    given, invalid, own = rbl.parse(calls, own_calls)
    if invalid:
        out(f"Block list not changed: invalid call(s) {', '.join(invalid)}")
        return EXIT_ERROR
    if own:
        out(f"Block list not changed: {', '.join(own)} is an own call - blocking it would lock the sysop out")
        return EXIT_ERROR
    if not given:
        out("--rights-block needs at least one call")
        return EXIT_ERROR
    glb = dict(cfg.global_rights)
    old = [str(c).upper() for c in (glb.get('block_list') or [])]
    if action == 'add':
        new = old + [c for c in given if c not in old]
    else:
        new = [c for c in old if c not in given]
        missing = [c for c in given if c not in old]
        if missing:
            out(f"Note: {', '.join(missing)} not in the block list")
    added, removed = rbl.diff(old, new)
    if not added and not removed:
        out(f"Block list unchanged: {rbl.as_text(old) or '-'}")
        return EXIT_OK
    out(f"Block list: {rbl.as_text(old) or '-'} -> {rbl.as_text(new) or '-'}")
    if dry_run:
        out("(dry run, nothing written)")
        return EXIT_OK
    if removed and not confirm(f"Remove {', '.join(removed)} from the block list (remote access again)?", yes,
                               out, stdin, ask):
        out(f"Block list not changed: {NOT_CONFIRMED}")
        return EXIT_ERROR
    glb['block_list'] = new
    error = _store_global_rights(cfg, glb)
    if error:
        out(f"Block list not changed: {error}")
        return EXIT_ERROR
    notes = []
    _audit('block_list_set', 'console', notes, service='rights', added=','.join(added), removed=','.join(removed))
    out(f"Set block list: {rbl.as_text(new) or '-'}")
    for note in notes:
        out(f"Warning: {note}")
    logger.info(f"Console-Rights: rights block list +{len(added)} -{len(removed)} (console)")
    return EXIT_OK
