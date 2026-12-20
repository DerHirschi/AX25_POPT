"""
JSON API of BBS-Web (DEV-Web W1). Role bbs_user only; a BBS account never gets sysop rights
(user decision H6). Reading the mailbox follows with the BBS read facade (bbs/bbs_web_facade.py).

    GET  /api/session   CSRF token (+ anonymous session)            (server.py)
    POST /api/login     {"call": "MD1ABC", "password": "…"}  -> {"user", "state"} | 401 | 503
    POST /api/logout
    GET  /api/me        -> {"user", "state"}
"""
from web.app import json_response, error_response
from web.auth import RESULT_BUSY, RESULT_OK, STATE_LIMITED, UserDBAccounts, WebAuth

ROLE_BBS_USER = 'bbs_user'
MAX_FIELD = 128


def _field(data: dict, name: str) -> str:
    value = data.get(name) if isinstance(data, dict) else None
    return value if isinstance(value, str) and len(value) <= MAX_FIELD else ''


class BbsApi:
    def __init__(self, listener, accounts=None):
        self.listener = listener
        self.auth = WebAuth(accounts or UserDBAccounts(), listener.security)
        app = listener.app
        app.route('POST', '/api/login', self.login)
        app.route('POST', '/api/logout', self.logout)
        app.route('GET', '/api/me', self.me, role=ROLE_BBS_USER)

    def login(self, req):
        data = req.json() or {}
        result, account = self.auth.login(_field(data, 'call'), _field(data, 'password'), req.ip)
        if result == RESULT_BUSY:
            return error_response(503)
        if result != RESULT_OK:
            return error_response(401)
        token, sess = self.listener.sessions.rotate(req.cookie, account.call, ROLE_BBS_USER)
        sess.data['state'] = account.state
        return json_response({'user': account.call, 'state': account.state, 'csrf': sess.csrf},
                             headers=[self.listener.cookie_header(token)])

    def logout(self, req):
        self.listener.sessions.drop(req.cookie)
        return json_response({'ok': True}, headers=[self.listener.cookie_header('', expire=True)])

    def me(self, req):
        sess = req.session
        return json_response({'user': sess.user, 'state': sess.data.get('state', STATE_LIMITED)})


def install_bbs_api(listener, accounts=None) -> BbsApi:
    if listener.area != 'bbs':
        raise ValueError('BBS API only on the BBS listener')
    return BbsApi(listener, accounts)

