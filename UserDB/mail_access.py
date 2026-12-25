"""
Mail access of a user (POP3 now, NNTP/SMTP later): spec doc/protokolle/bbs_pop3.md 6.8, 6.9, 6.16
(KOORDINATION>USERDB-68). Tk-free.

User-DB fields of the base call (local only: never in export, sync or WP; UserDBmain.LOCAL_ONLY_FIELDS):
  mail_access  bool, default False   - an old DB without the field: no mail access for anybody
  mail_pw      str,  default ''      - only a PBKDF2 hash in the format of telnet_auth.hash_password
  mail_pw_set  str,  default ''      - date the password was set

A revocation (access off, password replaced or removed) is saved at once (rights_manager._save_change revoke)
and then reported to every listener of on_revoked(fn) - fn(call) - so the mail servers (in the core) end the
running sessions of that call. A block (User-DB flag or global block list) is no change of the mail fields: whoever
sets it calls notify_blocked(call) after saving it, which reports it to the same listeners. Not a UI event: no window needs it. Every change is audited (service 'pop3', 6.8) without any value.
"""
import logging
import threading

from cfg.log_helpers import log_throttled
from cfg.logger_config import logger

MAIL_PW_MIN = 8
MAIL_PW_MAX = 64
_listeners = []         # fn(call): the mail servers (POP3, later NNTP/SMTP)
_listeners_lock = threading.Lock()


def on_revoked(fn):
    """ fn(call) after each revocation (saved already), in the thread of the change - keep it short (set a flag
        of the sessions); returns fn, for remove_revoked """
    with _listeners_lock:
        if fn not in _listeners:
            _listeners.append(fn)
    return fn


def remove_revoked(fn):
    with _listeners_lock:
        if fn in _listeners:
            _listeners.remove(fn)


def _base(call) -> str:
    return str(call or '').strip().upper().split('-')[0]


def check_mail_pw_rules(password) -> str:
    """ '' if the password may be set, else an error key """
    if not isinstance(password, str) or not password:
        return 'mail_pw_empty'
    if len(password) < MAIL_PW_MIN:
        return 'mail_pw_short'
    if len(password) > MAIL_PW_MAX:
        return 'mail_pw_long'
    if any(ord(ch) < 32 or ord(ch) == 127 for ch in password):
        return 'mail_pw_ctrl'
    if password != password.strip():
        return 'mail_pw_space'
    return ''


def _audit(action: str, user: str, by: str, sysop: str = ''):
    """ 6.8: written also when the security system is off; never a value; its error never stops the change.
        by: the way ('gui', 'console', 'user'); sysop: the sysop's call where known """
    try:
        from core.security import get_security
        get_security().audit('pop3', action, call=sysop, ip='', user=user, by=str(by or ''))
    except Exception as ex:
        logger.warning(f"User-DB: mail audit {action} failed ({type(ex).__name__})")


def _revoked(user_db, call: str):
    """ saved at once (a crash must not bring the access back), then the servers end the sessions """
    from UserDB.rights_manager import _save_change
    _save_change(user_db, revoke=True)
    _notify(call)


def _notify(call: str):
    with _listeners_lock:
        listeners = list(_listeners)
    for fn in listeners:
        try:
            fn(call)
        except Exception as ex:     # the save stands; the servers check access per command as well
            log_throttled(logger, logging.WARNING, ('mail_revoked_listener',),
                          f"User-DB: mail revocation listener failed ({type(ex).__name__})")


def notify_blocked(call):
    """ SECURITY>KOORDINATION-278 K2: call was blocked (User-DB flag, global block list) - the mail servers end
        the sessions of its base call. Saves nothing (the caller saved the block); a listener's error is logged.
        The mail login refuses a blocked call by itself (check_mail_login) """
    base = _base(call)
    if base:
        _notify(base)


def _granted(user_db):
    from UserDB.rights_manager import save_soon
    save_soon(user_db)


def mail_state(user_db, call) -> dict:
    """ {access, pw_set, pw_date} of the base call; never the hash. Unknown call: all off """
    ent = user_db.get_entry(_base(call), add_new=False)
    if not ent:
        return {'access': False, 'pw_set': False, 'pw_date': ''}
    return {'access': bool(getattr(ent, 'mail_access', False)), 'pw_set': bool(getattr(ent, 'mail_pw', '')),
            'pw_date': str(getattr(ent, 'mail_pw_set', '') or '')}


def set_mail_access(user_db, call, on: bool, by: str = '') -> str:
    """ sysop: mail access of the base call on/off. '' = ok, else an error key """
    call = _base(call)
    ent = user_db.get_entry(call, add_new=bool(on))
    if not ent:
        return '' if not on else 'mail_err_call'
    old = bool(getattr(ent, 'mail_access', False))
    ent.mail_access = bool(on)
    if old and not on:
        _revoked(user_db, call)
    elif on != old:
        _granted(user_db)
    if on != old:
        _audit('mail_access_set' if on else 'mail_access_clear', call, by)
    return ''


def set_mail_pw(user_db, call, password, by: str = '', date_str: str = '') -> str:
    """ the mail password of the base call (only its hash is stored). A replaced password ends the sessions.
        '' = ok, else an error key """
    from ax25.ax25_ports.telnet.telnet_auth import hash_password
    error = check_mail_pw_rules(password)
    if error:
        return error
    call = _base(call)
    ent = user_db.get_entry(call, add_new=True)
    if not ent:
        return 'mail_err_call'
    replaced = bool(getattr(ent, 'mail_pw', ''))
    ent.mail_pw = hash_password(password)
    if not date_str:
        from fnc.str_fnc import conv_time_DE_str
        date_str = conv_time_DE_str()
    ent.mail_pw_set = str(date_str)
    if replaced:
        _revoked(user_db, call)
    else:
        _granted(user_db)
    _audit('mail_pw_set', call, by)
    return ''


def clear_mail_pw(user_db, call, by: str = '') -> bool:
    """ removes the mail password of the base call; True if there was one """
    call = _base(call)
    ent = user_db.get_entry(call, add_new=False)
    if not ent or not getattr(ent, 'mail_pw', ''):
        return False
    ent.mail_pw, ent.mail_pw_set = '', ''
    _revoked(user_db, call)
    _audit('mail_pw_clear', call, by)
    return True


def check_mail_login(user_db, call, password) -> bool:
    """ the mail login: access on, not blocked, the password matches its hash. Same work for an unknown call,
        no access or no password (dummy check) """
    from ax25.ax25_ports.telnet.telnet_auth import verify_password, dummy_verify
    from UserDB.rights_manager import is_blocked
    call = _base(call)
    ent = user_db.get_entry(call, add_new=False) if call else None
    stored = getattr(ent, 'mail_pw', '') if ent else ''
    if not ent or not getattr(ent, 'mail_access', False) or not stored or not isinstance(password, str):
        dummy_verify(password if isinstance(password, str) else '')
        return False
    if not verify_password(password, stored):
        return False
    try:
        return not is_blocked(call, user_db)
    except Exception as ex:     # a broken rights check never lets anybody in
        logger.warning(f"User-DB: mail login block check failed ({type(ex).__name__})")
        return False
