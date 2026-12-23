"""
BBS-Web accounts for the local sysop (gap audit R42 A3/A4, KOORDINATION>WEB-15): Tk-free functions for the
settings tab Web > BBS-Web > Accounts. Before this, accounts could only be approved by WEBUSER after SYS on an
own connection, and with 'registration by radio' off there was no way to set one up at all.

The running BBS web's Registrations are used when there is one (its notify sends the PN to the owner, its
on_change ends the web sessions at once); without a running BBS web a local one on the user DB does the same
work, audited through the security system all the same. Local only: no CLI, remote or web path calls this
module (WEBUSER keeps its own way through register.get_active()).

Every function may take a moment (PBKDF2 for create): the GUI calls them in a worker thread.
"""
import threading

from web import register
from web.auth import STATE_FULL, STATE_LIMITED, STATE_OFF, UserDBAccounts

BY = 'local'                    # audit: who (the sysop at this computer)
STATES = (STATE_FULL, STATE_LIMITED, STATE_OFF)

_local = None
_local_lock = threading.Lock()


def _registrations():
    """ The running BBS web's registrations, else one on the user DB (built once) """
    active = register.get_active()
    if active is not None:
        return active
    global _local
    with _local_lock:
        if _local is None:
            from web.security_hook import WebSecurity
            _local = register.Registrations(UserDBAccounts(), WebSecurity('bbs'))
        return _local


def overview() -> dict:
    """ {'accounts': [{'call', 'state', 'pw_set', 'blocked'}], 'open': [{'call', 'minutes', 'ip'}],
         'running': bool} - never a hash or a code """
    reg = _registrations()
    accounts = reg.accounts.list_accounts() if hasattr(reg.accounts, 'list_accounts') else []
    return {'accounts': accounts, 'open': reg.list_open(), 'running': register.get_active() is not None}


def set_state(call: str, state: str) -> bool:
    """ approve (full), limit, switch off an existing account """
    if state not in STATES:
        return False
    return _registrations().sysop_set_state(call, state, by=BY)


def reset(call: str) -> bool:
    """ password and account removed; the owner sets it up again (radio code or the sysop) """
    return _registrations().sysop_reset(call, by=BY)


def create(call: str, password: str, state: str = STATE_FULL) -> str:
    """ sets up an account or a new password: '' or an error key (register.Registrations.sysop_create) """
    return _registrations().sysop_create(call, password, state, by=BY)


def cancel_open(call: str) -> bool:
    """ drops the open radio registrations of a call """
    return _registrations().cancel(call)
