"""
Access passwords without GUI (Headless S0c).

    python3 PoPT.py --set-password MD2XYZ --for prp       # PRP-Admin login of station MD2XYZ
    python3 PoPT.py --set-password MD2XYZ --for telnet    # Telnet port login (access mode 'password')

The password is read from the terminal without echo (getpass), twice. With
--password-stdin it is read from the first line of stdin (scripts, no echo, not in
the process list). Never from the command line or the environment.

Storage goes through the existing UserDB functions (UserDB/rights_manager.py), the
same ones the GUI uses: Telnet as PBKDF2 hash (telnet_auth.py), PRP through
rights_manager.set_prp_password() once DEV-PRP adds it (N43 f, hashed), until then
set_auth_password() (plain text in the UserDB, like the GUI today).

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
TARGET_TELNET = 'telnet'
TARGETS       = (TARGET_PRP, TARGET_TELNET)

PRP_MIN_LEN   = 8           # the PRP login can be attacked offline over the air: long passwords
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


def set_password(call: str, target: str, password: str, user_db=None) -> str:
    """ Stores the password for call. '' = ok, else an error text """
    call = _clean_call(call)
    if not validate_ax25Call(call):
        return f"invalid call '{call}'"
    if target not in TARGETS:
        return f"unknown target '{target}' (prp or telnet)"
    if user_db is None:
        from UserDB.UserDBmain import USER_DB
        user_db = USER_DB
    if getattr(user_db, '_save_blocked', False):
        return 'the user DB could not be read at start, it is not overwritten (see log)'
    rights = _rights_manager(user_db)
    base_call = call.split('-')[0]
    set_prp = getattr(rights, 'set_prp_password', None) if target == TARGET_PRP else None
    if set_prp is None:
        # DEV-PRP set_prp_password() has its own rules (min. 8, prp/prp_password.py); else ours
        error = check_password(target, password)
        if error:
            return error
    error = check_writable(os.path.dirname(CFG_user_db_json) or '.')
    if error:
        return error
    watch = FileWatch([CFG_user_db_json])
    error = _store(rights, target, base_call, password, set_prp)
    if not error and watch.not_written():
        error = f'{CFG_user_db_json} not written (see log)'
    return error


def _store(rights, target, base_call, password, set_prp) -> str:
    if target == TARGET_TELNET:
        from ax25.ax25_ports.telnet.telnet_auth import TN_ACCESS_PASSWORD
        error = rights.set_telnet_access(base_call, TN_ACCESS_PASSWORD, password)
        return f'telnet: {error}' if error else ''
    if set_prp is not None:
        # DEV-PRP N43 f: hashed PRP password, own rules; returns '' or an error text
        error = set_prp(base_call, password)
        return f'prp: {error}' if error else ''
    rights.set_auth_password(base_call, password)
    return ''


def run_set_password(call: str, target: str, from_stdin=False, out=print, **read_kw) -> int:
    target = str(target or TARGET_PRP).lower()
    password = read_password(from_stdin=from_stdin, out=out, **read_kw)
    if password is None:
        out("Password not set")
        return EXIT_ERROR
    error = set_password(call, target, password)
    if error:
        out(f"Password not set: {error}")
        logger.error(f"Console-Access: {target} password for {_clean_call(call)} not set: {error}")
        return EXIT_ERROR
    out(f"{target} password for {_clean_call(call).split('-')[0]} set")
    logger.info(f"Console-Access: {target} password for {_clean_call(call).split('-')[0]} set (console)")
    return EXIT_OK
