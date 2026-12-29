"""
The mail servers of one BBS (KOORDINATION>BBS-126; NNTP since R58, BBS-141): start and stop by the config,
state line, mail password and access of users, revocation, setup check (doc/protokolle/bbs_pop3.md 6.6, 6.8,
6.9, 6.16, 9; bbs_nntp.md 6, 9). Tk-free.

    mgr = MailServers(bbs)      # built by the BBS; nothing listens before apply()
    mgr.apply(server='pop3')    # (re)start after the config 'bbs_mail_servers' -> (running, reason) of server;
                                # the named server always restarts, the other one only if its settings changed
    mgr.stop()                  # BBS close: before the DB closes, every session without UPDATE
    mgr.state()                 # for the facade: {'pop3': {running, problem, port, sessions ...}, 'nntp', 'smtp'}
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
SERVERS = ('pop3', 'nntp', 'smtp')
NAMES = {'pop3': 'POP3', 'nntp': 'NNTP', 'smtp': 'SMTP'}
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


def _box_text(key: str) -> str:
    """ a text of the string table in the language of the program (the factory names of the themes) """
    from cfg.popt_config import POPT_CFG
    from fnc.str_fnc import get_strTab
    return get_strTab(key, POPT_CFG.get_guiCFG_language(), warning=False)


def make_nntp_context(cfg: dict, db, get_user_db, sec, own_call: str, own_bbs: str, counts=None, attachments=None,
                      clock=time.time, locked_calls=None, submitter=None, themes=None):
    """ the shared state of the sessions of one NNTP server: cfg is the NNTP part of 'bbs_mail_servers' (read
    live), db the BBS database, sec a MailSecurity('nntp'); the news feed with its group cache; submitter the
    acceptance of POST (mail_submit.Submitter, R70) or None (POST refused); themes () -> the bulletin themes of
    the box (bbs_themes.Assignment, PRIO 163) or None """
    from bbs.mail_server.newsfeed import Newsfeed
    from bbs.mail_server.nntp_session import NntpContext
    feed = Newsfeed(db, own_call, own_bbs, cfg, attachments=attachments, clock=clock, themes=themes,
                    text_of=_box_text)
    auth = mail_auth.MailAuth(get_user_db, locked_calls=locked_calls)
    return NntpContext(sec, auth, feed, cfg, counts=counts, clock=clock, submitter=submitter)


def make_smtp_context(cfg: dict, get_bbs, get_user_db, sec, counter=None, clock=time.time, locked_calls=None,
                      rights=None):
    """ the shared state of the sessions of one SMTP server (bbs_smtp.md): cfg is the SMTP part of
    'bbs_mail_servers' (read live), get_bbs the BBS (its one write path submit_user_msg), counter the day counter
    shared with a drained server and NNTP POST """
    from bbs.mail_server.mail_submit import Submitter
    from bbs.mail_server.smtp_session import SmtpContext
    auth = mail_auth.MailAuth(get_user_db, locked_calls=locked_calls)
    submitter = Submitter(get_bbs, get_user_db, cfg, counter=counter, rights=rights)
    return SmtpContext(sec, auth, submitter, cfg, clock=clock)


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
                 own=None, get_security=None, clock=time.time, revocations=True, nntp_server_cls=None,
                 smtp_server_cls=None, smtp_rights=None):
        self._bbs = bbs
        self.cfg_store = cfg_store if cfg_store is not None else _PoptCfgStore()
        self._server_cls = {'pop3': server_cls, 'nntp': nntp_server_cls, 'smtp': smtp_server_cls}
        self._smtp_rights = smtp_rights         # tests: (call) -> BOX commands; None = the rights manager
        self._get_user_db = get_user_db
        self._db = db
        self._own_fixed = own
        self._clock = clock
        self._get_security = get_security
        self._radio = {name: None for name in SERVERS}      # ip_servers.SecondListener (PRIO 105, radio.py)
        self._lock = threading.RLock()
        if security_cls is not None:
            self.secs = {name: security_cls(name) for name in SERVERS}
        else:
            self.secs = {name: MailSecurity(name, clock=clock, get_security=get_security) for name in SERVERS}
        self.sec = self.secs['pop3']
        self._servers = {name: None for name in SERVERS}
        self._olds = {name: [] for name in SERVERS}     # drained servers: no listener, sessions run to their end
        self.problems = {name: 'off' for name in SERVERS}
        self.locks = None
        self.counts = None
        self.day_counter = None
        self._revoked_fn = None
        if revocations:
            try:
                from UserDB.mail_access import on_revoked
                self._revoked_fn = on_revoked(self.revoke)
            except ImportError:
                self._revoked_fn = None
        self.sec.register_check(CHECK_NAME, self.setup_hints)

    # ------------------------------------------------------------------ helpers
    @property
    def problem(self) -> str:
        return self.problems['pop3']

    @property
    def _pop3(self):
        return self._servers['pop3']

    def security(self, server: str = 'pop3'):
        """ the MailSecurity of one server (its own service key: reports, audit) """
        return self.secs[server]

    def user_db(self):
        if self._get_user_db is not None:
            return self._get_user_db()
        return self._bbs.get_userDB() if self._bbs is not None else None

    def cfg(self) -> dict:
        """ {'pop3': {...}, 'nntp': {...}} as saved (normalized: a store of an older layout has no 'nntp') """
        from cfg.mail_srv_cfg import normalize_mail_srv_cfg
        return normalize_mail_srv_cfg(self.cfg_store.get_CFG_mail_srv())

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

    def context(self, cfg: dict, server: str = 'pop3'):
        if server == 'smtp':
            return make_smtp_context(cfg, lambda: self._bbs, self.user_db, self.secs['smtp'],
                                     counter=self._day_counter(), clock=self._clock, rights=self._smtp_rights)
        own_call, own_bbs = self._own()
        if server == 'nntp':
            if self.counts is None:
                from bbs.mail_server.nntp_session import SessionCounts
                self.counts = SessionCounts()   # shared by old and new servers: max_conn_call
            from bbs.mail_server.mail_submit import Submitter
            # POST (R70, N176): the acceptance of SMTP with the day limits of the SMTP settings, one day counter
            post = Submitter(lambda: self._bbs, self.user_db, lambda: self.cfg()['smtp'], counter=self._day_counter(),
                             rights=self._smtp_rights, src='NNTP')
            return make_nntp_context(cfg, self._bbs_db(), self.user_db, self.secs['nntp'], own_call, own_bbs,
                                     counts=self.counts, attachments=self._attachments, clock=self._clock,
                                     submitter=post, themes=self._box_themes)
        if self.locks is None:
            from bbs.mail_server.pop3_session import MaildropLocks
            self.locks = MaildropLocks()    # shared by old and new servers: one session per call
        return make_context(cfg, self._bbs_db(), self.user_db, self.sec, own_call, own_bbs, locks=self.locks,
                            attachments=self._attachments, clock=self._clock)

    def _box_themes(self):
        """ the bulletin themes of the box (BBS.get_themes, cached there per config) or None """
        get = getattr(self._bbs, 'get_themes', None)
        return get() if callable(get) else None

    def _day_counter(self):
        """ stored mails per call and day: one for SMTP and NNTP POST, shared by old and new servers """
        if self.day_counter is None:
            from bbs.mail_server.mail_submit import DayCounter
            self.day_counter = DayCounter(clock=self._clock)
        return self.day_counter

    def _server_class(self, server: str):
        if self._server_cls.get(server) is not None:
            return self._server_cls[server]
        if server == 'nntp':
            from bbs.mail_server.nntp_server import NntpServer
            return NntpServer
        if server == 'smtp':
            from bbs.mail_server.smtp_server import SmtpServer
            return SmtpServer
        from bbs.mail_server.pop3_server import Pop3Server
        return Pop3Server

    # ------------------------------------------------------------------ control
    def apply(self, server: str = 'pop3'):
        """ -> (running, reason) of server after the saved config. The named server (re)starts; the other one
        only if its saved settings differ from the running ones (a POP3 change leaves NNTP sessions alone) """
        with self._lock:
            cfg = self.cfg()
            result = (False, 'off')
            for name in SERVERS:
                res = self._apply_one(name, dict(cfg[name]), force=name == server)
                if name == server:
                    result = res
            return result

    def _apply_one(self, name: str, cfg: dict, force: bool):
        self._olds[name] = [srv for srv in self._olds[name] if srv.running]
        if not cfg.get('on'):
            self._stop_server(name)
            self.problems[name] = 'off'
            return False, 'off'
        running = self._servers[name]
        if not force and running is not None and getattr(running, 'cfg', None) == cfg:
            return True, ''
        if not force and running is None and self.problems[name] not in ('', 'off'):
            return False, self.problems[name]   # it failed with these settings: tried again on its own change
        old, self._servers[name] = running, None
        if old is not None:
            old.drain()                 # spec 9: running sessions keep going, the port is free again
            self._olds[name].append(old)
        srv = self._server_class(name)(cfg, self.context(cfg, name))
        ok, reason = srv.start()
        self._servers[name] = srv if ok else None
        self.problems[name] = reason
        if ok:
            self._radio_start(name, cfg)
        else:
            self._radio_stop(name)
        return ok, reason

    # ------------------------------------------------------------------ over the NET/ROM IP (PRIO 105)
    def _radio_start(self, name: str, cfg: dict):
        """ the second instance on the NET/ROM IP (radio.py): its own SecondListener, which binds when the switch
        routing['ip']['servers'][name] is on and popt0 is there, and tries again every 10 s (core tasker) """
        try:
            from core.routing.ip import ip_servers
        except ImportError:
            return
        self._radio_stop(name)
        li = ip_servers.SecondListener(name, lambda addr, port: self._radio_open(name, cfg, addr, port),
                                       lambda srv: srv.stop())
        self._radio[name] = li
        li.start()

    def _radio_open(self, name: str, cfg: dict, addr: str, port: int):
        """ open_fn of the SecondListener (core tasker or apply): never takes self._lock (the listener's lock is
        held; the shared parts of the context exist since the normal instance started) """
        from bbs.mail_server import radio
        rcfg = radio.radio_cfg(cfg, addr, port)
        ctx = self.context(rcfg, name)
        ctx.sec = radio.RadioSecurity(name, clock=self._clock, get_security=self._get_security)
        ctx.auth = radio.RadioAuth(ctx.auth, self._radio_refused)
        srv = radio.radio_class(self._server_class(name), name)(rcfg, ctx)
        ok, reason = srv.start()
        if not ok:
            raise radio.RadioOpenFailed(reason)
        return srv

    def _radio_refused(self, call: str) -> bool:
        """ a mail login over radio: DEV-Core's one rule (own calls, GUI role admin, CLI rights routing_sysop /
        'all'); the rights step with this user DB (none: ip_servers leaves it out, the login fails anyway) """
        from types import SimpleNamespace
        from core.routing.ip import ip_servers
        user_db = self.user_db()
        cli_sysop = ip_servers.cli_sysop_check(SimpleNamespace(userDB=user_db))
        return ip_servers.radio_login_refused(call, cli_sysop=cli_sysop, user_db=user_db)

    def _radio_stop(self, name: str):
        li, self._radio[name] = self._radio[name], None
        if li is not None:
            li.stop(forget=True)

    def _radio_server(self, name: str):
        li = self._radio[name]
        return getattr(li, 'handle', None) if li is not None else None

    def _stop_server(self, name: str):
        self._radio_stop(name)
        server, self._servers[name] = self._servers[name], None
        old, self._olds[name] = self._olds[name], []
        for srv in old:
            srv.stop(unregister=False)
        if server is not None:
            server.stop()

    def _stop_pop3(self):
        self._stop_server('pop3')

    def stop(self):
        with self._lock:
            for name in SERVERS:
                self._stop_server(name)
                self.problems[name] = 'off'

    def close(self):
        """ the BBS ends: servers off, no more revocation calls """
        self.stop()
        if self._revoked_fn is not None:
            from UserDB.mail_access import remove_revoked
            remove_revoked(self._revoked_fn)
            self._revoked_fn = None

    def state(self) -> dict:
        cfg = self.cfg()
        out = {}
        for name in SERVERS:
            server = self._servers[name]
            st = server.status() if server is not None else {'running': False, 'clients': 0, 'logged_in': 0,
                                                             'tls': False, 'tls_reason': ''}
            part = cfg[name]
            li = self._radio[name]
            radio = li.snapshot() if li is not None else {'state': 'off', 'reason': 'server_off', 'port': 0}
            out[name] = dict(st, problem=self.problems[name] if server is None else st.get('problem', ''),
                             on=bool(part.get('on')), bind=part.get('bind'), port=part.get('port'),
                             allow_plain=bool(part.get('allow_plain')), security=self.secs[name].external,
                             radio={k: radio.get(k) for k in ('state', 'reason', 'port')})
        return out

    def revoke(self, call: str) -> int:
        """ fn of UserDB.mail_access.on_revoked (and the backstop of the sessions): end the sessions of call on
        every server (one mail password for POP3 and NNTP) """
        servers = [srv for name in SERVERS
                   for srv in [self._servers[name], self._radio_server(name)] + list(self._olds[name])
                   if srv is not None]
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
        """ the hints of SECURITY>BBS-56 per server: obj = the service; args mail_plain {service, addr}, mail_open
        {service, port}, mail_key_mode {service, path, mode}, mail_no_rule {service} """
        cfg = self.cfg()
        out = []
        for name in SERVERS:
            out += self._server_hints(cfg[name], self.secs[name], NAMES[name])
        return out

    @staticmethod
    def _server_hints(cfg: dict, sec, title: str) -> list:
        from core.security.setup_check import hint
        if not cfg.get('on'):
            return []
        svc = sec.service
        out = []
        bind = str(cfg.get('bind') or '')
        cert, key = str(cfg.get('tls_cert', '') or ''), str(cfg.get('tls_key', '') or '')
        tls = bool(cert and key)
        if not is_local_bind(bind) and cfg.get('allow_plain') and not tls:
            out.append(hint('mail_plain', svc, f'{title} allows plain text logins outside localhost without TLS: '
                                               'passwords go unencrypted', ref='bbs:mail_servers', service=svc,
                            addr=bind))
        if is_all_bind(bind) and not sec.whitelist_on():
            out.append(hint('mail_open', svc, f'{title} listens on all addresses without a whitelist',
                            ref=f'service:{svc}', service=svc, port=cfg.get('port')))
        if tls and tls_problem(cert, key) == 'tls_key_mode':
            try:
                mode = oct(os.stat(key).st_mode & 0o777)
            except OSError:
                mode = ''
            word = 'STLS' if svc == 'pop3' else 'STARTTLS'
            out.append(hint('mail_key_mode', svc, f'The TLS key file of {title} is readable by others (not 0600): '
                                                  f'{word} is off', ref='bbs:mail_servers', service=svc, path=key,
                            mode=mode))
        if svc == 'smtp' and not int(cfg.get('day_bl', 0) or 0) and _hint_known('mail_unlimited'):
            # SECURITY>BBS-65 SOLL 6: shown once DEV-Security has the text of the hint
            out.append(hint('mail_unlimited', svc, f'{title} has no day limit for bulletins (day_bl 0)',
                            ref='bbs:mail_servers', service=svc))
        if sec.rule_mode('login_fail') == 'off':
            out.append(hint('mail_no_rule', svc, f'The rule login_fail is off for {title}', ref='rule:login_fail',
                            service=svc))
        return out


def _hint_known(check: str) -> bool:
    try:
        from core.security.setup_check import MAIL_HINTS
    except ImportError:
        return False
    return check in MAIL_HINTS
