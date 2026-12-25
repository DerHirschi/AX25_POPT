"""
The mail servers of one BBS (KOORDINATION>BBS-126): start and stop by the config, state line, mail password and
access of users, revocation, setup check (doc/protokolle/bbs_pop3.md 6.6, 6.8, 6.9, 6.16, 9). Tk-free.

    mgr = MailServers(bbs)      # built by the BBS; nothing listens before apply()
    mgr.apply()                 # (re)start after the config 'bbs_mail_servers'
    mgr.stop()                  # BBS close: before the DB closes, every session without UPDATE
    mgr.state()                 # for the facade: running, problem, port, sessions ...
    mgr.set_password(call, pw, by=..., kind=...), mgr.set_access(call, on, by=...)

The fields mail_access / mail_pw belong to the UserDB (UserDB/mail_access.py): it saves a revocation at once,
audits every change and calls on_revoked - the manager ends the sessions of that call there.
"""
import logging
import os
import threading
import time

from bbs.mail_server import mail_auth
from bbs.mail_server.mail_net import is_all_bind, is_local_bind
from bbs.mail_server.mail_security import MailSecurity
from bbs.mail_server.mail_tls import tls_problem
from cfg.log_helpers import log_throttled
from cfg.logger_config import logger

CHECK_NAME = 'mail_servers'
ATTACH_MAX = 16 * 1024 * 1024


def make_context(cfg: dict, db, get_user_db, sec, own_call: str, own_bbs: str, locks=None, attachments=None,
                 clock=time.time, locked_calls=None):
    """ the shared state of the sessions of one POP3 server: cfg is the POP3 part of 'bbs_mail_servers' (read
    live by the sessions), db the BBS database, sec a MailSecurity('pop3') """
    from bbs.mail_server.maildrop import Maildrop
    from bbs.mail_server.pop3_session import Pop3Context

    def open_drop(call):
        return Maildrop(db, call, own_call, own_bbs, max_msgs=int(cfg.get('max_msgs', 500)),
                        max_size=int(cfg.get('max_size', 2 * 1024 * 1024)),
                        dele_mode=str(cfg.get('dele_mode', 'trash')), attachments=attachments)
    auth = mail_auth.MailAuth(get_user_db, locked_calls=locked_calls)
    return Pop3Context(sec, auth, open_drop, cfg, locks=locks, clock=clock)


class _PoptCfgStore:
    """ the config store of the running program (POPT_CFG) """

    @staticmethod
    def _cfg():
        from cfg.popt_config import POPT_CFG
        return POPT_CFG

    def get_CFG_mail_srv(self):
        return self._cfg().get_CFG_mail_srv()

    def set_CFG_mail_srv(self, data):
        self._cfg().set_CFG_mail_srv(data)

    def request_save(self):
        self._cfg().request_save()


class MailServers:
    def __init__(self, bbs=None, cfg_store=None, server_cls=None, security_cls=None, get_user_db=None, db=None,
                 own=None, get_security=None, clock=time.time, revocations=True):
        self._bbs = bbs
        self.cfg_store = cfg_store if cfg_store is not None else _PoptCfgStore()
        self._server_cls = server_cls
        self._get_user_db = get_user_db
        self._db = db
        self._own_fixed = own
        self._clock = clock
        self._lock = threading.RLock()
        if security_cls is not None:
            self.sec = security_cls('pop3')
        else:
            self.sec = MailSecurity('pop3', clock=clock, get_security=get_security)
        self._pop3 = None
        self._old = []                  # drained servers: no listener, sessions run to their end
        self.locks = None
        self.problem = 'off'
        self._revoked_fn = None
        if revocations:
            try:
                from UserDB.mail_access import on_revoked
                self._revoked_fn = on_revoked(self.revoke)
            except ImportError:
                self._revoked_fn = None
        self.sec.register_check(CHECK_NAME, self.setup_hints)

    # ------------------------------------------------------------------ helpers
    def user_db(self):
        if self._get_user_db is not None:
            return self._get_user_db()
        return self._bbs.get_userDB() if self._bbs is not None else None

    def cfg(self) -> dict:
        """ {'pop3': {...}} as saved """
        return self.cfg_store.get_CFG_mail_srv()

    def _own(self) -> tuple:
        if self._own_fixed is not None:
            return tuple(self._own_fixed)
        pms = self._bbs.get_pms_cfg() if hasattr(self._bbs, 'get_pms_cfg') else {}
        call = str(pms.get('user', '') or '')
        return call, f"{call}.{pms.get('regio', '')}".strip('.')

    def _bbs_db(self):
        return self._db if self._db is not None else getattr(self._bbs, '_db', None)

    def _attachments(self, bid: str) -> list:
        """ files the 7PLUS inbox put together from several mails, given with the mail that brought the last
        part (one complete block in the mail itself: maildrop.body_files) """
        inbox = getattr(self._bbs, '_7plus_inbox', None)
        if inbox is None or not bid:
            return []
        out = []
        for entry in inbox.files():
            bids = entry.get('bids') or []
            if not bids or bids[-1] != bid:
                continue
            path = os.path.join(inbox.root(), os.path.basename(str(entry.get('name', ''))))
            try:
                if os.path.getsize(path) > ATTACH_MAX:
                    continue
                with open(path, 'rb') as file:
                    out.append((entry.get('name', ''), file.read(ATTACH_MAX + 1)[:ATTACH_MAX]))
            except OSError:
                continue
        return out

    def context(self, cfg: dict):
        own_call, own_bbs = self._own()
        if self.locks is None:
            from bbs.mail_server.pop3_session import MaildropLocks
            self.locks = MaildropLocks()    # shared by old and new servers: one session per call
        return make_context(cfg, self._bbs_db(), self.user_db, self.sec, own_call, own_bbs, locks=self.locks,
                            attachments=self._attachments, clock=self._clock)

    # ------------------------------------------------------------------ control
    def apply(self):
        """ -> (running, reason) of the POP3 server after the saved config """
        with self._lock:
            from bbs.mail_server.pop3_server import Pop3Server
            cfg = dict(self.cfg()['pop3'])
            self._old = [srv for srv in self._old if srv.running]
            if not cfg.get('on'):
                self._stop_pop3()
                self.problem = 'off'
                return False, 'off'
            old, self._pop3 = self._pop3, None
            if old is not None:
                old.drain()                 # spec 9: running sessions keep going, the port is free again
                self._old.append(old)
            server = (self._server_cls or Pop3Server)(cfg, self.context(cfg))
            ok, reason = server.start()
            self._pop3 = server if ok else None
            self.problem = reason
            return ok, reason

    def _stop_pop3(self):
        server, self._pop3 = self._pop3, None
        old, self._old = self._old, []
        for srv in old:
            srv.stop(unregister=False)
        if server is not None:
            server.stop()

    def stop(self):
        with self._lock:
            self._stop_pop3()
            self.problem = 'off'

    def close(self):
        """ the BBS ends: servers off, no more revocation calls """
        self.stop()
        if self._revoked_fn is not None:
            from UserDB.mail_access import remove_revoked
            remove_revoked(self._revoked_fn)
            self._revoked_fn = None

    def state(self) -> dict:
        cfg = self.cfg()['pop3']
        server = self._pop3
        st = server.status() if server is not None else {'running': False, 'clients': 0, 'logged_in': 0,
                                                         'tls': False, 'tls_reason': ''}
        return {'pop3': dict(st, problem=self.problem if server is None else st.get('problem', ''),
                             on=bool(cfg.get('on')), bind=cfg.get('bind'), port=cfg.get('port'),
                             allow_plain=bool(cfg.get('allow_plain')), security=self.sec.external)}

    def revoke(self, call: str) -> int:
        """ fn of UserDB.mail_access.on_revoked (and the backstop of the sessions): end the sessions of call """
        servers = [srv for srv in [self._pop3] + list(self._old) if srv is not None]
        return sum(srv.revoke(call) for srv in servers)

    # ------------------------------------------------------------------ users (UserDB.mail_access)
    def set_password(self, call: str, password, by: str = '', kind: str = 'gui', ip: str = '') -> str:
        """ '' = done, else a text key. password '' clears it. kind: the way (mail_auth.PROTECTED_KINDS) - the
        sysop's GUI/console and a user on a protected way only. by: who ('gui', 'console', the call). The password
        is never logged; the UserDB saves, audits and revokes. """
        if not mail_auth.may_set_here(kind):
            return 'box_mailpw_not_here'
        if not mail_auth.valid_call(call):
            return 'box_mailpw_call'
        if password:
            problem = mail_auth.password_problem(password)
            if problem:
                return problem
        try:
            from UserDB import mail_access
            user_db = self.user_db()
            if user_db is None or not user_db.get_entry(mail_auth.base_call(call), add_new=False):
                return 'box_mailpw_unknown'
            if password:
                error = mail_access.set_mail_pw(user_db, call, password, by=str(by or kind)[:12])
                if error:
                    return mail_auth.RULE_TEXT.get(error, 'box_mailpw_failed')
            else:
                mail_access.clear_mail_pw(user_db, call, by=str(by or kind)[:12])
        except Exception as ex:     # noqa: BLE001 - nothing half done is reported as done
            log_throttled(logger, logging.ERROR, ('mail_pw_set', type(ex).__name__),
                          f'Mail password: not saved ({type(ex).__name__})')
            return 'box_mailpw_failed'
        return ''

    def set_access(self, call: str, on: bool, by: str = '', ip: str = '') -> str:
        if not mail_auth.valid_call(call):
            return 'box_mailpw_call'
        try:
            from UserDB import mail_access
            user_db = self.user_db()
            if user_db is None or not user_db.get_entry(mail_auth.base_call(call), add_new=False):
                return 'box_mailpw_unknown'
            error = mail_access.set_mail_access(user_db, call, bool(on), by=str(by or 'gui')[:12])
            if error:
                return mail_auth.RULE_TEXT.get(error, 'box_mailpw_failed')
        except Exception as ex:     # noqa: BLE001
            log_throttled(logger, logging.ERROR, ('mail_access_set', type(ex).__name__),
                          f'Mail access: not saved ({type(ex).__name__})')
            return 'box_mailpw_failed'
        return ''

    def users(self) -> list:
        """ [{'call', 'access', 'pw'}] of the entries with mail access or a mail password (no hash) """
        rows = []
        user_db = self.user_db()
        db = getattr(user_db, 'db', None) if user_db is not None else None
        for call, ent in list((db or {}).items()):
            access = getattr(ent, 'mail_access', False) is True
            has_pw = bool(getattr(ent, 'mail_pw', ''))
            if access or has_pw:
                rows.append({'call': str(call), 'access': access, 'pw': has_pw})
        return sorted(rows, key=lambda r: r['call'])

    # ------------------------------------------------------------------ setup check (6.6)
    def setup_hints(self) -> list:
        """ fnc of register_check('mail_servers'): runs in the security worker, quick, never raises """
        try:
            return self._hints()
        except Exception as ex:     # noqa: BLE001 - a broken check shows nothing, it never stops the others
            log_throttled(logger, logging.WARNING, ('mail_hints', type(ex).__name__),
                          f'Mail servers: setup check failed ({type(ex).__name__})')
            return []

    def _hints(self) -> list:
        """ the hints of SECURITY>BBS-56: obj = the service; args mail_plain {service, addr}, mail_open {service,
        port}, mail_key_mode {service, path, mode}, mail_no_rule {service} """
        from core.security.setup_check import hint
        cfg = self.cfg()['pop3']
        if not cfg.get('on'):
            return []
        svc = self.sec.service
        out = []
        bind = str(cfg.get('bind') or '')
        cert, key = str(cfg.get('tls_cert', '') or ''), str(cfg.get('tls_key', '') or '')
        tls = bool(cert and key)
        if not is_local_bind(bind) and cfg.get('allow_plain') and not tls:
            out.append(hint('mail_plain', svc, 'POP3 allows plain text logins outside localhost without TLS: '
                                               'passwords go unencrypted', ref='bbs:mail_servers', service=svc,
                            addr=bind))
        if is_all_bind(bind) and not self.sec.whitelist_on():
            out.append(hint('mail_open', svc, 'POP3 listens on all addresses without a whitelist',
                            ref=f'service:{svc}', service=svc, port=cfg.get('port')))
        if tls and tls_problem(cert, key) == 'tls_key_mode':
            try:
                mode = oct(os.stat(key).st_mode & 0o777)
            except OSError:
                mode = ''
            out.append(hint('mail_key_mode', svc, 'The TLS key file of POP3 is readable by others (not 0600): '
                                                  'STLS is off', ref='bbs:mail_servers', service=svc, path=key,
                            mode=mode))
        if self.sec.rule_mode('login_fail') == 'off':
            out.append(hint('mail_no_rule', svc, 'The rule login_fail is off for POP3', ref='rule:login_fail',
                            service=svc))
        return out
