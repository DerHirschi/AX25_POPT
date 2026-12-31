"""
JSON API of System-Web, stage A: read only (user decision 22.12.2026: SYS-Web yes; F5 stage A without C2,
loopback only; stage B actions after DEV-Security).

    POST /api/login     {"call", "password"} -> {"user", "role", "csrf"} | 401 | 503   (sysop: gui_role + gui_pw_hash)
    POST /api/logout
    GET  /api/me        -> {"user", "role", "sections"}
    GET  /api/<section> -> {"available": true, ...} | {"available": false} | 403 {"key": "role"}
         section: overview, ports, conns, mh, accounts, security, rules, rights (admin), log  (web/sys_facade.py)
    GET  /api/bbs/<part> -> the same; part: overview, partners, queue?partner=, hold,
         mail?typ=P|B&before=&subject=&to_call=, bulletin?mid=  (bbs/bbs_web_sysop.py of DEV-BBS, R43 stage A)

Login, backoff and hash slots are the ones of BBS-Web (web/auth.WebAuth), the accounts come from
web/sys_auth.SysAccounts: a BBS account is never sysop. Every logged-in request rechecks the account at
most every SESSION_RECHECK s (server.py): blocked, role taken away or password changed -> session ends.
Every role of GUI_ROLES may read in stage A, except sections with a least role (rights: admin) and BBS parts
with a higher role in the ROLES table of DEV-BBS (403 'role'); nothing here writes.
W1 (PRIO 100, web/sys_bridge.py): /api/ui/query, /api/ui/events, /api/ui/views read through the facade of the remote
GUI (core/ui_port GuiApi, origin net); the login logs in there too, logout and a new login end that login.
Stage B (web/sys_actions.py): POST /api/act/<name> only for registered actions and with the GUI switch
web.sys.sys_actions (B2: bbs_hold_release, admin). /api/me lists the actions the role may use now.
"""
import time

from cfg.logger_config import logger
from core.security.remote_lock import is_remote_locked, lock_generation, refused as remote_lock_refused
from web.api_bbs import _field, _pw_fingerprint
from web.app import error_response, json_response
from web.auth import RESULT_BUSY, RESULT_OK, WebAuth
from web.sys_auth import SysAccounts
from web.sys_facade import BBS_PARTS, ROLE_RANK, SECTIONS, SysFacade

QUERY_MAX = 256             # characters of a query string of the BBS area
_CALL_CHARS = frozenset('ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-/')

ROLE_SYSOP = 'sysop'



def _loopback_or_private(ip) -> bool:
    """ W3-2: loopback or a private source (core.security.private_source); any error: public (fail closed) """
    try:
        from web.web_cfg import is_loopback
        if is_loopback(ip):
            return True
        from core.security.private_source import is_private_source
        return is_private_source(ip) is True
    except Exception:       # noqa: BLE001 - fail closed: counted as public (the audit line is written)
        return False


class SysApi:
    bridge = None       # W1 (PRIO 100): set by install_bridge; the login and logout run without it too

    def __init__(self, listener, accounts=None, facade=None):
        self.listener = listener
        self.accounts = accounts or SysAccounts()
        self.auth = WebAuth(self.accounts, listener.security)
        self.facade = facade if facade is not None else SysFacade()
        listener.account_check = self._account_ok
        # SECURITY N7 (before stage B): a change of role, password or block reaches a sysop session with its next
        # request, not up to SESSION_RECHECK (60 s) later - no hook in UserDB/rights_manager needed, every way of
        # change (GUI, console --set-password/--set-rights, import) counts. One UserDB lookup per request.
        listener.recheck_every = 0.0
        # stage A: no reverse proxy in front (SECURITY>WEB-15); W3-3: with behind_proxy (net on, the service) the
        # proxy headers come from the trusted proxy only (_verify: R18 S6) and must say https (proxy_https)
        listener.refuse_proxy_headers = not listener.cfg.get('behind_proxy')
        # PRIO 100 W3-2 (KOORDINATION 30.12. question 1): web.sys.net - home: private sources only; public without
        # TLS: every source, a second red warning (GUI) and an audit line sysweb_plain_public at each such login
        # (the listener sets private_only / plain_public itself from its config, web/server.py)
        app = listener.app
        app.route('POST', '/api/login', self.login)
        app.route('POST', '/api/logout', self.logout)
        app.route('GET', '/api/me', self.me, role=ROLE_SYSOP)
        for name in SECTIONS:
            app.route('GET', '/api/' + name, self._reader(name), role=ROLE_SYSOP)
        for part in BBS_PARTS:
            app.route('GET', '/api/bbs/' + part, self._bbs_reader(part), role=ROLE_SYSOP)
        # stage B (sketch §4, §10): the frame for actions - routes only for registered actions, all off by default
        from web.sys_actions import install_actions
        self.actions = install_actions(self)
        # W1 (PRIO 100): the bridge to the facade of the remote GUI (web/sys_bridge.py)
        from web.sys_bridge import install_bridge
        try:
            self.bridge = install_bridge(self, getattr(self.facade, 'core', None))
        except Exception as ex:     # noqa: BLE001 - without the bridge System-Web runs on (/api/ui/ off), fail closed
            logger.error(f'System-Web: facade bridge not installed ({ex.__class__.__name__}) - /api/ui/ is off')
            self.bridge = None

    @staticmethod
    def _short_password(account, password) -> bool:
        """ KOORDINATION (SECURITY>KOORDINATION-433, KOORDINATION>WEB-28): an admin logged in with a password
        shorter than the 12 a new one needs (set before the rule). It stays valid; DEV-Rechte's notice asks to
        change it (once per call and day), the page shows a line. Never the password; never stops the login """
        try:
            from UserDB import rights_manager as rm
            rm.note_short_admin_password(account.call, account.role, password)
            return account.role == 'admin' and len(str(password or '')) < rm.GUI_ADMIN_PW_MIN_LEN
        except Exception:       # noqa: BLE001 - only a hint (the helper logs its own failure)
            return False

    def _audit_plain_public(self, call, ip):
        """ W3-2: a login without TLS from a public source (net 'public') - one audit line, never the password """
        if not getattr(self.listener, 'plain_public', False) or _loopback_or_private(ip):
            return
        try:
            self.listener.security.audit('sysweb_plain_public', str(call or '')[:12], ip)
        except Exception as ex:     # noqa: BLE001 - the audit never fails the login
            logger.warning(f'SYS-Web: audit of a plain public login failed ({type(ex).__name__})')

    def login(self, req):
        if is_remote_locked():          # remote lock (KOORDINATION>SECURITY-43 5): no sysop login, nothing checked
            remote_lock_refused('SYS-Web login', req.ip)
            return error_response(403)
        data = req.json() or {}
        password = _field(data, 'password')
        result, account = self.auth.login(_field(data, 'call'), password, req.ip)
        if result == RESULT_BUSY:
            return error_response(503)
        if result != RESULT_OK:
            return error_response(401)
        bridge = self.bridge                            # None: no bridge (a test, W1 not installed)
        if bridge is not None:
            bridge.close(req.session, req.ip)           # W1: the old session's facade login ends with it
        token, sess = self.listener.sessions.rotate(req.cookie, account.call, ROLE_SYSOP, req.ip)
        self.listener.security.audit('login', account.call, req.ip)
        self._audit_plain_public(account.call, req.ip)
        sess.data['pwfp'] = _pw_fingerprint(account.pw_hash)
        sess.data['gui_role'] = account.role
        sess.data['rlock_gen'] = lock_generation()
        sess.data['auth_at'] = time.monotonic()        # the sudo window of stage B starts with the login (§10 4)
        short = self._short_password(account, password)
        facade = bridge.open(sess, account.call, password, req.ip) if bridge is not None else False   # W1
        password = None
        return json_response({'user': account.call, 'role': account.role, 'csrf': sess.csrf, 'pw_short': short,
                              'facade': facade},
                             headers=[self.listener.cookie_header(token)])

    def logout(self, req):
        sess = req.session
        if sess is not None and sess.user:
            self.listener.security.audit('logout', sess.user, req.ip)
        if self.bridge is not None:
            self.bridge.close(sess, req.ip)
        self.listener.sessions.drop(req.cookie)
        return json_response({'ok': True}, headers=[self.listener.cookie_header('', expire=True)])

    def _locked_out(self, req, what: str):
        """ None, or the answer when the remote lock is on or was switched on since this session began: the
            session ends at once (dropped, cookie expired), not only at the next recheck (web review r42 SOLL) """
        sess = req.session
        if not is_remote_locked() and sess is not None and sess.data.get('rlock_gen') == lock_generation():
            return None
        remote_lock_refused(what, req.ip)
        self.listener.sessions.drop(req.cookie)
        resp = error_response(403)
        resp.headers.append(self.listener.cookie_header('', expire=True))
        return resp

    def me(self, req):
        refused = self._locked_out(req, 'SYS-Web me')
        if refused is not None:
            return refused
        sess = req.session
        role = sess.data.get('gui_role', '')
        return json_response({'user': sess.user, 'role': role, 'sections': self.facade.sections_for(role),
                              'actions': self.actions.available(role)})

    def _reader(self, name: str):
        def read(req):
            refused = self._locked_out(req, 'SYS-Web read')     # at once, not only at the next recheck
            if refused is not None:
                return refused
            role = req.session.data.get('gui_role', '')
            if not self.facade.allowed(name, role):
                return json_response({'error': 403, 'key': 'role'}, 403)       # the page shows: not for this role
            data = self.facade.section(name, role=role)
            if not isinstance(data, dict):
                return json_response({'available': False})
            return json_response(dict(data, available=True))
        return read

    def _bbs_reader(self, part: str):
        """ GET /api/bbs/<part>: role from the ROLES table of DEV-BBS (unknown -> 400), arguments checked here
            (wrong -> 400, nothing read), data from the facade or {"available": false}. """
        def read(req):
            refused = self._locked_out(req, 'SYS-Web read')
            if refused is not None:
                return refused
            need = self.facade.bbs_role(part)
            if not need:
                return json_response({'error': 400, 'key': 'part'}, 400)
            if ROLE_RANK.get(req.session.data.get('gui_role', ''), -1) < ROLE_RANK[need]:
                return json_response({'error': 403, 'key': 'role'}, 403)
            args = _bbs_args(part, req.query)
            if args is None:
                return json_response({'error': 400, 'key': 'args'}, 400)
            data = self.facade.bbs(part, args)
            if not isinstance(data, dict):
                return json_response({'available': False})
            return json_response(dict(data, available=True))
        return read

    def _account_ok(self, call: str, data=None) -> bool:
        """ Session recheck: still a sysop with the same role and the password of the login (else 401).
            Remote lock on: every sysop session ends. """
        data = data or {}
        if is_remote_locked() or data.get('rlock_gen') != lock_generation():
            remote_lock_refused('SYS-Web session', call)
            return False
        account = self.accounts.lookup(call)
        if account is None or not account.can_login:
            return False
        data = data or {}
        return data.get('pwfp') == _pw_fingerprint(account.pw_hash) and data.get('gui_role') == account.role


def _bbs_args(part: str, query: str):
    """ The arguments of one BBS part from the query string, or None (bad: 400). Only the names of the part,
        each once; calls A-Z 0-9 - /, numbers as positive int. """
    from urllib.parse import parse_qs
    query = str(query or '')
    if len(query) > QUERY_MAX:
        return None
    try:
        raw = parse_qs(query, keep_blank_values=True, strict_parsing=False, max_num_fields=6)
    except ValueError:
        return None
    allowed = {'queue': ('partner',), 'mail': ('typ', 'before', 'subject', 'to_call'), 'bulletin': ('mid',)}
    names = allowed.get(part, ())
    if any(key not in names or len(values) != 1 for key, values in raw.items()):
        return None
    args = {key: values[0] for key, values in raw.items()}
    for key in ('partner', 'to_call'):
        value = args.get(key, '').strip().upper()
        if len(value) > 12 or not set(value) <= _CALL_CHARS:
            return None
        if key in args:
            args[key] = value
    for key in ('before', 'mid'):
        if key in args:
            value = args[key]
            if not value.isdigit() or len(value) > 12 or int(value) <= 0:
                return None
            args[key] = int(value)
    if part == 'bulletin' and 'mid' not in args:
        return None
    if part == 'mail':
        if args.get('typ') not in ('P', 'B'):
            return None
        subject = args.get('subject', '')
        if len(subject) > 40 or not subject.isprintable():
            return None
    return args


def install_sys_api(listener, accounts=None, facade=None) -> SysApi:
    return SysApi(listener, accounts, facade)
