"""
JSON API of System-Web, stage A: read only (user decision 22.12.2026: SYS-Web yes; F5 stage A without C2,
loopback only; stage B actions after DEV-Security).

    POST /api/login     {"call", "password"} -> {"user", "role", "csrf"} | 401 | 503   (sysop: gui_role + gui_pw_hash)
    POST /api/logout
    GET  /api/me        -> {"user", "role", "sections"}
    GET  /api/<section> -> {"available": true, ...} | {"available": false}
         section: overview, ports, conns, mh, bbs, accounts, security, log  (web/sys_facade.py)

Login, backoff and hash slots are the ones of BBS-Web (web/auth.WebAuth), the accounts come from
web/sys_auth.SysAccounts: a BBS account is never sysop. Every logged-in request rechecks the account at
most every SESSION_RECHECK s (server.py): blocked, role taken away or password changed -> session ends.
Every role of GUI_ROLES may read in stage A; nothing here writes.
"""
from core.security.remote_lock import is_remote_locked, lock_generation, refused as remote_lock_refused
from web.api_bbs import _field, _pw_fingerprint
from web.app import error_response, json_response
from web.auth import RESULT_BUSY, RESULT_OK, WebAuth
from web.sys_auth import SysAccounts
from web.sys_facade import SECTIONS, SysFacade

ROLE_SYSOP = 'sysop'


class SysApi:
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
        listener.refuse_proxy_headers = True             # stage A: no reverse proxy in front (SECURITY>WEB-15)
        app = listener.app
        app.route('POST', '/api/login', self.login)
        app.route('POST', '/api/logout', self.logout)
        app.route('GET', '/api/me', self.me, role=ROLE_SYSOP)
        for name in SECTIONS:
            app.route('GET', '/api/' + name, self._reader(name), role=ROLE_SYSOP)

    def login(self, req):
        if is_remote_locked():          # remote lock (KOORDINATION>SECURITY-43 5): no sysop login, nothing checked
            remote_lock_refused('SYS-Web login', req.ip)
            return error_response(403)
        data = req.json() or {}
        result, account = self.auth.login(_field(data, 'call'), _field(data, 'password'), req.ip)
        if result == RESULT_BUSY:
            return error_response(503)
        if result != RESULT_OK:
            return error_response(401)
        token, sess = self.listener.sessions.rotate(req.cookie, account.call, ROLE_SYSOP, req.ip)
        self.listener.security.audit('login', account.call, req.ip)
        sess.data['pwfp'] = _pw_fingerprint(account.pw_hash)
        sess.data['gui_role'] = account.role
        sess.data['rlock_gen'] = lock_generation()
        return json_response({'user': account.call, 'role': account.role, 'csrf': sess.csrf},
                             headers=[self.listener.cookie_header(token)])

    def logout(self, req):
        sess = req.session
        if sess is not None and sess.user:
            self.listener.security.audit('logout', sess.user, req.ip)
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
        return json_response({'user': sess.user, 'role': sess.data.get('gui_role', ''), 'sections': list(SECTIONS)})

    def _reader(self, name: str):
        def read(req):
            refused = self._locked_out(req, 'SYS-Web read')     # at once, not only at the next recheck
            if refused is not None:
                return refused
            data = self.facade.section(name, role=req.session.data.get('gui_role', ''))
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


def install_sys_api(listener, accounts=None, facade=None) -> SysApi:
    return SysApi(listener, accounts, facade)
