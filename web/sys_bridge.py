"""
System-Web W1 (PRIO 100, berichte/SKIZZE_SYSWEB_P100.md §3; KOORDINATION release 28.12.): the bridge from the
browser to the facade of the remote GUI. System-Web reads through the same core/ui_port GuiApi as the remote
GUI - role, local_only, net_admin, secret_gate and audit decide there, not here.

    POST /api/ui/query   {"name": "...", "args": {...}, "offset": n}   -> {"ok": true, "view"|"job_id", ...} | 4xx/5xx
    GET  /api/ui/events?seq=&wait=                        -> the event bundle of the login (versions, job_done)
    GET  /api/ui/views                                    -> {"views": [...], "queries": [...], "calls": [...]}
    POST /api/ui/call    {"name": "...", "args": {...}}   -> {"ok": true, "job_id": n} | 4xx/5xx   (W2)
    POST /api/ui/step_up {"password": "..."}              -> {"ok": true} | 4xx/5xx                (W2)
    GET  /api/ui/commands?area=bbs                        -> {"area", "commands": [describe(...)]}   (W2-1)
    GET  /api/ui/form?form=web                            -> {"form", "title", "version", "fields"} (W2)
    POST /api/ui/form    {"form", "version", "changes": {path: value}} -> {"ok": true, "job_id"} | 4xx (W2)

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
- W2 (sketch §5): the way 'call' sends a facade command, only one of CALLS - the commands a page of System-Web
  has a form or button for, added area by area with Security. Before the facade it passes the checks 1-7 of the
  ActionGate (web/sys_actions.admit): the switch web.sys.sys_actions (GUI only, off by default), loopback only,
  remote lock, X-Act and CSRF, the account fresh from the UserDB, the role, the one action budget per user; the
  audit line sys_action names it 'ui:<name>' and only the area (never a value). The facade then decides as for
  the remote GUI (role, net_admin, step-up, notices of after_dispatch, its own audit). Its job_done comes to the
  page with name, ok and the error text, never the raw result: a command with result=True (W2-2) sends its
  result (redacted by the facade for the net) only as rows of text (sys_views.areas.RESULT_VIEW).
- W2-1 (PLAN_P100_W2W3_R83, KOORDINATION 30.12.): besides CALLS the way 'call' takes every command of the login's
  catalog (web/sys_cmds.catalog: what its facade login offered, commands.names_for('net', role), minus the
  interactive streams and cfg.*), with the command's own least role for check 6 - no table of rights here. The
  facade decides again (net_admin CORE_ONLY, REMOTE_SYSTEM without gui.remote_system, step-up, its audit). The
  views list the areas of the catalog, /api/ui/commands the forms of one area (types from the argument check).
- Step-up instead of sudo (sketch §5 W2): when the facade answers 403 StepUpRequired the page asks for the
  password and sends it to /api/ui/step_up; the facade checks it like a login (brake, audit step_up with
  via=sysweb). The password is not kept. Same checks 1-7 as a call.
- No 'reveal' (400): secrets are not shown in System-Web (W2 forms send only the changed paths, never a mark '***').
- Settings forms (W2, web/sys_forms.py): the fields from the config schema, the values through the facade
  (sys_forms.READ, redacted). A save sends only the changed paths; the bridge checks them (schema group, validate,
  no secret, no redacted field, the form's rule 'off' / 'down' / 'fixed'), reads the area again, refuses when its
  version is not the one of the page (409 'changed') and sends cfg.patch of only those paths with that
  base_version (never a mark '***'; CORE-158) - the same checks 1-7 and the same audit as a call ('ui:cfg.patch',
  the area).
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
CALL_BODY = ('name', 'args')        # W2: the only keys of a call body (no reveal)
# W2: the facade commands a page of System-Web sends, with the least GUI role of its page (the facade checks the
# role again). Added area by area, each with Security (KOORDINATION: every new use of the facade by post)
# The one config write of System-Web (KOORDINATION>WEB-44): never written here - sent as a facade command (admitted by
# the ActionGate, checked by the core's net admin rules and its step-up); the guards of the tests allow this one
# name at this one place only (the routing guards of the tests: no config write in web/)
FORM_COMMAND = 'cfg.patch'
CALLS = {
    FORM_COMMAND: 'admin',          # settings form of an area: only the changed paths, base_version (W2 Web)
}
CALL_TARGET_KEYS = ('area', 'call', 'name')   # the args shown in the audit (names only, _target_text; never values)
TARGET_MAX = 32                     # characters of a target name in the audit
PASSWORD_MAX = 256
FORM_BODY = ('form', 'version', 'changes')      # W2: the only keys of a form save
ROW_BODY = ('query', 'act', 'key', 'fp', 'offset')  # W2-3: the only keys of a row action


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
                 get_security=None, tls: bool = False, gate=None):
        self.core = core
        self.sessions = sessions                # web/session.SessionStore of the System-Web listener
        self._lock = threading.Lock()
        self._logins = {}                       # sid_hash -> {'token', 'ctl', 'ev', 'call'}
        self.gate = gate                        # W2: the ActionGate of stage B (checks 1-7, audit); None: no call
        self.tls = tls is True                  # W3-1: the listener speaks TLS - an admin sees addresses plain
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
                                           'calls': {}, 'queries': [str(n) for n in answer.get('queries') or ()],
                                           'commands': ([str(n) for n in answer['commands']]
                                                        if isinstance(answer.get('commands'), list) else None)}
            self._logins[sess.sid_hash]['catalog'] = frozenset(_catalog(answer.get('commands')))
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
        from web.sys_views import ALIASES, FORMATS, PAGE_ROWS, PAGED, render
        name, offset, args = body.get('name'), body.get('offset', 0), body.get('args') or {}
        if not isinstance(name, str) or name not in FORMATS:
            return json_response({'error': 404, 'key': 'view'}, 404)
        if type(offset) is not int or offset < 0:
            return json_response({'error': 400, 'key': 'offset'}, 400)
        if not isinstance(args, dict):
            return json_response({'error': 400, 'key': 'args'}, 400)
        real = name
        if name in ALIASES:         # W2-5: the page sends only the cursor of the core; the rest is the bridge's
            args = _alias_args(name, args)
            if args is None:
                return json_response({'error': 400, 'key': 'args'}, 400)
            real = ALIASES[name][0]
        if PAGED.get(name):         # the query pages itself: only this page crosses the facade
            args = dict(args, offset=offset, limit=PAGE_ROWS)
        status, answer = self.api.request('query', entry['token'], {'name': real, 'args': args}, entry['ctl'], req.ip)
        if status == 200 and isinstance(answer, dict):
            if 'value' in answer:
                value = answer.pop('value')
                answer['view'] = self._with_acts(render(name, value, offset, plain=self._plain(req)), name, value,
                                                 offset, self._row_allowed(req, entry, name))
            elif answer.get('job_id') is not None:
                allowed = self._row_allowed(req, entry, name)
                with self._lock:
                    jobs = entry['jobs']
                    while len(jobs) >= JOBS_MAX:
                        jobs.pop(next(iter(jobs)))
                    jobs[str(answer['job_id'])] = (offset, allowed, name, self._plain(req))
        return self._answer(status, answer, name)

    def _plain(self, req) -> bool:
        """ W3-1 (user decision, KOORDINATION 30.12.): addresses plain only for an admin on a TLS listener """
        try:
            return self.tls is True and req.session.data.get('gui_role') == 'admin'
        except Exception:       # noqa: BLE001 - fail closed: masked
            return False

    # ------------------------------------------------------------------ W2-3 row actions
    def _row_allowed(self, req, entry, name) -> frozenset:
        """ the commands of the row actions of query name this session may try now (calls_for) """
        from web.sys_views import ROW_ACTS
        if name not in ROW_ACTS:
            return frozenset()
        calls = set(self.calls_for(req, entry))
        return frozenset(a.command for a in ROW_ACTS[name][1] if a.command in calls)

    @staticmethod
    def _with_acts(view, name, value, offset, allowed):
        """ the view with its row actions (key, fingerprint, ids per row) - none if the rows cannot be read """
        if not isinstance(view, dict) or not allowed:
            return view
        from web.sys_views import row_acts
        try:
            acts = row_acts(name, value, offset, allowed)
        except Exception as ex:     # noqa: BLE001 - fail closed: the table without actions
            log_throttled(logger, logging.ERROR, ('sysweb_row_acts', ex.__class__.__name__),
                          f'SYS-Web bridge: row actions of {safe_text(str(name), 64)} not built '
                          f'({ex.__class__.__name__})')
            return view
        if acts and len(acts.get('row_acts', ())) == len(view.get('rows', ())):
            view = dict(view, **acts)
        return view

    def row(self, req):
        """ POST: a row action - the row is read again through the facade; gone or redacted: 403 'target',
        changed since the page showed it (fingerprint): 409 'changed'; then the command through _send """
        from web.sys_views import PAGE_ROWS, PAGED, ROW_ACTS, row_target
        gate = self.gate
        body = req.json()
        query = body.get('query') if isinstance(body, dict) else None
        act_id = body.get('act') if isinstance(body, dict) else None
        spec = ROW_ACTS.get(query) if isinstance(query, str) else None
        act = next((a for a in spec[1] if a.id == act_id), None) if spec is not None else None
        role = self._role_of(req, act.command) if (act is not None and gate is not None) else None
        if role is None:
            if gate is not None:
                gate.audit(req, 'ui:?', 'row=' + _target_text(query), 'refused', 'unknown')
            return json_response({'error': 404, 'key': 'call'}, 404)
        name = 'ui:' + act.command
        refused = gate.admit(req, name, role)
        if refused is not None:
            return refused
        offset = body.get('offset', 0)
        if any(k not in ROW_BODY for k in body) or not isinstance(body.get('key'), dict) \
                or not isinstance(body.get('fp'), str) or len(body['fp']) > 64 \
                or type(offset) is not int or offset < 0:
            gate.audit(req, name, '', 'refused', 'body')
            return json_response({'error': 400, 'key': 'body'}, 400)
        entry = self._entry(req)
        if entry is None:
            return json_response({'error': 503, 'key': 'facade'}, 503)
        args = {'offset': offset, 'limit': PAGE_ROWS} if PAGED.get(query) else {}
        try:
            status, answer = self.api.request('query', entry['token'], {'name': query, 'args': args}, entry['ctl'],
                                              req.ip)
        except Exception as ex:     # noqa: BLE001 - fail closed
            gate.audit(req, name, 'row=' + _target_text(query), 'failed', ex.__class__.__name__[:32])
            return json_response({'error': 500, 'key': 'row'}, 500)
        if status != 200 or not isinstance(answer, dict) or 'value' not in answer:
            gate.audit(req, name, 'row=' + _target_text(query), 'refused', 'read')
            if status == 200:       # a slow read (job): no row action on it
                return json_response({'error': 503, 'key': 'row'}, 503)
            return self._answer(status, answer, query)
        act, cmd_args, err = row_target(query, answer['value'], offset, act_id, body['key'], body['fp'])
        if err is not None:
            gate.audit(req, name, 'row=' + _target_text(query), 'refused', err[1])
            return json_response({'error': err[0], 'key': err[1]}, err[0])
        return self._send(req, entry, act.command, cmd_args)

    def call(self, req):
        """ W2: one facade command of CALLS or of the login's catalog (W2-1), after the ActionGate checks 1-7 """
        gate = self.gate
        body = req.json()
        name = body.get('name') if isinstance(body, dict) else None
        role = self._role_of(req, name) if gate is not None else None
        if role is None:
            if gate is not None:
                # W2-1 review C5: audited, at most once per user and AUDIT_REFUSED_GAP (the gate throttles by
                # user and reason); the name only through _target_text (else '?')
                gate.audit(req, 'ui:?', 'name=' + _target_text(name), 'refused', 'unknown')
            return json_response({'error': 404, 'key': 'call'}, 404)
        act = 'ui:' + name
        refused = gate.admit(req, act, role)
        if refused is not None:
            return refused
        args = body.get('args', {})
        if any(key not in CALL_BODY for key in body) or not isinstance(args, dict):
            gate.audit(req, act, '', 'refused', 'body')
            return json_response({'error': 400, 'key': 'body'}, 400)
        entry = self._entry(req)
        if entry is None:
            return json_response({'error': 503, 'key': 'facade'}, 503)
        return self._send(req, entry, name, args)

    def _send(self, req, entry, name: str, args: dict):
        """ one admitted facade command: its job is remembered for the page's job_done, the audit names it """
        gate = self.gate
        act = 'ui:' + name
        target = ' '.join(f'{k}={_target_text(args.get(k))}' for k in CALL_TARGET_KEYS if k in args)
        try:
            status, answer = self.api.request('call', entry['token'], {'name': name, 'args': args}, entry['ctl'],
                                              req.ip)
        except Exception as ex:     # noqa: BLE001 - fail closed, audited
            gate.audit(req, act, target, 'failed', ex.__class__.__name__[:32])
            return json_response({'error': 500, 'key': 'call'}, 500)
        if status == 200 and isinstance(answer, dict) and answer.get('job_id') is not None:
            with self._lock:
                calls = entry['calls']
                while len(calls) >= JOBS_MAX:
                    calls.pop(next(iter(calls)))
                calls[str(answer['job_id'])] = name
            gate.audit(req, act, target, 'sent')
            return self._answer(200, {'ok': True, 'job_id': answer['job_id']}, name)
        why = answer.get('error') if isinstance(answer, dict) and isinstance(answer.get('error'), str) else status
        gate.audit(req, act, target, 'refused', str(why)[:32])
        return self._answer(status, answer, name)

    # ------------------------------------------------------------------ W2 settings forms
    def _read_area(self, req, entry, area: str):
        """ (area answer {area, version, value}, None) through the facade, or (None, the answer for the page) """
        from web.sys_forms import READ
        try:
            status, answer = self.api.request('query', entry['token'], {'name': READ, 'args': {'area': area}},
                                              entry['ctl'], req.ip)
        except Exception as ex:     # noqa: BLE001 - fail closed
            log_throttled(logger, logging.ERROR, ('sysweb_form_read', ex.__class__.__name__),
                          f'SYS-Web bridge: form read failed ({ex.__class__.__name__})')
            return None, json_response({'error': 500, 'key': 'form'}, 500)
        got = answer.get('value') if status == 200 and isinstance(answer, dict) else None
        if not isinstance(got, dict) or not isinstance(got.get('version'), int) \
                or not isinstance(got.get('value'), dict):
            if status == 200:       # a slow read (job) or another shape: not for a form
                return None, json_response({'error': 503, 'key': 'form'}, 503)
            return None, self._answer(status, answer, READ)
        return got, None

    def form(self, req):
        """ GET: the fields of a form with the values of the facade; 'writable': the page may offer saving """
        from web.sys_forms import FORMS, form_fields
        entry = self._entry(req)
        if entry is None:
            return json_response({'error': 503, 'key': 'facade'}, 503)
        name = _form_name(req.query)
        if name not in FORMS:
            return json_response({'error': 404, 'key': 'form'}, 404)
        got, refused = self._read_area(req, entry, FORMS[name][0])
        if refused is not None:
            return refused
        try:
            fields = form_fields(name, got['value'])
        except Exception as ex:     # noqa: BLE001 - fail closed: no form
            log_throttled(logger, logging.ERROR, ('sysweb_form_fields', ex.__class__.__name__),
                          f'SYS-Web bridge: form {name} not built ({ex.__class__.__name__})')
            return json_response({'error': 500, 'key': 'form'}, 500)
        return self._answer(200, {'ok': True, 'form': name, 'title': FORMS[name][2], 'version': got['version'],
                                  'fields': fields, 'writable': FORM_COMMAND in self.calls_for(req, entry)}, name)

    def form_save(self, req):
        """ POST: the changed fields of a form -> cfg.patch of those paths with the version the page showed """
        from web import sys_forms
        gate = self.gate
        if gate is None or FORM_COMMAND not in CALLS:
            return json_response({'error': 404, 'key': 'call'}, 404)
        refused = gate.admit(req, 'ui:' + FORM_COMMAND, CALLS[FORM_COMMAND])
        if refused is not None:
            return refused
        body = req.json()
        if not isinstance(body, dict) or any(key not in FORM_BODY for key in body) \
                or body.get('form') not in sys_forms.FORMS or type(body.get('version')) is not int:
            gate.audit(req, 'ui:' + FORM_COMMAND, '', 'refused', 'body')
            return json_response({'error': 400, 'key': 'body'}, 400)
        name = body['form']
        area = sys_forms.FORMS[name][0]
        entry = self._entry(req)
        if entry is None:
            return json_response({'error': 503, 'key': 'facade'}, 503)
        got, refused = self._read_area(req, entry, area)
        if refused is not None:
            return refused
        if got['version'] != body['version']:
            gate.audit(req, 'ui:' + FORM_COMMAND, 'area=' + area, 'refused', 'changed')
            return json_response({'error': 409, 'key': 'changed'}, 409)
        checked, err = sys_forms.check(name, got['value'], body.get('changes'))
        if err is not None:
            status, key, path = err
            gate.audit(req, 'ui:' + FORM_COMMAND, 'area=' + area, 'refused', key)
            return json_response({'error': status, 'key': key, 'path': path}, status)
        if not checked:
            return json_response({'ok': True, 'unchanged': True})
        try:
            changes = sys_forms.patch_changes(name, checked)
        except ValueError:          # fail closed: never a mark '***' or a foreign path to the core
            gate.audit(req, 'ui:' + FORM_COMMAND, 'area=' + area, 'refused', 'rule')
            return json_response({'error': 403, 'key': 'rule', 'path': ''}, 403)
        args = {'area': area, 'changes': changes, 'base_version': got['version']}
        if isinstance(got.get('epoch'), str):
            args['epoch'] = got['epoch']    # PRIO 172: from the net cfg.patch needs the epoch of the area read
        return self._send(req, entry, FORM_COMMAND, args)

    def step_up(self, req):
        """ W2: the password once more for the facade's step-up (sketch §5: step-up instead of sudo) """
        gate = self.gate
        if gate is None:
            return json_response({'error': 404, 'key': 'call'}, 404)
        refused = gate.admit(req, 'ui:step_up', 'admin')
        if refused is not None:
            return refused
        body = req.json()
        password = body.get('password') if isinstance(body, dict) else None
        if (not isinstance(password, str) or not password or len(password) > PASSWORD_MAX
                or any(key != 'password' for key in body)):
            return json_response({'error': 400, 'key': 'password'}, 400)
        entry = self._entry(req)
        if entry is None:
            return json_response({'error': 503, 'key': 'facade'}, 503)
        try:
            status, answer = self.api.request('step_up', entry['token'], {'password': password}, entry['ctl'],
                                              req.ip)
        except Exception as ex:     # noqa: BLE001 - fail closed
            log_throttled(logger, logging.ERROR, ('sysweb_step_up', ex.__class__.__name__),
                          f'SYS-Web bridge: step-up failed ({ex.__class__.__name__})')
            return json_response({'error': 500, 'key': 'step_up'}, 500)
        password = None
        if status == 200:
            return json_response({'ok': True})
        return self._answer(status, answer, 'step_up')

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
            # only what a view shaped, the end of a call (W2) and failed jobs (their error text, no value) so the
            # page stops waiting
            answer['events'] = [e for e in events if 'view' in e.get('f', {}) or e.get('f', {}).get('call') is True
                                or e.get('f', {}).get('ok') is not True]
        return self._answer(status, answer, 'events')

    def _event(self, entry, event):
        """ a job_done with a result: the view of it, never the raw value (no view: the result is left out) """
        from web.sys_views import render
        fields = event.get('f') if isinstance(event, dict) else None
        if not isinstance(fields, dict) or event.get('kind') != 'job_done':
            return event
        fields = dict(fields)
        with self._lock:
            called = entry['calls'].pop(str(fields.get('id')), None)
        if called is not None:          # W2: the end of a call - name, ok, error text
            result = fields.pop('result', None)
            fields['call'] = True
            fields['name'] = called
            if result is not None and called != FORM_COMMAND:
                # W2-2: the result of a command with result=True (already redacted by the facade for the net,
                # leaks.redact_result) only as rows of text, never the raw value
                from web.sys_views.areas import RESULT_VIEW
                from web.sys_views import render_with
                fields['view'] = render_with(RESULT_VIEW, result)
            return dict(event, f=fields)
        if 'result' not in fields:
            return dict(event, f=fields)
        result = fields.pop('result')
        with self._lock:
            job = entry['jobs'].pop(str(fields.get('id')), 0)
        job = job if isinstance(job, tuple) else (job if isinstance(job, int) else 0,)
        offset, allowed, name, plain = (tuple(job[:4]) + (0, frozenset(), None, False)[len(job):])[:4]
        plain = plain is True           # W3-1: only an entry the query stored for an admin on TLS
        name = name if isinstance(name, str) else str(fields.get('name', ''))     # W2-5: the view of an alias
        view = self._with_acts(render(name, result, offset, plain=plain), name, result, offset, allowed)
        if view is not None:
            fields['view'] = view
        return dict(event, f=fields)

    def views(self, req):
        from web.sys_views import views_for
        entry = self._entry(req)
        role = req.session.data.get('gui_role', '') if req.session is not None else ''
        names = entry['queries'] if entry is not None else []
        from web.sys_forms import FORMS, READ
        forms = [{'name': n, 'title': f[2]} for n, f in FORMS.items()] if READ in names else []
        from web.sys_cmds import areas
        calls = self.calls_for(req, entry)
        catalog = entry.get('catalog', ()) if entry is not None else ()
        return json_response({'available': entry is not None, 'views': views_for(role, names), 'queries': names,
                              'calls': calls, 'forms': forms,
                              'command_areas': areas(n for n in calls if n in catalog)})

    def _role_of(self, req, name):
        """ the least role of a command this login may try: CALLS, else its catalog (the core's own role of the
        command); None = not offered here (404) """
        if not isinstance(name, str):
            return None
        if name in CALLS:
            return CALLS[name]
        entry = self._entry(req)
        if entry is None or name not in entry.get('catalog', ()):
            return None
        from core.ui_port import commands
        rec = commands.COMMANDS.get(name)
        return None if rec is None else rec.role

    def commands(self, req):
        """ W2-1: the forms of the catalog's commands of one area (only those this session may try now) """
        from web.sys_cmds import describe
        entry = self._entry(req)
        if entry is None:
            return json_response({'error': 503, 'key': 'facade'}, 503)
        area = _area_name(getattr(req, 'query', ''))
        if not area:
            return json_response({'error': 400, 'key': 'area'}, 400)
        names = [n for n in self.calls_for(req, entry) if n in entry.get('catalog', ()) and n.split('.', 1)[0] == area]
        forms = [d for d in (describe(n) for n in names) if d is not None]
        return self._answer(200, {'area': area, 'commands': forms}, 'commands:' + area)

    def calls_for(self, req, entry) -> list:
        """ W2: the CALLS this session may try now (switch on, its role, the facade offers it); [] = no forms """
        gate = self.gate
        if gate is None or entry is None:
            return []
        try:
            from web.sys_facade import ROLE_RANK
            if not gate._on():
                return []
            rank = ROLE_RANK.get(req.session.data.get('gui_role', ''), -1)
            offered = entry.get('commands')     # None: a core before PRIO 137 sends no list (the facade checks)
            from core.ui_port import commands
            own = sorted(n for n, role in CALLS.items() if rank >= ROLE_RANK.get(role, 99)
                         and (offered is None or n in offered))
            table = commands.COMMANDS
            more = sorted(n for n in entry.get('catalog', ()) if n not in CALLS and n in table
                          and rank >= ROLE_RANK.get(table[n].role, 99))
            return own + more
        except Exception:       # noqa: BLE001 - no forms (fail closed)
            return []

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


ALIAS_SINCE_DAYS = 30           # W2-5: how far back an archive view reads (the core caps it)


def _alias_args(name: str, args: dict):
    """ the facade args of an alias view: its fixed args, 'since', and of the page only the cursor keys with
    their types (until: a number, skip: an int >= 0); anything else: None (400) """
    import time
    from web.sys_views import ALIASES
    _real, fixed, cursor = ALIASES[name]
    out = dict(fixed)
    for key, value in args.items():
        if key not in cursor:
            return None
        if key == 'until' and (isinstance(value, bool) or not isinstance(value, (int, float))):
            return None
        if key == 'skip' and (type(value) is not int or value < 0):
            return None
        out[key] = float(value) if key == 'until' else value
    if fixed.get('kind') in ('audit', 'events'):
        out['since'] = time.time() - ALIAS_SINCE_DAYS * 86400.0
    return out


def _target_text(value) -> str:
    """ SECURITY>WEB-79 SOLL 1: a target argument in the audit only as a name (letters, digits, _ . -, at most
    TARGET_MAX), else '?' - a client's text never goes raw into the audit """
    if isinstance(value, str) and 0 < len(value) <= TARGET_MAX and all(c.isascii() and (c.isalnum() or c in '_.-')
                                                                     for c in value):
        return value
    return '?'


def _catalog(offered) -> list:
    try:
        from web.sys_cmds import catalog
        return catalog(offered)
    except Exception as ex:     # noqa: BLE001 - no catalog: no free calls (fail closed)
        log_throttled(logger, logging.ERROR, ('sysweb_catalog', ex.__class__.__name__),
                      f'SYS-Web bridge: command catalog not built ({ex.__class__.__name__})')
        return []


def _area_name(query: str) -> str:
    """ ?area=<name>: letters, digits and _ only, at most 32; '' if not """
    from urllib.parse import parse_qs
    query = str(query or '')
    if len(query) > 64:
        return ''
    try:
        values = parse_qs(query, max_num_fields=2).get('area') or ['']
    except ValueError:
        return ''
    value = values[0] if len(values) == 1 else ''
    return value if 0 < len(value) <= 32 and value.isascii() and value.replace('_', '').isalnum() else ''


def _form_name(query: str) -> str:
    from urllib.parse import parse_qs
    query = str(query or '')
    if len(query) > 64:
        return ''
    try:
        values = parse_qs(query, max_num_fields=2).get('form') or ['']
    except ValueError:
        return ''
    return values[0] if len(values) == 1 else ''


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
                       max_s=float(cfg.get('abs_hours', 12)) * 3600, tls=_listener_tls(cfg),
                       gate=getattr(sys_api, 'actions', None))
    app.route('POST', '/api/ui/query', _locked(sys_api, 'query'), role='sysop')
    app.route('GET', '/api/ui/events', _locked(sys_api, 'events'), role='sysop')
    app.route('GET', '/api/ui/views', _locked(sys_api, 'views'), role='sysop')
    app.route('POST', '/api/ui/call', _locked(sys_api, 'call'), role='sysop')
    app.route('POST', '/api/ui/step_up', _locked(sys_api, 'step_up'), role='sysop')
    app.route('GET', '/api/ui/commands', _locked(sys_api, 'commands'), role='sysop')
    app.route('GET', '/api/ui/form', _locked(sys_api, 'form'), role='sysop')
    app.route('POST', '/api/ui/form', _locked(sys_api, 'form_save'), role='sysop')
    app.route('POST', '/api/ui/row', _locked(sys_api, 'row'), role='sysop')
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
