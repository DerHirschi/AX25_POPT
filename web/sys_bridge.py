"""
System-Web W1 (PRIO 100, berichte/SKIZZE_SYSWEB_P100.md §3; KOORDINATION release 28.12.): the bridge from the
browser to the facade of the remote GUI. System-Web reads through the same core/ui_port GuiApi as the remote
GUI - role, local_only, net_admin, secret_gate and audit decide there, not here.

    POST /api/ui/query   {"name": "...", "args": {...}, "offset": n}   -> {"ok": true, "view"|"job_id", ...} | 4xx/5xx
    GET  /api/ui/events?seq=&wait=                        -> the event bundle of the login (versions, job_done)
    GET  /api/ui/views                                    -> {"views": [...], "queries": [...]} of this role

- At the System-Web login (web/api_sys.py) the bridge logs in at its own GuiApi with the same call and password
  (checked there once more, the password is not kept). Its token and the two connection keys stay in the server
  session; the browser never sees them, it has only the session cookie.
- Origin is always 'net', also on loopback (KOORDINATION §12 1): the browser is no window in the core's process -
  what only the core's computer may do (net_admin CORE_ONLY) stays shut here too.
- TLS (SECURITY>WEB-77 MUSS 1): the GuiApi of the bridge gets tls of the System-Web listener (web_cfg.uses_tls) and
  clear_net = not tls - also on loopback (a proxy in front would not be seen). So an admin sees unredacted values
  (PRIO 137) only through a System-Web with TLS, or with the local switch N201 gui.secrets_plain on, as the remote
  GUI. A config that cannot be read counts as without TLS (fail closed). The audit names the real tls.
- Events: the page gets only job_done (as a view) and the versions; every other event of the stream is left out,
  so no value goes to the browser that no view shaped.
- W1 reads only: no 'reveal' (400), no 'call' way, no step_up. Writing comes in W2, area by area.
- Only names with a view (web/sys_views FORMATS) are asked (else 404 'view'): the page gets the view's rows of
  text, never the raw value - also in job_done of a slow query (its 'result' becomes 'view'). So a redacted value
  never reaches code in the browser that expects a number (P137).
- Wire size (P131, KOORDINATION: only pages and reloading): an answer over ANSWER_MAX bytes in JSON is never sent
  and never dropped silently - the page gets 413 {"error": "too_large"} and the log a throttled WARNING with the
  name and the size (no content).
- A login of the bridge ends with its System-Web session: logout, a new login of the session, or (tick) a
  session that expired or was dropped. Its own idle_s / max_s are those of the session.
- Every error refuses (fail closed, B-0318): no login at the bridge -> the views say "not available".
"""
import json
import logging
import secrets
import threading

from cfg.log_helpers import log_throttled, safe_text
from cfg.logger_config import logger
from web.app import json_response

ANSWER_MAX = 192 * 1024 + 4096      # JSON bytes of one answer (core/ui_port/queries.RESULT_MAX_BYTES + its frame)
WAIT_MAX = 20.0                     # seconds a long poll of /api/ui/events waits at most (one connection per tab)
MAX_LOGINS = 8                      # bridge logins at the same time (one per call: a new one replaces the old)
VIA = 'sysweb'                      # audit detail of every line the GuiApi of the bridge writes
QUERY_BODY = ('name', 'args', 'offset')     # W1: the only keys of a query body
JOBS_MAX = 64                       # offsets of slow queries waiting for their job_done, per login
PROTO_BODY = ['gui/1']


class _SecurityVia:
    """ the security system for the GuiApi of the bridge: every audit line names via='sysweb' (the remote GUI's
    lines stay apart); everything else is passed through """
    def __init__(self, get_security):
        self._get = get_security

    def __getattr__(self, name):
        target = getattr(self._get(), name)
        if name != 'audit':
            return target

        def audit(*args, **detail):
            detail.setdefault('via', VIA)
            return target(*args, **detail)
        return audit


def _both(first, second):
    """ the password hook of the remote GUI listener and of the bridge (gui.own_password_set); one that raises
    does not stop the other (the fingerprint ends the logins anyway: fail closed) """
    if first is None:
        return second

    def hook(account, client_id):
        for fnc in (first, second):
            try:
                fnc(account, client_id)
            except Exception as ex:     # noqa: BLE001
                logger.warning(f'SYS-Web bridge: password hook failed ({ex.__class__.__name__})')
    return hook


def _secrets_plain_switch():
    """ N201: the local switch gui.secrets_plain, read at each answer as for the remote GUI listener; off when it
    cannot be had (fail closed) """
    try:
        from web.gui_listener import secrets_plain_on
        return secrets_plain_on
    except Exception as ex:     # noqa: BLE001
        log_throttled(logger, logging.WARNING, ('sysweb_secrets_plain', ex.__class__.__name__),
                      f'SYS-Web bridge: switch secrets_plain not readable ({ex.__class__.__name__}) - off')
        return False


def _listener_tls(cfg) -> bool:
    """ does the System-Web listener use TLS; any error: False (then clear_net, fail closed) """
    try:
        from web.web_cfg import uses_tls
        return uses_tls(cfg) is True
    except Exception as ex:     # noqa: BLE001 - fail closed: without TLS, logged
        log_throttled(logger, logging.WARNING, ('sysweb_tls', ex.__class__.__name__),
                      f'SYS-Web bridge: TLS of the listener not readable ({ex.__class__.__name__}) - as without TLS')
        return False


def _get_security():
    from core.security import get_security
    return get_security()


class SysBridge:
    def __init__(self, core, sessions, idle_s: float = 900.0, max_s: float = 12 * 3600.0, api=None,
                 get_security=None, tls: bool = False):
        self.core = core
        self.sessions = sessions                # web/session.SessionStore of the System-Web listener
        self._lock = threading.Lock()
        self._logins = {}                       # sid_hash -> {'token', 'ctl', 'ev', 'call'}
        if api is None and core is not None:
            from core.ui_port import clients
            from core.ui_port.net.api import GuiApi
            sec = _SecurityVia(get_security or _get_security)
            before = clients._PW_HOOK[0]        # one slot in the core: GuiApi() takes it - keep the remote GUI's
            tls = tls is True
            api = GuiApi(core, get_security=lambda: sec, max_gui=MAX_LOGINS, idle_s=idle_s, max_s=max_s,
                         tls=tls, clear_net=not tls, secrets_plain=_secrets_plain_switch())
            clients.set_password_changed_hook(_both(before, api.password_changed))
        self.api = api                          # None: no core (tests of the page) - every view is not available

    # ------------------------------------------------------------------ life of a login
    def open(self, sess, call: str, password: str, ip: str) -> bool:
        """ after a good System-Web login: log in at the GuiApi, attach the event connection. False if not
        possible (the login of System-Web stands; the views then say "not available") """
        if self.api is None:
            return False
        ctl, ev = 'sysweb-c-' + secrets.token_hex(8), 'sysweb-e-' + secrets.token_hex(8)
        try:
            status, answer = self.api.login({'proto': PROTO_BODY, 'call': call, 'password': password}, ctl, ip)
            if status != 200 or not isinstance(answer, dict) or not answer.get('token'):
                logger.info(f'SYS-Web bridge: no facade login for {safe_text(call, 12)} ({status})')
                return False
            token = answer['token']
            status, att = self.api.request('events/attach', token, {'ticket': answer.get('ticket')}, ev, ip)
            if status != 200:
                self.api.request('logout', token, {}, ctl, ip)
                logger.info(f'SYS-Web bridge: event stream not attached ({status})')
                return False
        except Exception as ex:     # noqa: BLE001 - fail closed (B-0318)
            log_throttled(logger, logging.ERROR, ('sysweb_bridge_open', ex.__class__.__name__),
                          f'SYS-Web bridge: facade login failed ({ex.__class__.__name__})')
            return False
        with self._lock:
            self._logins[sess.sid_hash] = {'token': token, 'ctl': ctl, 'ev': ev, 'call': call, 'ip': ip, 'jobs': {},
                                           'queries': [str(n) for n in answer.get('queries') or ()]}
        return True

    def close(self, sess, ip: str = ''):
        """ the System-Web session ends (logout, new login): its bridge login too """
        if sess is None:
            return
        with self._lock:
            entry = self._logins.pop(sess.sid_hash, None)
        self._logout(entry)

    def _logout(self, entry):
        if entry is None or self.api is None:
            return
        try:
            self.api.request('logout', entry['token'], {}, entry['ctl'], entry['ip'])
        except Exception as ex:     # noqa: BLE001 - its idle_s ends it anyway
            log_throttled(logger, logging.WARNING, ('sysweb_bridge_close', ex.__class__.__name__),
                          f'SYS-Web bridge: facade logout failed ({ex.__class__.__name__})')

    def tick(self):
        """ about once a second (tick_hooks): a login whose session expired or was dropped ends; the GuiApi
        sweeps its own (idle, account changed, remote lock) """
        with self._lock:
            gone = [key for key in self._logins if not self.sessions.alive(key)]
            entries = [self._logins.pop(key) for key in gone]
        for entry in entries:
            self._logout(entry)
        if self.api is not None:
            try:
                self.api.tick()
            except Exception as ex:     # noqa: BLE001
                log_throttled(logger, logging.ERROR, ('sysweb_bridge_tick', ex.__class__.__name__),
                              f'SYS-Web bridge: tick failed ({ex.__class__.__name__})')

    def _entry(self, req):
        sess = req.session
        if sess is None:
            return None
        with self._lock:
            return self._logins.get(sess.sid_hash)

    # ------------------------------------------------------------------ the ways
    def query(self, req):
        entry = self._entry(req)
        if entry is None:
            return json_response({'error': 503, 'key': 'facade'}, 503)
        body = req.json()
        if not isinstance(body, dict) or any(key not in QUERY_BODY for key in body):
            return json_response({'error': 400, 'key': 'body'}, 400)      # W1: no reveal, nothing else
        from web.sys_views import FORMATS, PAGE_ROWS, PAGED, render
        name, offset, args = body.get('name'), body.get('offset', 0), body.get('args') or {}
        if not isinstance(name, str) or name not in FORMATS:
            return json_response({'error': 404, 'key': 'view'}, 404)
        if type(offset) is not int or offset < 0:
            return json_response({'error': 400, 'key': 'offset'}, 400)
        if not isinstance(args, dict):
            return json_response({'error': 400, 'key': 'args'}, 400)
        if PAGED.get(name):         # the query pages itself: only this page crosses the facade
            args = dict(args, offset=offset, limit=PAGE_ROWS)
        status, answer = self.api.request('query', entry['token'], {'name': name, 'args': args}, entry['ctl'], req.ip)
        if status == 200 and isinstance(answer, dict):
            if 'value' in answer:
                answer['view'] = render(name, answer.pop('value'), offset)
            elif answer.get('job_id') is not None:
                with self._lock:
                    jobs = entry['jobs']
                    while len(jobs) >= JOBS_MAX:
                        jobs.pop(next(iter(jobs)))
                    jobs[str(answer['job_id'])] = offset
        return self._answer(status, answer, name)

    def events(self, req):
        entry = self._entry(req)
        if entry is None:
            return json_response({'error': 503, 'key': 'facade'}, 503)
        query = _query_dict(req.query)
        try:
            seq = int(query.get('seq', '0'))
            wait = min(max(float(query.get('wait', WAIT_MAX)), 0.0), WAIT_MAX)
        except ValueError:
            return json_response({'error': 400, 'key': 'args'}, 400)
        status, answer = self.api.request('events', entry['token'], {}, entry['ev'], req.ip,
                                          query={'seq': seq, 'wait': wait})
        if status == 200 and isinstance(answer, dict):
            events = [self._event(entry, e) for e in answer.get('events') or ()
                      if isinstance(e, dict) and e.get('kind') == 'job_done']
            # only what a view shaped, and failed jobs (their error text, no value) so the page stops waiting
            answer['events'] = [e for e in events if 'view' in e.get('f', {}) or e.get('f', {}).get('ok') is not True]
        return self._answer(status, answer, 'events')

    def _event(self, entry, event):
        """ a job_done with a result: the view of it, never the raw value (no view: the result is left out) """
        from web.sys_views import render
        fields = event.get('f') if isinstance(event, dict) else None
        if not isinstance(fields, dict) or event.get('kind') != 'job_done' or 'result' not in fields:
            return event
        fields = dict(fields)
        result = fields.pop('result')
        with self._lock:
            offset = entry['jobs'].pop(str(fields.get('id')), 0)
        view = render(str(fields.get('name', '')), result, offset)
        if view is not None:
            fields['view'] = view
        return dict(event, f=fields)

    def views(self, req):
        from web.sys_views import views_for
        entry = self._entry(req)
        role = req.session.data.get('gui_role', '') if req.session is not None else ''
        names = entry['queries'] if entry is not None else []
        return json_response({'available': entry is not None, 'views': views_for(role, names), 'queries': names})

    @staticmethod
    def _answer(status: int, answer, name):
        if not isinstance(answer, dict):
            answer = {'error': 'RuntimeError', 'msg': 'internal error'}
            status = 500
        try:
            body = json.dumps(answer, ensure_ascii=False, separators=(',', ':'))
        except (TypeError, ValueError):
            return json_response({'error': 'RuntimeError', 'msg': 'internal error'}, 500)
        size = len(body.encode('utf-8'))
        if size > ANSWER_MAX:
            log_throttled(logger, logging.WARNING, ('sysweb_too_large', str(name)[:64]),
                          f'SYS-Web bridge: answer of {safe_text(str(name), 64)} too large ({size} bytes, '
                          f'at most {ANSWER_MAX}) - not sent, the page shows it')
            return json_response({'error': 'too_large', 'name': safe_text(str(name), 64), 'size': size}, 413)
        return json_response(answer, status)


def _query_dict(query: str) -> dict:
    from urllib.parse import parse_qs
    query = str(query or '')
    if len(query) > 64:
        return {'seq': 'x'}         # 400
    raw = parse_qs(query, keep_blank_values=True, max_num_fields=2)
    return {key: values[0] for key, values in raw.items() if key in ('seq', 'wait') and len(values) == 1}


def install_bridge(sys_api, core):
    """ routes of the bridge on the System-Web listener; the login and logout of web/api_sys.py call open/close.
    None (the bridge is off, no route, System-Web runs on) without the listener's sessions, app or tick hooks (a
    listener of a test, KOORDINATION>WEB-42); without a core it is there and answers 'not available' """
    listener = sys_api.listener
    sessions = getattr(listener, 'sessions', None)
    app = getattr(listener, 'app', None)
    hooks = getattr(listener, 'tick_hooks', None)
    if sessions is None or app is None or not isinstance(hooks, list):
        logger.info('System-Web: no facade bridge (no listener sessions) - /api/ui/ is off')
        return None
    cfg = getattr(listener, 'cfg', {}) or {}
    bridge = SysBridge(core, sessions, idle_s=float(cfg.get('idle_minutes', 15)) * 60,
                       max_s=float(cfg.get('abs_hours', 12)) * 3600, tls=_listener_tls(cfg))
    app.route('POST', '/api/ui/query', _locked(sys_api, 'query'), role='sysop')
    app.route('GET', '/api/ui/events', _locked(sys_api, 'events'), role='sysop')
    app.route('GET', '/api/ui/views', _locked(sys_api, 'views'), role='sysop')
    hooks.append(lambda: sys_api.bridge is not None and sys_api.bridge.tick())
    return bridge


def _locked(sys_api, way: str):
    """ the remote lock ends the session at once, as every System-Web read (api_sys._locked_out); the bridge of
    sys_api is looked up at each request """
    def run(req):
        refused = sys_api._locked_out(req, 'SYS-Web facade')
        if refused is not None:
            if sys_api.bridge is not None:
                sys_api.bridge.close(req.session, req.ip)
            return refused
        return getattr(sys_api.bridge, way)(req)
    return run
