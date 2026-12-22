"""
Sysop accounts of System-Web (SYS-Web stage A, user decision 22.12.: SYS-Web yes, F5 read only on loopback).

The login runs through the same WebAuth as BBS-Web (hash slots, backoff per call and per IP, dummy work for
every failure, login_fail to the security system). Only the account source differs:

* the sysop role is gui_role of the base call's UserDB entry (UserDB.rights_manager.GUI_ROLES, L20), and
  only while the entry has its own secret gui_pw_hash;
* the password is checked against gui_pw_hash, never web_pw_hash, telnet or PRP passwords - a BBS account
  is never sysop (user decision H6);
* a blocked station never logs in (fail closed, B-0318: any error -> no access, one throttled log line).

Nothing here writes to the user DB.
"""
from web.auth import STATE_FULL, STATE_OFF, Account, UserDBAccounts, _fail, base_call

try:
    from UserDB.rights_manager import GUI_ROLES
except ImportError:                     # pragma: no cover - the UserDB module is part of PoPT
    GUI_ROLES = ('admin', 'operator', 'viewer')


class SysAccounts:
    """ lookup(call) -> Account | None for WebAuth. Account.role = gui role, Account.pw_hash = gui_pw_hash. """

    def __init__(self, user_db=None, global_rights=None):
        self._web = UserDBAccounts(user_db, global_rights)

    def lookup(self, call: str):
        call = base_call(call)
        if not call:
            return None
        try:
            entry = self._web._db().get_entry(call, add_new=False)
        except Exception as ex:
            _fail('user DB read (sys)', ex)
            return None
        if not entry:
            return None
        try:
            role = str(getattr(entry, 'gui_role', '') or '')
            pw_hash = getattr(entry, 'gui_pw_hash', None) or ''
        except Exception as ex:
            _fail('user DB read (sys)', ex)
            return None
        if role not in GUI_ROLES or not isinstance(pw_hash, str) or not pw_hash:
            return Account(call, state=STATE_OFF)           # no sysop: can_login False, same work as unknown
        return Account(call, pw_hash=pw_hash, state=STATE_FULL, blocked=self._web.is_blocked(call, entry),
                       role=role)
