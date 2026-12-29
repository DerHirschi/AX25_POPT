"""
JSON API of BBS-Web (DEV-Web W1). Role bbs_user only; a BBS account never gets sysop rights
(user decision H6). Reading the mailbox follows with the BBS read facade (bbs/bbs_web_facade.py).

    GET  /api/session   CSRF token (+ anonymous session)            (server.py)
    POST /api/login     {"call": "MD1ABC", "password": "…"}  -> {"user", "state"} | 401 | 503
    POST /api/logout
    GET  /api/me        -> {"user", "state"}
    GET  /api/mail      ?box=P|B&before=<mid>&rubric=<to>&q=<subject part>  -> {items, next, total} (total only on the first page, else null)
    GET  /api/read      ?box=P|B&mid=<mid>                                   -> one mail | 404
    GET  /api/outbox    ?before=<mid>                                        -> {items, next}
    GET  /api/rubrics   -> {rubrics: [{rubric, count}]}
    GET  /api/newcount  -> {new}
    POST /api/register  {"call", "password", "owner": true} -> {"code", "valid", "cmd"} | 400 {"error", "key"}
                        (anonymous; account by radio confirmation, W2 - register.py)
    POST /api/password  {"old", "new"} -> {"ok", "csrf"} | 400 {"error", "key"}  (all sessions of the call end,
                        the caller gets a new one)
Before C2 nothing is written: reading a PN in the web does not mark it read (the BOX R does);
that comes with the C2 commands (W3). Mailbox routes answer 503 until the facade is connected.
"""
import hashlib
import threading
import time
from urllib.parse import parse_qs

from web.app import json_response, error_response
from web.auth import RESULT_BUSY, RESULT_OK, STATE_FULL, STATE_LIMITED, UserDBAccounts, WebAuth, encodable
from web.mail_body import display_body
from web.register import (BOX_COMMAND, REG_BUSY, REG_OK, REG_OFF, REG_WAIT, TARGET_WEB, TARGETS, Registrations,
                          set_active)
from web.text import decode_addr, decode_line, decode_radio

ROLE_BBS_USER = 'bbs_user'
MAX_FIELD = 128


def _pw_fingerprint(pw_hash: str) -> str:
    """ Short fingerprint of the stored hash for the session (never the hash itself). """
    return hashlib.sha256(str(pw_hash or '').encode('utf-8', 'replace')).hexdigest()[:16]


def _field(data: dict, name: str) -> str:
    """ Text field of the JSON body: str up to MAX_FIELD that is valid UTF-8, else '' (a lone surrogate
    never reaches the hash code, R20b W-S1). """
    value = data.get(name) if isinstance(data, dict) else None
    return value if isinstance(value, str) and len(value) <= MAX_FIELD and encodable(value) else ''


def _query(req) -> dict:
    try:
        raw = parse_qs(req.query or '', keep_blank_values=False, max_num_fields=10)
    except ValueError:
        return {}
    return {key: values[0] for key, values in raw.items() if values}


def _int(value) -> int:
    value = str(value or '')
    return int(value) if value.isascii() and value.isdigit() and len(value) <= 12 else 0


# token buckets per web user (key, per second, burst) - SECURITY>WEB-23 W5; per user, not per session, so
# 8 sessions or a new login bring no fresh bucket (SECURITY>WEB-24 S3)
DB_SCAN = ('bbs_scan', 0.5, 10)     # subject search, rubric list, rubric counts: LIKE / full scans
DB_READ = ('bbs_read', 2.0, 20)     # pages of the box, reading a mail, the outbox
DB_COUNT = ('bbs_count', 0.5, 20)   # the new-mail counter (polled; loose, W-24 NIT)
BUCKETS_MAX = 2000                  # (user, kind) entries kept; full (idle) ones are dropped first

class BbsApi:
    def __init__(self, listener, accounts=None, facade=None, notify=None, clock=time.monotonic):
        self.listener = listener
        self._clock = clock
        self._lock = threading.Lock()
        self._buckets = {}              # (user, kind) -> (tokens, time of last use)
        accounts = accounts or UserDBAccounts()
        self.auth = WebAuth(accounts, listener.security)
        self.facade = facade
        cfg = getattr(listener, 'cfg', None) or {}
        self.registrations = Registrations(accounts, listener.security, notify=notify, slots=self.auth.slots,
                                           on_change=self._account_changed,
                                           on_change_failed=getattr(listener, 'recheck_user', None),
                                           enabled=cfg.get('reg_radio', True),
                                           approve=cfg.get('reg_approve', True))
        self.accounts = accounts
        self.converse = False                           # set by web/service.py when the converse is installed
        self.aprs_map = False                           # set by web/service.py when the APRS map is installed
        self.mail_api = None                            # web/api_mail.MailApi, set by web/service.py
        listener.account_check = self._account_ok       # blocked/switched off -> sessions end (W-N5)
        app = listener.app
        app.route('POST', '/api/login', self.login)
        app.route('POST', '/api/logout', self.logout)
        app.route('GET', '/api/me', self.me, role=ROLE_BBS_USER)
        app.route('GET', '/api/mail', self.mail, role=ROLE_BBS_USER)
        app.route('GET', '/api/read', self.read, role=ROLE_BBS_USER)
        app.route('GET', '/api/outbox', self.outbox, role=ROLE_BBS_USER)
        app.route('GET', '/api/rubrics', self.rubrics, role=ROLE_BBS_USER)
        app.route('GET', '/api/newcount', self.newcount, role=ROLE_BBS_USER)
        app.route('POST', '/api/register', self.register)
        app.route('POST', '/api/password', self.password, role=ROLE_BBS_USER)

    def login(self, req):
        data = req.json() or {}
        result, account = self.auth.login(_field(data, 'call'), _field(data, 'password'), req.ip)
        if result == RESULT_BUSY:
            return error_response(503)
        if result != RESULT_OK or not self._login_allowed(account, req):
            return error_response(401)
        token, sess = self.listener.sessions.rotate(req.cookie, account.call, ROLE_BBS_USER, req.ip)
        self.listener.security.audit('login', account.call, req.ip)
        sess.data['pwfp'] = _pw_fingerprint(account.pw_hash)
        sess.data['state'] = account.state
        sess.data['enc'] = account.encoding
        return json_response({'user': account.call, 'state': account.state, 'csrf': sess.csrf},
                             headers=[self.listener.cookie_header(token)])

    def _login_allowed(self, account, req) -> bool:
        """ after the password check: True here; the radio listener refuses admin rights (web/radio_bbs.py) """
        return True

    def logout(self, req):
        sess = req.session
        if sess is not None and sess.user:
            self.listener.security.audit('logout', sess.user, req.ip)
        self.listener.sessions.drop(req.cookie)
        return json_response({'ok': True}, headers=[self.listener.cookie_header('', expire=True)])

    def me(self, req):
        sess = req.session
        state = sess.data.get('state', STATE_LIMITED)
        # converse tab only with the switch on and a full account (PRIO 42; limited never, no read-only mode)
        return json_response({'user': sess.user, 'state': state,
                              'converse': bool(self.converse) and state == STATE_FULL,
                              'aprs_map': bool(self.aprs_map),     # PRIO 66: read-only accounts too
                              'mail': self._mail_flags(state)})

    def _mail_flags(self, state) -> dict:
        """ What the page offers (the server checks again on every write): webmail stages 2/3. """
        full = state == STATE_FULL and self.mail_api is not None
        sw = self.mail_api.switches() if full else {}
        return {'manage': full, 'send': full and sw.get('send', False),
                'send_bulletins': full and sw.get('send_bulletins', False)}


    # ------------------------------------------------------------------ account (W2)
    def _account_changed(self, call: str):
        """ Password or state changed: every web session of the call ends (also a stolen one). """
        self.listener.sessions.drop_user(call)

    def _account_ok(self, call: str, data=None) -> bool:
        """ Session recheck (server, every SESSION_RECHECK s): account still usable, and - with the session
        data - still the password of the login. A password change ends old sessions here even if ending
        them at once failed (CLEANUP>WEB-2 B10). """
        account = self.accounts.lookup(call)
        if account is None or not account.can_login:
            return False
        data = data or {}
        if data.get('pwfp') not in (None, _pw_fingerprint(account.pw_hash)):
            return False                                    # password changed since this login
        return data.get('state') in (None, account.state)  # state changed (sysop): log in again

    def register(self, req):
        data = req.json() or {}
        owner = data.get('owner') if isinstance(data, dict) else None
        target = data.get('target', TARGET_WEB) if isinstance(data, dict) else TARGET_WEB    # PRIO 175: 'telnet'
        result, key, code, valid = self.registrations.start(_field(data, 'call'), _field(data, 'password'),
                                                            owner is True, req.ip,
                                                            target=target if target in TARGETS else '?')
        if result == REG_OK:
            return json_response({'code': code, 'valid': valid, 'cmd': BOX_COMMAND + ' ' + code})
        if result == REG_BUSY:
            return error_response(503)
        if result == REG_WAIT:
            return error_response(429)
        if result == REG_OFF:
            return error_response(404)
        return json_response({'error': 400, 'key': key or result}, 400)

    def password(self, req):
        data = req.json() or {}
        sess = req.session
        err = self.registrations.change_password(sess.user, _field(data, 'old'), _field(data, 'new'), req.ip,
                                                 session=sess.sid_hash)
        if err in ('busy', 'error'):
            # 'error': user DB not writable - temporary for the user, the log has the details (R21c NIT)
            return error_response(503)
        if err:
            return json_response({'error': 400, 'key': err}, 400)
        state, enc = sess.data.get('state', STATE_LIMITED), sess.data.get('enc', '')
        token, new = self.listener.sessions.rotate(req.cookie, sess.user, ROLE_BBS_USER, req.ip)
        account = self.accounts.lookup(sess.user)
        new.data['pwfp'] = _pw_fingerprint(account.pw_hash if account is not None else '')
        new.data['state'] = state
        new.data['enc'] = enc
        return json_response({'ok': True, 'csrf': new.csrf}, headers=[self.listener.cookie_header(token)])

    # ------------------------------------------------------------------ mailbox (read only, W1)
    def _bucket(self, sess, key: str, rate: float, burst: int) -> bool:
        """ Token bucket per user: the BBS DB lock is shared with the forward, so neither searches nor fast
        reading may keep it busy (SECURITY>WEB-23 W5), and further sessions of the user share it (W-24 S3) """
        now = self._clock()
        slot = (sess.user, key)
        with self._lock:
            tokens, last = self._buckets.pop(slot, (float(burst), now))
            tokens = min(float(burst), tokens + (now - last) * rate)
            ok = tokens >= 1
            self._buckets[slot] = (tokens - 1 if ok else tokens, now)      # newest last
            if len(self._buckets) > BUCKETS_MAX:
                self._trim(now)
            return ok

    def _trim(self, now: float):
        """ under _lock: drop entries idle long enough to be full again, then the oldest """
        idle = max(b / r for _k, r, b in (DB_SCAN, DB_READ, DB_COUNT))
        for slot in [s for s, (_t, last) in self._buckets.items() if now - last > idle]:
            del self._buckets[slot]
        while len(self._buckets) > BUCKETS_MAX:
            del self._buckets[next(iter(self._buckets))]

    def _item(self, item: dict, enc: str) -> dict:
        ret = {
            'mid': item.get('mid'),
            'from': decode_addr(item.get('from_call'), enc, 12),          # address fields: printable ASCII only
            'from_bbs': decode_addr(item.get('from_bbs'), enc, 40),       # (BBS>WEB-10, TESTWACHE>BBS-3)
            'to': decode_addr(item.get('to_call'), enc, 12),
            'to_bbs': decode_addr(item.get('to_bbs'), enc, 40),
            'subject': decode_line(item.get('subject'), enc, 100),
            'time': decode_line(item.get('time'), enc, 30),
        }
        if 'bid' in item:                               # webmail stage 1: shown in the reading pane
            ret['bid'] = decode_addr(item.get('bid'), enc, 12)
        for key in ('size', 'new', 'state'):
            if key in item:
                ret[key] = item[key]
        return ret

    def mail(self, req):
        if self.facade is None:
            return error_response(503)
        q = _query(req)
        box = q.get('box', 'P')
        if box not in ('P', 'B'):
            return error_response(400)
        scan = bool(q.get('q')) or (box == 'B' and bool(q.get('rubric')))
        if not self._bucket(req.session, *(DB_SCAN if scan else DB_READ)):
            return error_response(429)
        enc = req.session.data.get('enc', '')
        res = self.facade.list(req.session.user, box, before_id=_int(q.get('before')) or None,
                               rubric=q.get('rubric') if box == 'B' else None, subject=q.get('q'))
        items = [self._item(i, enc) for i in res['items']]
        if box == 'B':      # pms_in_msg.new is one flag per mail, not per reader (PLAN_WEB B1): never shown for BL
            for item in items:
                item.pop('new', None)
        return json_response({'items': items, 'next': res['next'], 'total': res['total']})

    def read(self, req):
        if self.facade is None:
            return error_response(503)
        q = _query(req)
        box = q.get('box', 'P')
        mid = _int(q.get('mid'))
        if box not in ('P', 'B') or not mid:
            return error_response(400)
        if not self._bucket(req.session, *DB_READ):
            return error_response(429)
        item = self.facade.read(req.session.user, box, mid)
        if item is None:
            return error_response(404)
        enc = req.session.data.get('enc', '')
        ret = self._item(item, enc)
        ret['rx_time'] = decode_line(item.get('rx_time'), enc, 30)
        ret['header'] = decode_radio(item.get('header'), enc)[:4096]
        # U5 (a): old mails with the text in the header column (display only, BBS>WEB-11)
        ret['text'] = decode_radio(display_body(item.get('header'), item.get('msg'), item.get('subject')), enc)
        return json_response(ret)

    def outbox(self, req):
        if self.facade is None:
            return error_response(503)
        if not self._bucket(req.session, *DB_READ):
            return error_response(429)
        enc = req.session.data.get('enc', '')
        res = self.facade.outbox(req.session.user, before_id=_int(_query(req).get('before')) or None)
        return json_response({'items': [self._item(i, enc) for i in res['items']], 'next': res['next']})

    def rubrics(self, req):
        if self.facade is None:
            return error_response(503)
        if not self._bucket(req.session, *DB_SCAN):
            return error_response(429)
        return json_response({'rubrics': [{'rubric': decode_line(r['rubric'], '', 12), 'count': r['count']}
                                          for r in self.facade.rubrics()]})

    def newcount(self, req):
        if self.facade is None:
            return error_response(503)
        if not self._bucket(req.session, *DB_COUNT):
            return error_response(429)
        return json_response({'new': self.facade.new_count(req.session.user)})


def install_bbs_api(listener, accounts=None, facade=None, notify=None) -> BbsApi:
    """ notify(call, event, info): PN to the owner of a web account (DEV-BBS); None = audit only.
    The registrations become the active ones for the BOX command WEBCODE <code> (register.confirm_code). """
    if listener.area != 'bbs':
        raise ValueError('BBS API only on the BBS listener')
    api = BbsApi(listener, accounts, facade, notify)
    set_active(api.registrations)
    return api

