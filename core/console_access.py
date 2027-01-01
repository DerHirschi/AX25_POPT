"""
Access passwords without GUI (Headless S0c).

    python3 PoPT.py --set-password MD2XYZ --for prp       # PRP-Admin login of station MD2XYZ
    python3 PoPT.py --set-password MD2XYZ --for telnet    # Telnet port login (access mode 'password')
    python3 PoPT.py --set-password MD2XYZ --for web --role admin      # System-Web login and role (A5/H2)
    python3 PoPT.py --set-password MD2XYZ --for web --clear [--yes]   # remove role and System-Web password

--for web goes the way of the user DB window (UserDB/rights_manager.set_gui_access, b31ce965): role
(admin/operator/viewer) and own password as hash. Without --role the role the call has stays; a call without
a role needs --role. Security conditions A-G (SECURITY>KOORDINATION-119): local only (this module is imported
by PoPT.py alone), password never from argv/environment/log, rules and hash only in rights_manager, --clear
only with --yes or a question at the terminal, audit line even without a running engine (audit_offline).

The password is read from the terminal without echo (getpass), twice. With
--password-stdin it is read from the first line of stdin (scripts, no echo, not in
the process list). Never from the command line or the environment.

Storage goes through the existing UserDB functions (UserDB/rights_manager.py), the
same ones the GUI uses: Telnet as PBKDF2 hash (telnet_auth.py), PRP through
rights_manager.set_prp_password() (N169: only H = SHA256(password), prp_pw_sha256), SYS through
rights_manager.set_sys_login_password() (clear text, auth_password; Baycom and MD5 need it).

N169 (doc/protokolle/prp.md 3.2a) separated PRP and SYS: '--for sys' sets the SYS password, '--for prp' the
PRP one; changing one never changes the other. A rights manager without the SYS setter (before N169) refuses
'sys' with a hint.

Runs instead of the start and exits; stop PoPT first (a running PoPT writes its own
UserDB back). No Tk dependency, stdlib only (Python >= 3.8).
"""
import getpass
import os
import sys
import types

from cfg.constant import CFG_user_db_json
from cfg.logger_config import logger
from core.console_files import check_writable, FileWatch
from fnc.ax25_fnc import validate_ax25Call

EXIT_OK    = 0
EXIT_ERROR = 2

TARGET_PRP    = 'prp'
TARGET_SYS    = 'sys'
TARGET_TELNET = 'telnet'
TARGET_WEB    = 'web'
TARGETS       = (TARGET_PRP, TARGET_SYS, TARGET_TELNET, TARGET_WEB)
CLI_TARGETS   = (TARGET_PRP, TARGET_SYS, TARGET_TELNET, TARGET_WEB)     # --for (N169: 'sys' apart from 'prp')
SYSWEB_ROLES  = ('admin', 'operator', 'viewer')             # = UserDB/rights_manager.GUI_ROLES (test)

# error keys of rights_manager.set_gui_access -> console text (English, like the other console messages)
SYSWEB_ERRORS = {
    'gui_err_role':   'unknown role',
    'gui_err_call':   'call not in the user DB',
    'gui_pw_short':   'System-Web password needs at least 10 characters',
    'gui_pw_short_admin': 'an admin password needs at least 12 characters',
    'gui_pw_call':    'the password must not contain the call',
}
SYS_SETTER    = 'set_sys_login_password'    # N169 (N50): (call_str, password) -> '' or error text

PRP_MIN_LEN   = 10          # = prp/prp_password.PRP_PW_MIN_LEN (C6): the PRP login can be attacked offline
PW_MAX_LEN    = 128


def _clean_call(call):
    return str(call or '').upper().replace(' ', '').strip()


def check_password(target: str, password: str) -> str:
    """ '' = ok, else an error text """
    if not password:
        return 'empty password'
    if len(password) > PW_MAX_LEN:
        return f'password longer than {PW_MAX_LEN} characters'
    if target == TARGET_PRP and len(password) < PRP_MIN_LEN:
        return f'PRP password needs at least {PRP_MIN_LEN} characters'
    if any(ord(c) < 32 for c in password):
        return 'password contains control characters'
    return ''


def read_password(from_stdin=False, stdin=None, getpass_fnc=getpass.getpass, out=print):
    """ Returns the password or None (no terminal, no match, EOF) """
    if from_stdin:
        stream = stdin or sys.stdin
        line = stream.readline()
        return line.rstrip('\r\n') if line else None
    stream = stdin or sys.stdin
    if not (hasattr(stream, 'isatty') and stream.isatty()):
        out("No terminal: give the password with --password-stdin")
        return None
    try:
        first  = getpass_fnc('New password: ')
        second = getpass_fnc('Repeat password: ')
    except (EOFError, KeyboardInterrupt):
        return None
    if first != second:
        out("Passwords do not match")
        return None
    return first


def _rights_manager(user_db):
    from UserDB.rights_manager import PRPRightsManager
    return PRPRightsManager(types.SimpleNamespace(userDB=user_db))


def _save_now(user_db):
    """ the rights_manager setters may save in the background (DEV-UserDB save_data_soon, on disk within 1 s);
        the console writes at once so FileWatch and the audit see the real result. Before, the check came
        before the background save: 'not written', rc 2 and no audit line, but the change landed at exit
        (SECURITY>CORE-19). save_data also clears the pending background save. """
    save = getattr(user_db, 'save_data', None)
    if callable(save):
        save()


def set_password(call: str, target: str, password: str, user_db=None, role=None, notes=None) -> str:
    """ Stores the password for call. '' = ok, else an error text. role: only for 'web'.
    notes: list for console notes after a success (e.g. audit not written) """
    call = _clean_call(call)
    if not validate_ax25Call(call):
        return f"invalid call '{call}'"
    if target not in TARGETS:
        return f"unknown target '{target}' ({', '.join(TARGETS)})"
    if user_db is None:
        from UserDB.UserDBmain import USER_DB
        user_db = USER_DB
    if getattr(user_db, '_save_blocked', False):
        return 'the user DB could not be read at start, it is not overwritten (see log)'
    base_call = call.split('-')[0]
    if target == TARGET_WEB:
        return _set_web(user_db, base_call, password, role, notes)
    rights = _rights_manager(user_db)
    if target == TARGET_SYS:
        setter = getattr(rights, SYS_SETTER, None)
        if setter is None:
            return 'PRP and SYS password are still one field here (before N169): use --for prp'
    elif target == TARGET_PRP:
        setter = getattr(rights, 'set_prp_password', None)
    else:
        setter = None
    if not (target == TARGET_PRP and setter is not None):
        # DEV-PRP set_prp_password() has its own rules (min. 10, prp/prp_password.py); else ours
        error = check_password(target, password)
        if error:
            return error
    error = check_writable(os.path.dirname(CFG_user_db_json) or '.')
    if error:
        return error
    watch = FileWatch([CFG_user_db_json])
    error = _store(rights, target, base_call, password, setter)
    if not error:
        _save_now(user_db)
    if not error and watch.not_written():
        error = f'{CFG_user_db_json} not written (see log)'
    if not error:
        # U7 (SECURITY>RECHTE-24): like --for web, --set-level and --clear - the call, never the password
        _audit({TARGET_PRP: 'prp_pw_set', TARGET_TELNET: 'tn_pw_set'}.get(target, target + '_pw_set'),
               base_call, notes, service='rights')
    return error


AUDIT_NOT_WRITTEN = 'audit not written, see log'


def _audit_fnc():
    """ DEV-Security's core.security.audit_file.audit_offline (006f3cd0); None before that merge """
    try:
        from core.security.audit_file import audit_offline
    except ImportError:
        return None
    return audit_offline


def _audit(action: str, call: str, notes=None, service='web_sys', **detail) -> bool:
    """ E (SECURITY>CORE-14/15): PoPT is not running, so the engine's audit (NullSecurity) drops the line that
    rights_manager writes; audit_offline appends it to the audit archive. Never raises, never a secret. False ->
    one note for the console; the change itself stays. """
    fnc = _audit_fnc()
    try:
        ok = bool(fnc(service, action, call=call, by='console', **detail)) if fnc is not None else False
    except Exception as ex:     # noqa: the audit never stops the change (like rights_manager)
        ok = False
        logger.warning(f"Console-Access: audit line not written ({type(ex).__name__})")
    if not ok:
        if fnc is None:
            logger.error(f"Console-Access: no audit archive (core.security.audit_file missing): {service}/{action}"
                         f" {call}")
        if notes is not None and AUDIT_NOT_WRITTEN not in notes:
            notes.append(AUDIT_NOT_WRITTEN)
    return ok


def _set_web(user_db, base_call, password, role, notes=None) -> str:
    """ A5: role and own System-Web password through the function of the user DB window (hash, audit) """
    from UserDB import rights_manager
    old_role = (rights_manager.get_gui_access(base_call, user_db=user_db) or {}).get('role') or ''
    if role is None:
        role = old_role
        if not role:
            return f"{base_call} has no System-Web role: give --role ({'/'.join(SYSWEB_ROLES)})"
    if role not in SYSWEB_ROLES:
        return f"unknown role '{role}' ({'/'.join(SYSWEB_ROLES)})"
    error = check_password(TARGET_WEB, password)
    if error:
        return error
    error = check_writable(os.path.dirname(CFG_user_db_json) or '.')
    if error:
        return error
    watch = FileWatch([CFG_user_db_json])
    error = rights_manager.set_gui_access(base_call, role, password, user_db=user_db, by='console')
    password = None     # noqa: F841  (B: no reference kept)
    if error:
        return f'web: {SYSWEB_ERRORS.get(error, error)}'
    _save_now(user_db)
    if watch.not_written():
        return f'{CFG_user_db_json} not written (see log)'
    if role != old_role:
        _audit('gui_role_set', base_call, notes, role=role)
    _audit('gui_pw_set', base_call, notes, role=role)
    return ''


def clear_web_access(call: str, user_db=None, notes=None) -> str:
    """ C: removes role and own System-Web password of the base call (set_gui_access with role '').
    '' = ok, else an error text """
    from UserDB import rights_manager
    call = _clean_call(call)
    if not validate_ax25Call(call):
        return f"invalid call '{call}'"
    if user_db is None:
        from UserDB.UserDBmain import USER_DB
        user_db = USER_DB
    if getattr(user_db, '_save_blocked', False):
        return 'the user DB could not be read at start, it is not overwritten (see log)'
    base_call = call.split('-')[0]
    if not (rights_manager.get_gui_access(base_call, user_db=user_db) or {}).get('role'):
        return f'{base_call} has no System-Web role'
    error = check_writable(os.path.dirname(CFG_user_db_json) or '.')
    if error:
        return error
    watch = FileWatch([CFG_user_db_json])
    error = rights_manager.set_gui_access(base_call, '', user_db=user_db, by='console')
    if error:
        return f'web: {SYSWEB_ERRORS.get(error, error)}'
    _save_now(user_db)
    if watch.not_written():
        return f'{CFG_user_db_json} not written (see log)'
    _audit('gui_role_set', base_call, notes, role='-')
    _audit('gui_pw_removed', base_call, notes, role='-')
    return ''


LEVEL_ERRORS = {        # error keys of rights_manager.set_rights_level (DEV-UserDB 2fcb6e75)
    'rights_err_call':  'no valid call (or a held call)',
    'rights_err_level': 'unknown level',
}


def _old_level(user_db, call: str) -> str:
    """ the level before the change, for the audit (SECURITY>CORE-18): name, 'custom' or '-' (like
        rights_manager.set_rights_level) """
    stored = getattr(user_db, 'db', None)
    entry = stored.get(call) if isinstance(stored, dict) else None
    old = getattr(entry, 'rights', None)
    if isinstance(old, str) and old:
        return old
    return 'custom' if isinstance(old, dict) and old else '-'


def set_level(call: str, level: str, user_db=None, notes=None) -> str:
    """ H3: rights level of exactly this call (an SSID entry overrides its base call, as in the rights tab)
        through rights_manager.set_rights_level (DEV-UserDB 2fcb6e75, the setter of the rights tab) with
        by='console'; audit 'rights'/'level_set' via audit_offline (the engine is NullSecurity here). Only levels
        known_rights_levels() names (whitelist). '' = ok, else an error text """
    from UserDB import rights_manager
    setter = getattr(rights_manager, 'set_rights_level', None)
    known = getattr(rights_manager, 'known_rights_levels', None)
    if not callable(setter) or not callable(known):
        return '--set-level is not available in this build (user DB without set_rights_level)'
    call = _clean_call(call)
    if not validate_ax25Call(call):
        return f"invalid call '{call}'"
    if user_db is None:
        from UserDB.UserDBmain import USER_DB
        user_db = USER_DB
    if getattr(user_db, '_save_blocked', False):
        return 'the user DB could not be read at start, it is not overwritten (see log)'
    levels = tuple(known())
    level = str(level or '').strip()
    if level not in levels:
        return f"unknown level '{level}' ({'/'.join(levels)})"
    error = check_writable(os.path.dirname(CFG_user_db_json) or '.')
    if error:
        return error
    watch = FileWatch([CFG_user_db_json])
    old = _old_level(user_db, call)
    error = setter(call, level, user_db=user_db, by='console')
    if error:
        return f'level: {LEVEL_ERRORS.get(error, error)}'
    _save_now(user_db)
    if watch.not_written():
        return f'{CFG_user_db_json} not written (see log)'
    _audit('level_set', call, notes, service='rights', level=level, old=old)
    return ''


def run_set_level(call: str, level: str, out=print) -> int:
    notes = []
    error = set_level(call, level, notes=notes)
    base = _clean_call(call)
    if error:
        out(f"Level not set: {error}")
        logger.error(f"Console-Access: rights level of {base} not set: {error}")
        return EXIT_ERROR
    out(f"Rights level of {base}: {level}")
    logger.info(f"Console-Access: rights level of {base}: {level} (console)")
    for note in notes:
        out(f"Warning: {note}")
    return EXIT_OK


def run_clear_web(call: str, yes=False, out=print, stdin=None, ask=input) -> int:
    """ --set-password CALL --for web --clear: only with --yes or a 'y' at the terminal (C) """
    base = _clean_call(call).split('-')[0]
    if not yes:
        stream = stdin or sys.stdin
        if not (hasattr(stream, 'isatty') and stream.isatty()):
            out("--clear without a terminal needs --yes")
            return EXIT_ERROR
        try:
            answer = ask(f"Remove the System-Web role and password of {base}? [y/N] ")
        except (EOFError, KeyboardInterrupt):
            answer = ''
        if str(answer).strip().lower() not in ('y', 'yes', 'j', 'ja'):
            out("Nothing changed")
            return EXIT_ERROR
    notes = []
    error = clear_web_access(call, notes=notes)
    if error:
        out(f"Not removed: {error}")
        logger.error(f"Console-Access: System-Web access of {base} not removed: {error}")
        return EXIT_ERROR
    out(f"System-Web role and password of {base} removed")
    for note in notes:
        out(f"Warning: {note}")
    logger.info(f"Console-Access: System-Web access of {base} removed (console)")
    return EXIT_OK


def _store(rights, target, base_call, password, setter) -> str:
    if target == TARGET_TELNET:
        from ax25.ax25_ports.telnet.telnet_auth import TN_ACCESS_PASSWORD
        error = rights.set_telnet_access(base_call, TN_ACCESS_PASSWORD, password)
        return f'telnet: {error}' if error else ''
    if setter is not None:
        # DEV-PRP: N43 f hashed PRP password / N50 SYS password, own rules; returns '' or an error text
        error = setter(base_call, password)
        return f'{target}: {error}' if error else ''
    rights.set_auth_password(base_call, password)
    return ''


def run_set_password(call: str, target: str, from_stdin=False, out=print, role=None, **read_kw) -> int:
    target = str(target or TARGET_PRP).lower()
    if role is not None and target != TARGET_WEB:
        out("--role only goes with --for web")
        return EXIT_ERROR
    password = read_password(from_stdin=from_stdin, out=out, **read_kw)
    if password is None:
        out("Password not set")
        return EXIT_ERROR
    notes = []
    error = set_password(call, target, password, role=role, notes=notes)
    if not error and target == TARGET_SYS:
        from prp.prp_password import sys_password_warning
        warn = sys_password_warning(password)       # C6: set, but a short BayCom secret is guessable
        if warn:
            notes.append(warn)
    password = None     # noqa: F841  (B: no reference kept)
    if error:
        out(f"Password not set: {error}")
        logger.error(f"Console-Access: {target} password for {_clean_call(call)} not set: {error}")
        return EXIT_ERROR
    out(f"{target} password for {_clean_call(call).split('-')[0]} set")
    if target == TARGET_PRP:
        # N169: PRP only, stored as a hash; the SYS password is apart
        out("Note: PRP only - the SYS login password of the CLI is set with --for sys")
    for note in notes:
        out(f"Warning: {note}")
    logger.info(f"Console-Access: {target} password for {_clean_call(call).split('-')[0]} set (console)")
    return EXIT_OK
