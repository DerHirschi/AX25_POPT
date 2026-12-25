"""
The mail servers of one BBS (KOORDINATION>BBS-126): start and stop by the config, state line, mail password and
access of users, revocation, setup check (doc/protokolle/bbs_pop3.md 6.6, 6.8, 6.9, 6.16, 9). Tk-free.

    mgr = MailServers(bbs)      # built by the BBS; nothing listens before apply()
    mgr.apply()                 # (re)start after the config 'bbs_mail_servers'
    mgr.stop()                  # BBS close: before the DB closes, every session without UPDATE
    mgr.state()                 # for the facade: running, problem, port, sessions ...
    mgr.set_password(call, pw, by=..., kind=...), mgr.set_access(call, on, by=...)
"""
import logging
import os
import threading

from bbs.mail_server import mail_auth
from bbs.mail_server.mail_net import is_all_bind, is_local_bind
from bbs.mail_server.mail_security import MailSecurity
from cfg.log_helpers import log_throttled
from cfg.logger_config import logger

CHECK_NAME = 'mail_servers'
ATTACH_MAX = 16 * 1024 * 1024


class MailServers:
    def __init__(self, bbs, get_cfg=None, server_cls=None, security_cls=MailSecurity):
        self._bbs = bbs
        self._get_cfg = get_cfg
        self._server_cls = server_cls
        self._lock = threading.RLock()
        self.sec = security_cls('pop3')
        self.auth = mail_auth.MailAuth(self._user_db)
        self._pop3 = None
        self._old = []                  # drained servers: no listener, sessions run to their end
        self.locks = None
        self.problem = 'off'
        self.sec.register_check(CHECK_NAME, self.setup_hints)

    # ------------------------------------------------------------------ helpers
    def _user_db(self):
        return self._bbs.get_userDB()

    def cfg(self) -> dict:
        if self._get_cfg is not None:
            return self._get_cfg()
        from cfg.popt_config import POPT_CFG
        return POPT_CFG.get_CFG_mail_srv()

    def _own(self) -> tuple:
        pms = self._bbs.get_pms_cfg() if hasattr(self._bbs, 'get_pms_cfg') else {}
        call = str(pms.get('user', '') or '')
        return call, f"{call}.{pms.get('regio', '')}".strip('.')

    def _attachments(self, bid: str) -> list:
        """ files the 7PLUS inbox put together, given with the mail that brought the last part """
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

    def _open_maildrop(self, cfg: dict):
        from bbs.mail_server.maildrop import Maildrop

        def open_drop(call):
            own_call, own_bbs = self._own()
            db = getattr(self._bbs, '_db', None)
            return Maildrop(db, call, own_call, own_bbs, max_msgs=cfg['max_msgs'], max_size=cfg['max_size'],
                            dele_mode=cfg['dele_mode'], attachments=self._attachments)
        return open_drop

    # ------------------------------------------------------------------ control
    def apply(self):
        """ -> (running, reason) of the POP3 server after the saved config """
        with self._lock:
            from bbs.mail_server.pop3_server import Pop3Server
            from bbs.mail_server.pop3_session import MaildropLocks, Pop3Context
            cfg = self.cfg()['pop3']
            self._old = [srv for srv in self._old if srv.running]
            if not cfg.get('on'):
                self._stop_pop3()
                self.problem = 'off'
                return False, 'off'
            old, self._pop3 = self._pop3, None
            if old is not None:
                old.drain()                 # spec 9: running sessions keep going, the port is free again
                self._old.append(old)
            if self.locks is None:
                self.locks = MaildropLocks()    # shared by old and new servers: one session per call
            ctx = Pop3Context(self.sec, self.auth, self._open_maildrop(cfg), cfg, locks=self.locks)
            server = (self._server_cls or Pop3Server)(cfg, ctx)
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

    def state(self) -> dict:
        cfg = self.cfg()['pop3']
        server = self._pop3
        st = server.status() if server is not None else {'running': False, 'clients': 0, 'logged_in': 0,
                                                         'tls': False, 'tls_reason': ''}
        return {'pop3': dict(st, problem=self.problem if server is None else st.get('problem', ''),
                             on=bool(cfg.get('on')), bind=cfg.get('bind'), port=cfg.get('port'),
                             allow_plain=bool(cfg.get('allow_plain')), security=self.sec.external)}

    def revoke(self, call: str) -> int:
        servers = [srv for srv in [self._pop3] + list(self._old) if srv is not None]
        return sum(srv.revoke(call) for srv in servers)

    # ------------------------------------------------------------------ users
    def _entry(self, call: str):
        user_db = self._user_db()
        if user_db is None:
            raise LookupError('no UserDB')
        return user_db, user_db.get_entry(mail_auth.base_call(call), add_new=False)

    def _save(self, user_db):
        """ revocation must survive a crash: saved at once (6.16) """
        save = getattr(user_db, 'save_data', None)
        if callable(save):
            save()

    def set_password(self, call: str, password, by: str = '', kind: str = 'gui', ip: str = '') -> str:
        """ '' = done, else a string key. password '' clears it. kind: the way (mail_auth.PROTECTED_KINDS) -
        the sysop's GUI/console and a user on a protected way only. The password is never logged. """
        if not mail_auth.may_set_here(kind):
            return 'box_mailpw_not_here'
        if not mail_auth.valid_call(call):
            return 'box_mailpw_call'
        if password:
            problem = mail_auth.password_problem(password)
            if problem:
                return problem
        try:
            user_db, ent = self._entry(call)
            if not ent:
                return 'box_mailpw_unknown'
            ent.mail_pw = mail_auth.hash_mail_pw(password) if password else ''
            self._save(user_db)
        except Exception as ex:     # noqa: BLE001 - nothing half done is reported as done
            log_throttled(logger, logging.ERROR, ('mail_pw_set', type(ex).__name__),
                          f'Mail password: not saved ({type(ex).__name__})')
            return 'box_mailpw_failed'
        base = mail_auth.base_call(call)
        self.revoke(base)
        self.sec.audit('mail_pw_set' if password else 'mail_pw_clear', call=base, ip=ip,
                       by=str(by or '')[:12], via=str(kind))
        return ''

    def set_access(self, call: str, on: bool, by: str = '', ip: str = '') -> str:
        if not mail_auth.valid_call(call):
            return 'box_mailpw_call'
        try:
            user_db, ent = self._entry(call)
            if not ent:
                return 'box_mailpw_unknown'
            ent.mail_access = bool(on)
            self._save(user_db)
        except Exception as ex:     # noqa: BLE001
            log_throttled(logger, logging.ERROR, ('mail_access_set', type(ex).__name__),
                          f'Mail access: not saved ({type(ex).__name__})')
            return 'box_mailpw_failed'
        base = mail_auth.base_call(call)
        if not on:
            self.revoke(base)
        self.sec.audit('mail_access_set' if on else 'mail_access_clear', call=base, ip=ip, by=str(by or '')[:12])
        return ''

    def users(self) -> list:
        """ [{'call', 'access', 'pw'}] of the entries with mail access or a mail password (no hash) """
        rows = []
        user_db = self._user_db()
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
        from core.security.setup_check import hint
        cfg = self.cfg()['pop3']
        if not cfg.get('on'):
            return []
        out = []
        bind = str(cfg.get('bind') or '')
        tls = bool(cfg.get('tls_cert') and cfg.get('tls_key'))
        engine = self.sec.engine()
        if not is_local_bind(bind) and cfg.get('allow_plain') and not tls:
            out.append(hint('mail_plain', 'pop3', 'POP3 allows plain text logins outside localhost without TLS: '
                                                  'passwords go unencrypted', ref='bbs:mail_servers'))
        whitelist = ((getattr(engine, 'cfg', None) or {}).get('whitelist') or {}).get('pop3') or {}
        if is_all_bind(bind) and not whitelist.get('enabled'):
            out.append(hint('mail_open', 'pop3', 'POP3 listens on all addresses without a whitelist',
                            ref='service:pop3'))
        if tls:
            from bbs.mail_server.pop3_server import tls_problem
            if tls_problem(cfg.get('tls_cert', ''), cfg.get('tls_key', '')) == 'tls_key_mode':
                out.append(hint('mail_key_mode', 'pop3', 'The TLS key file of POP3 is readable by others '
                                                         '(not 0600): STLS is off', ref='bbs:mail_servers'))
        rules = getattr(engine, 'rules', None) or {}
        rule = rules.get('login_fail')
        if rule is not None and rule.at('pop3').mode == 'off':
            out.append(hint('mail_no_rule', 'pop3', 'The rule login_fail is off for POP3', ref='rule:login_fail'))
        return out
