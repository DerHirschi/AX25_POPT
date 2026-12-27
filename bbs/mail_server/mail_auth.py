"""
Mail password and mail access of a user (spec doc/protokolle/bbs_pop3.md 3.2, 6.7, 6.9; I3, N160 a). Tk-free.

UserDB fields on the entry of the base call (UserDB/mail_access.py; an entry without them means 'no mail
access'):
    mail_access   bool, default False - the sysop switches it on per user
    mail_pw       PBKDF2 hash (format of telnet_auth.hash_password), never the password; shared by POP3/NNTP/SMTP;
                  not the BayCom/MD5 secret bbs_pw of the radio login

check() runs in the worker thread (a hash costs tens of ms, seconds on a Pi). Every failure gives the same answer
to the client; the reason only goes to the security system. Every exception is a refusal (B-0318).
"""
import logging
import re

from ax25.ax25_ports.telnet.telnet_auth import dummy_verify, verify_password
from cfg.log_helpers import log_throttled
from cfg.logger_config import logger

PW_MIN, PW_MAX = 8, 64
CALL_RE = re.compile(r'^[A-Z0-9]{1,12}(-[0-9]{1,2})?\Z')

OK = 'ok'
R_PASSWORD, R_ACCESS, R_NO_PW, R_UNKNOWN, R_LOCKED, R_ERROR = \
    'password', 'no_access', 'no_password', 'unknown', 'locked', 'error'

# connection kinds on which users may set their mail password themselves (N160 a, DEV-Security 273 M2)
PROTECTED_KINDS = ('local', 'gui', 'telnet_tls')


def base_call(call) -> str:
    return str(call or '').strip().upper().split('-')[0]


def valid_call(call) -> bool:
    return bool(CALL_RE.match(str(call or '').strip().upper()))


# rule keys of UserDB.mail_access.check_mail_pw_rules -> text keys of the BOX and the tab
RULE_TEXT = {'mail_pw_empty': 'box_mailpw_short', 'mail_pw_short': 'box_mailpw_short',
             'mail_pw_long': 'box_mailpw_long', 'mail_pw_ctrl': 'box_mailpw_bad', 'mail_pw_space': 'box_mailpw_bad',
             'mail_err_call': 'box_mailpw_unknown'}


def password_problem(password) -> str:
    """ '' if the password may be set, else a text key (box_mailpw_*); the rules of the UserDB """
    from UserDB.mail_access import check_mail_pw_rules
    problem = check_mail_pw_rules(password)
    return RULE_TEXT.get(problem, 'box_mailpw_bad') if problem else ''


def may_set_here(kind: str) -> bool:
    """ MAILPW by the user: only on a protected way, never on radio, AXIP, NET/ROM or Telnet without TLS """
    return str(kind or '') in PROTECTED_KINDS


class MailAuth:
    def __init__(self, get_user_db, locked_calls=None):
        self._get_user_db = get_user_db
        self._locked_calls = locked_calls

    def _entry(self, call: str):
        user_db = self._get_user_db() if callable(self._get_user_db) else None
        if user_db is None:
            raise LookupError('no UserDB')
        return user_db.get_entry(base_call(call), add_new=False)

    def _blocked(self, call: str) -> bool:
        """ a BBS ban: block list or the blocked flag of the UserDB (rights_manager), raises if unreadable """
        from UserDB.rights_manager import is_blocked
        return is_blocked(call, self._get_user_db())

    def _bbs_locked(self, call: str) -> bool:
        if self._locked_calls is None:
            from bbs.bbs_user_login import locked_calls
            rows = locked_calls()
        else:
            rows = self._locked_calls()
        return any(r.get('call') == call and r.get('left', 0) > 0 for r in rows or ())

    def check(self, call: str, password) -> tuple:
        """ -> (True, 'ok') or (False, reason); the work of one hash also for an unknown call """
        call = base_call(call)
        try:
            ent = self._entry(call)
            if not ent:
                dummy_verify(password)
                return False, R_UNKNOWN
            stored = str(getattr(ent, 'mail_pw', '') or '')
            if getattr(ent, 'mail_access', False) is not True:
                dummy_verify(password)
                return False, R_ACCESS
            if not stored:
                dummy_verify(password)
                return False, R_NO_PW
            if not verify_password(password, stored):
                return False, R_PASSWORD
            if self._blocked(call) or self._bbs_locked(call):
                return False, R_LOCKED
            return True, OK
        except Exception as ex:     # noqa: BLE001 - fail closed (B-0318)
            log_throttled(logger, logging.ERROR, ('mail_auth', type(ex).__name__),
                          f'Mail login: check failed ({type(ex).__name__}), refused')
            return False, R_ERROR

    def still_allowed(self, call: str, fingerprint: str) -> bool:
        """ a running session: access on, the same password hash, not banned meanwhile - the UserDB flag, the
        global block list (rights_manager.is_blocked) or the BBS login lock (spec 6.16, SECURITY-278 K2) """
        call = base_call(call)
        try:
            ent = self._entry(call)
            return bool(ent) and getattr(ent, 'mail_access', False) is True \
                and str(getattr(ent, 'mail_pw', '') or '') == fingerprint \
                and not self._blocked(call) and not self._bbs_locked(call)
        except Exception as ex:     # noqa: BLE001 - fail closed: the session ends
            log_throttled(logger, logging.ERROR, ('mail_auth_still', type(ex).__name__),
                          f'Mail login: access check failed ({type(ex).__name__}), session ended')
            return False

    def fingerprint(self, call: str) -> str:
        try:
            ent = self._entry(call)
            return str(getattr(ent, 'mail_pw', '') or '') if ent else ''
        except Exception:     # noqa: BLE001 - '' never matches a set password: the session ends
            return ''
