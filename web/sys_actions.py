"""
System-Web stage B: the frame for actions (B1; sketch DEV-Web/berichte/SKIZZE_SYSWEB_STUFE_B.md §4, §10;
DEV-Security SECURITY>WEB-30, release KOORDINATION R43). Actions come one by one with their own release
(build_registry): B2 bbs_hold_release, B3 bbs_mail_trash (web/sys_actions_bbs.py).

POST /api/act/<name>   {"target": ..., "fp": "..."}   header X-Act: 1 (and X-CSRF as every POST)
     -> {"ok": true, ...} | 4xx/5xx {"error", "key"}
POST /api/sudo         {"password": "..."}            -> {"ok": true} | 401 | 429 | 503

Checks, in this order; each one stops (sketch §4):
 1  switch web.sys.sys_actions on (GUI only, off by default) and ACT_STAGE 'B' in the code, else 404.
    (web/service.SYS_STAGE stays 'A': this computer only, no TLS, no proxy - stage B acts inside that, §10.1)
 2  the peer is loopback, or web.sys.net is on (PRIO 100 W3-2: home - the connection came from a private source -
    or public; TLS alone opens nothing); proxy headers are refused before (stage A W-15), else 403
 3  remote lock: 403 and the session ends (as every SYS-Web request)
 4  Origin and CSRF (server.py), and X-Act: 1 - no plain form post, else 403 'act'
 5  the account fresh from the UserDB (blocked, role, password of the login), not a cache, else 401
 6  role of the session >= role of the action, else 403 'role'
 7  at most ACT_RATE actions per ACT_WINDOW per user, over all his sessions and actions (Security §9 2: one
    budget, the BBS sysop area too), else 429; from the third full window in a row also http_abuse
 8  sudo window: an action with sudo=True needs a password check at most SUDO_WINDOW old (login or /api/sudo),
    else 403 'sudo' (Security §9 4: openings with proof)
 9  target fingerprint: fp of the page == fp(target) now, else 409 'changed' (acting on an old view)
10  rules of the target (action.check -> reason), else 403 'target'
11  run: through the executor (later the core queue, sketch §6); right before the run the remote lock is checked
    once more (Security M3: a lock that came while the action waited refuses it). An exception: 500
    'action_failed', never a half state reported as ok (B-0318)
12  audit of every action, refused ones too: role, call, ip group, action, target (masked), result, reason.
    Refusals at most once per (user, reason) per AUDIT_REFUSED_GAP (Security SOLL: a script must not fill it).
Never in the audit: passwords, texts.
"""
import ipaddress
import threading
import time
from collections import deque
from typing import Callable, NamedTuple, Optional

from cfg.log_helpers import mask_host, safe_text
from core.security.remote_lock import is_remote_locked, refused as remote_lock_refused
from web.app import error_response, json_response
from web.auth import RESULT_BUSY, RESULT_OK
from web.session import ip_group
from web.sys_facade import ROLE_RANK          # one table: viewer < operator < admin
from web.web_cfg import is_loopback

ACT_STAGE = 'B'             # anything else: no action at all, whatever the switch says
ACT_RATE = 10               # actions per user ...
ACT_WINDOW = 60.0           # ... in this many seconds (Security §9 2)
ABUSE_WINDOWS = 3           # full windows in a row -> http_abuse (warns, never bans by itself, N47)
SUDO_WINDOW = 15 * 60.0     # seconds a password check counts for sudo actions (Security §9 4)
AUDIT_REFUSED_GAP = 60.0    # one audit line per (user, reason) and minute for refusals (Security SOLL)
TARGET_MAX = 64             # characters of a target in the audit
USERS_MAX = 256             # users tracked by the rate limit and the audit gap (bounded)


class ActionRefused(Exception):
    """ run() refuses at the last moment (the remote lock came, the target is gone): 403 with this key """
    def __init__(self, key: str):
        super().__init__(key)
        self.key = str(key)[:24]


class Action(NamedTuple):
    """ One action. run(target, ctx) -> dict for the page (no secrets); fp(target) -> str, None = target gone;
        check(target, ctx) -> '' or the reason it is refused. role: least GUI role. sudo: needs the sudo window.
        clean(raw) -> target or None (bad request): the only way a target from the page gets in. """
    name: str
    role: str
    run: Callable
    clean: Callable
    fp: Callable
    check: Callable = lambda target, ctx: ''
    sudo: bool = False
    show: Callable = lambda target: str(target)           # the target as text for the audit (masked by the gate)


class ActionRegistry:
    def __init__(self):
        self._actions = {}

    def register(self, action: Action):
        if not isinstance(action, Action) or action.role not in ROLE_RANK or not action.name.isidentifier():
            raise ValueError('bad action')
        if action.name in self._actions:
            raise ValueError(f'action {action.name} twice')
        self._actions[action.name] = action

    def get(self, name: str) -> Optional[Action]:
        return self._actions.get(name)

    def names(self) -> tuple:
        return tuple(sorted(self._actions))


def build_registry(facade) -> ActionRegistry:
    """ The actions of the running PoPT, each with its own release of DEV-Koordination:
        B2 bbs_hold_release (R43 F3), B3 bbs_mail_trash (R43 F2), B4 sec_unban (R46, plan A3),
        C1 rule_off / rule_off_guarded (R47, plan A7; WEB-41), C2 web_account_down (R47, plan A5 downwards),
        C3 login_unlock (R47). """
    from web import sys_actions_bbs, sys_actions_local, sys_actions_sec
    registry = ActionRegistry()
    sys_actions_bbs.register(registry, facade)
    sys_actions_sec.register(registry, facade)
    sys_actions_local.register(registry, facade)
    return registry


def direct_executor(fn):
    """ Runs fn in the web thread. Fine for actions whose core call is thread safe (security ban/unban, web
        accounts: own locks); others get the core queue (sketch §6, question to DEV-Core) as executor. """
    return fn()


class ActionGate:
    """ The checks 1-12 for every action. api: web.api_sys.SysApi (listener, auth, accounts, _account_ok,
        _locked_out). switch: callable -> bool (web.sys.sys_actions). clock: monotonic. """

    def __init__(self, api, registry: ActionRegistry, switch: Callable, executor: Callable = direct_executor,
                 clock: Callable = time.monotonic):
        self.api = api
        self.registry = registry
        self.switch = switch
        self.executor = executor
        self._clock = clock
        self._lock = threading.Lock()
        self._hits = {}         # user -> deque of times (rate limit over all sessions)
        self._full = {}         # user -> [windows in a row that were full, start of the last full window]
        self._audited = {}      # (user, reason) -> time of the last refusal line

    # ------------------------------------------------------------------ helpers
    def _on(self) -> bool:
        try:
            return ACT_STAGE == 'B' and self.switch() is True
        except Exception:
            return False                                    # fail closed (B-0318)

    @staticmethod
    def _answer(status: int, key: str):
        return json_response({'error': status, 'key': key}, status)

    def _audit(self, req, name: str, target_text: str, result: str, why: str = ''):
        sess = req.session
        user = sess.user if sess is not None else ''
        if result == 'refused':
            now = self._clock()
            with self._lock:
                last = self._audited.get((user, why))
                if last is not None and now - last < AUDIT_REFUSED_GAP:
                    return
                if len(self._audited) >= USERS_MAX * 4:
                    self._audited = {k: t for k, t in self._audited.items() if now - t < AUDIT_REFUSED_GAP}
                self._audited[(user, why)] = now
        role = sess.data.get('gui_role', '') if sess is not None else ''
        self.api.listener.security.audit('sys_action', user, ip_group(req.ip), act=name, role=role,
                                         target=mask_host(target_text) if _looks_like_host(target_text)
                                         else safe_text(target_text, TARGET_MAX),
                                         result=result, why=why)

    def _rate(self, user: str, ip: str) -> bool:
        """ True: one more action of user is allowed now (counts it) """
        now = self._clock()
        abuse = False
        with self._lock:
            hits = self._hits.get(user)
            if hits is None:
                if len(self._hits) >= USERS_MAX:
                    self._hits = {u: h for u, h in self._hits.items() if h and now - h[-1] < ACT_WINDOW}
                    self._full = {u: f for u, f in self._full.items() if u in self._hits}
                hits = self._hits[user] = deque()
            while hits and now - hits[0] >= ACT_WINDOW:
                hits.popleft()
            if len(hits) < ACT_RATE:
                hits.append(now)
                return True
            full = self._full.get(user)
            if full is None or now - full[1] >= 2 * ACT_WINDOW:
                full = self._full[user] = [1, now]
            elif now - full[1] >= ACT_WINDOW:
                full[0] += 1
                full[1] = now
                abuse = full[0] >= ABUSE_WINDOWS
        if abuse:
            self.api.listener.security.abuse(ip, user, 'sys_actions')
        return False

    # ------------------------------------------------------------------ POST /api/act/<name>
    def handle(self, req, name: str):
        action = self.registry.get(name)
        if action is None:                                                         # 1
            return error_response(404)
        refused = self.admit(req, name, action.role)                               # 1-7
        if refused is not None:
            return refused
        sess = req.session
        if action.sudo and self._clock() - float(sess.data.get('auth_at', -1e18)) > SUDO_WINDOW:   # 8
            self._audit(req, name, '', 'refused', 'sudo')
            return self._answer(403, 'sudo')
        return self._target(req, name, action)

    def _net_on(self) -> bool:
        """ W3-2 (review W3-1 B1): a peer outside loopback passes check 2 only while web.sys.net is on (home or
        public) - its source filter (home: private sources only) ran at the connection; TLS alone opens nothing.
        Any error: no """
        try:
            from web.web_cfg import sys_net
            return sys_net(self.api.listener.cfg) != 'off'
        except Exception:       # noqa: BLE001 - fail closed
            return False

    def admit(self, req, name: str, role: str):
        """ the checks 1-7 for a request that changes something: None = go on (counted by the rate limit), else
        the answer. Also the way of the facade bridge (W2, PRIO 100: web/sys_bridge.call / step_up) - one switch,
        one budget and one audit with the actions """
        if not self._on():                                                         # 1
            return error_response(404)
        if not (is_loopback(req.ip) or self._net_on()):                            # 2
            return self._answer(403, 'local')
        refused = self.api._locked_out(req, 'SYS-Web action')                      # 3
        if refused is not None:
            return refused
        sess = req.session
        if req.headers.get('X-Act') != '1':                                        # 4 (CSRF: server.py)
            self._audit(req, name, '', 'refused', 'act')
            return self._answer(403, 'act')
        try:
            fresh = self.api._account_ok(sess.user, sess.data) is True             # 5
        except Exception:
            fresh = False
        if not fresh:
            self.api.listener.sessions.drop(req.cookie)
            self._audit(req, name, '', 'refused', 'account')
            return error_response(401)
        if ROLE_RANK.get(sess.data.get('gui_role', ''), -1) < ROLE_RANK.get(role, len(ROLE_RANK)):   # 6
            self._audit(req, name, '', 'refused', 'role')
            return self._answer(403, 'role')
        if not self._rate(sess.user, req.ip):                                      # 7
            self._audit(req, name, '', 'refused', 'rate')
            return self._answer(429, 'rate')
        return None

    def audit(self, req, name: str, target_text: str, result: str, why: str = ''):
        """ the audit line of an action (refusals at most once per user, reason and AUDIT_REFUSED_GAP) """
        self._audit(req, name, target_text, result, why)

    def _target(self, req, name: str, action: Action):
        sess = req.session
        data = req.json()
        data = data if isinstance(data, dict) else {}
        try:
            target = action.clean(data.get('target'))
        except Exception:
            target = None
        if target is None:
            self._audit(req, name, '', 'refused', 'bad_target')
            return self._answer(400, 'target')
        text = _show(action, target)
        try:
            now_fp = action.fp(target)                                             # 9
        except Exception:
            now_fp = None
        sent_fp = data.get('fp')
        if not isinstance(now_fp, str) or not isinstance(sent_fp, str) or now_fp != sent_fp:
            self._audit(req, name, text, 'refused', 'changed')
            return self._answer(409, 'changed')
        # fp: the core can check it once more under its own lock (C1 rule_api expect)
        ctx = {'user': sess.user, 'role': sess.data.get('gui_role', ''), 'ip': req.ip, 'fp': now_fp}
        try:
            why = action.check(target, ctx) or ''                                 # 10
        except Exception:
            why = 'check_failed'                                                   # fail closed
        if why:
            self._audit(req, name, text, 'refused', str(why)[:32])
            return self._answer(403, 'target')

        def run():                                                                 # 11
            if is_remote_locked():                                                 # M3: once more, at the run
                raise ActionRefused('remote_lock')
            return action.run(target, ctx)
        try:
            result = self.executor(run)
        except ActionRefused as ex:
            if ex.key == 'remote_lock':
                remote_lock_refused('SYS-Web action', req.ip)
            self._audit(req, name, text, 'refused', ex.key)
            return self._answer(403, ex.key)
        except Exception as ex:
            self._audit(req, name, text, 'failed', ex.__class__.__name__[:32])
            return self._answer(500, 'action_failed')
        self._audit(req, name, text, 'ok')                                          # 12
        out = dict(result) if isinstance(result, dict) else {}
        out['ok'] = True
        return json_response(out)

    def available(self, role: str) -> list:
        """ names of the actions a session with role may try now (switch on); [] = the page shows no buttons """
        if not self._on():
            return []
        rank = ROLE_RANK.get(role, -1)
        return [name for name in self.registry.names() if rank >= ROLE_RANK[self.registry.get(name).role]]

    # ------------------------------------------------------------------ POST /api/sudo
    def sudo(self, req):
        """ The password once more for the sudo window: the same WebAuth as the login (backoff, hash slots,
            login_fail to the security system). Only with the switch on; the session stays either way. """
        if not self._on() or not self.registry.names():
            return error_response(404)
        if not (is_loopback(req.ip) or self._net_on()):
            return self._answer(403, 'local')
        refused = self.api._locked_out(req, 'SYS-Web sudo')
        if refused is not None:
            return refused
        data = req.json()
        data = data if isinstance(data, dict) else {}
        password = data.get('password')
        if not isinstance(password, str) or not password or len(password) > 128:
            return self._answer(400, 'password')
        sess = req.session
        result, _account = self.api.auth.login(sess.user, password, req.ip)
        if result == RESULT_BUSY:
            return error_response(503)
        if result != RESULT_OK:
            self._audit(req, 'sudo', '', 'refused', 'password')
            return error_response(401)
        sess.data['auth_at'] = self._clock()
        self.api.listener.security.audit('sys_sudo', sess.user, ip_group(req.ip))
        return json_response({'ok': True})


def _looks_like_host(text: str) -> bool:
    """ an IP or a network as target (a ban): never plain in the audit """
    try:
        ipaddress.ip_network(str(text), strict=False)
        return True
    except ValueError:
        return False


def _show(action: Action, target) -> str:
    try:
        return str(action.show(target))[:200]
    except Exception:
        return '?'


def install_actions(api, registry: ActionRegistry = None, executor: Callable = direct_executor) -> ActionGate:
    """ Routes of stage B: one POST route per registered action (none in B1) and /api/sudo. The switch is read
        on every request from the listener config (GUI change restarts the listener anyway). """
    registry = build_registry(api.facade) if registry is None else registry
    listener = api.listener
    gate = ActionGate(api, registry, lambda: listener.cfg.get('sys_actions') is True, executor)
    app = listener.app
    from web.api_sys import ROLE_SYSOP
    for name in registry.names():
        app.route('POST', '/api/act/' + name, lambda req, _n=name: gate.handle(req, _n), role=ROLE_SYSOP)
    app.route('POST', '/api/sudo', gate.sudo, role=ROLE_SYSOP)
    return gate
