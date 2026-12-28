"""
PRIO 100 W1 (berichte/SKIZZE_SYSWEB_P100.md §3, KOORDINATION release 28.12.): the bridge of System-Web to the facade
of the remote GUI (web/sys_bridge.py) and the views (web/sys_views).

- the login of System-Web logs in at the bridge's GuiApi; the token never reaches the browser; logout, a new login
  and an expired session end that login;
- origin net also on loopback: a local_only query is shut for operator, open for admin (net_admin);
- W1 reads only: no reveal, only names with a view, the page gets rows of text, never the raw value - also in
  job_done of a slow query;
- an answer over ANSWER_MAX is never sent and never dropped silently (413 + log line, P131);
- guard test (P137): every view with redacted ('*'), scrambled and missing values gives rows of text;
- the password hook of the remote GUI listener is kept.
Calls MD<n>xxx, addresses loopback and RFC 5737, ports 0 (the OS picks one).
"""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)

import json
import threading
import time
import unittest
from types import SimpleNamespace
from unittest import mock

from core.ui_port import clients
from core.ui_port.net.api import GuiApi
from test_gui_net_api_r66 import Accounts, Clock, FakeSec, LogCapture, Lock, PW
from test_ui_port_s2_facade import fake_core, tasker_round
from web import sys_bridge, sys_views
from web.sys_bridge import ANSWER_MAX, SysBridge
from web.sys_views import FORMATS, PAGE_ROWS, VIEWS, render, views_for

OP = 'MD1GUI'           # operator in Accounts
ADMIN = 'MD4ADM'
IP = '127.0.0.1'


class Sessions:
    def __init__(self):
        self.alive_keys = set()

    def alive(self, key):
        return key in self.alive_keys


class Env(unittest.TestCase):
    def setUp(self):
        self.core = fake_core()
        self.sec = FakeSec()
        self.acc = Accounts()
        self.acc.users[ADMIN] = ['admin', PW, 'h4', False]
        self.lock = Lock()
        self.stop = threading.Event()
        self.tasker = threading.Thread(target=self._tasker, daemon=True)
        self.tasker.start()
        self.addCleanup(self._stop_tasker)
        self.api = GuiApi(self.core, get_security=lambda: sys_bridge._SecurityVia(lambda: self.sec),
                          login_fn=self.acc.login, account_fn=self.acc.state, lock=self.lock, clock=Clock(),
                          tls=False, clear_net=False)
        self.addCleanup(self.api.close, 'test_end')
        self.sessions = Sessions()
        self.bridge = SysBridge(self.core, self.sessions, api=self.api)

    def _tasker(self):
        while not self.stop.is_set():
            tasker_round(self.core)
            time.sleep(0.005)

    def _stop_tasker(self):
        self.stop.set()
        self.tasker.join(2)

    def sess(self, key='s1', role='operator'):
        self.sessions.alive_keys.add(key)
        return SimpleNamespace(sid_hash=key, data={'gui_role': role})

    def req(self, sess, body=None, query=''):
        raw = body

        class Req:
            session = sess
            ip = IP

            @staticmethod
            def json():
                return raw
        Req.query = query
        return Req

    def opened(self, call=OP, role='operator', key='s1'):
        sess = self.sess(key, role)
        self.assertTrue(self.bridge.open(sess, call, PW, IP))
        return sess

    @staticmethod
    def body(resp):
        return json.loads(resp.body.decode('utf-8'))


class TestLogin(Env):
    def test_open_logs_in_at_the_facade_via_sysweb(self):
        sess = self.opened()
        ok = self.sec.audits('login_ok')
        self.assertEqual(len(ok), 1)
        self.assertEqual(ok[0][5].get('via'), 'sysweb')
        self.assertEqual(len(self.api.store.logins()), 1)
        self.bridge.close(sess, IP)
        self.assertEqual(self.api.store.logins(), [])
        self.assertTrue(self.sec.audits('logout'))

    def test_bad_password_no_login(self):
        sess = self.sess()
        self.assertFalse(self.bridge.open(sess, OP, 'wrong-pw-1234', IP))
        resp = self.bridge.query(self.req(sess, {'name': 'ports'}))
        self.assertEqual((resp.status, self.body(resp)['key']), (503, 'facade'))

    def test_no_core_no_facade(self):
        bridge = SysBridge(None, Sessions())
        self.assertIsNone(bridge.api)
        self.assertFalse(bridge.open(self.sess(), OP, PW, IP))

    def test_token_never_in_an_answer(self):
        sess = self.opened()
        token = self.bridge._logins[sess.sid_hash]['token']
        for resp in (self.bridge.query(self.req(sess, {'name': 'ports'})), self.bridge.views(self.req(sess)),
                     self.bridge.events(self.req(sess, query='seq=0&wait=0'))):
            self.assertNotIn(token, resp.body.decode('utf-8'))

    def test_expired_session_ends_the_login(self):
        self.opened()
        self.sessions.alive_keys.clear()
        self.bridge.tick()
        self.assertEqual(self.api.store.logins(), [])
        self.assertEqual(self.bridge._logins, {})


class TestQuery(Env):
    def test_ports_as_rows_of_text(self):
        sess = self.opened()
        resp = self.bridge.query(self.req(sess, {'name': 'ports'}))
        self.assertEqual(resp.status, 200, resp.body)
        data = self.body(resp)
        self.assertNotIn('value', data)
        view = data['view']
        self.assertEqual(view['cols'][:2], ['Port', 'Name'])
        self.assertEqual(view['rows'][0][:2], ['1', 'AXIP'])
        self.assertTrue(all(isinstance(c, str) for row in view['rows'] for c in row))

    def test_origin_net_local_only_shut_for_operator(self):
        sess = self.opened()
        resp = self.bridge.query(self.req(sess, {'name': 'core_state'}))        # local_only=True, role viewer
        self.assertEqual(resp.status, 403, resp.body)

    def test_origin_net_admin_may(self):
        sess = self.opened(ADMIN, 'admin')
        resp = self.bridge.query(self.req(sess, {'name': 'core_state'}))
        self.assertEqual(resp.status, 200, resp.body)
        self.assertEqual(self.body(resp)['view']['cols'], ['Feld', 'Wert'])

    def test_w1_no_reveal_no_other_keys(self):
        sess = self.opened(ADMIN, 'admin')
        for body in ({'name': 'ports', 'reveal': True}, {'name': 'ports', 'x': 1}, ['ports'], None):
            with self.subTest(body=body):
                resp = self.bridge.query(self.req(sess, body))
                self.assertEqual(resp.status, 400)

    def test_only_names_with_a_view(self):
        sess = self.opened(ADMIN, 'admin')
        resp = self.bridge.query(self.req(sess, {'name': 'channels'}))
        self.assertEqual((resp.status, self.body(resp)['key']), (404, 'view'))

    def test_offset_checked(self):
        sess = self.opened()
        for offset in (-1, '3', 1.5, True):
            with self.subTest(offset=offset):
                self.assertEqual(self.bridge.query(self.req(sess, {'name': 'ports', 'offset': offset})).status, 400)

    def test_too_large_not_sent_and_logged(self):
        sess = self.opened()
        log = LogCapture()
        sys_bridge.logger.addHandler(log)
        self.addCleanup(sys_bridge.logger.removeHandler, log)
        big = {'cols': ['x'], 'rows': [['y' * 1000]] * 300, 'total': 300, 'offset': 0, 'more': False}
        with mock.patch('web.sys_views.render', return_value=big):
            resp = self.bridge.query(self.req(sess, {'name': 'ports'}))
        self.assertEqual(resp.status, 413)
        data = self.body(resp)
        self.assertEqual((data['error'], data['name']), ('too_large', 'ports'))
        self.assertGreater(data['size'], ANSWER_MAX)
        self.assertTrue(any('too large' in line and 'ports' in line for line in log.lines))


class TestEvents(Env):
    def test_long_poll_answers(self):
        sess = self.opened()
        resp = self.bridge.events(self.req(sess, query='seq=0&wait=0'))
        self.assertEqual(resp.status, 200, resp.body)
        self.assertIn('seq', self.body(resp))

    def test_bad_args(self):
        sess = self.opened()
        for query in ('seq=x', 'seq=0&wait=y', 'a' * 70):
            with self.subTest(query=query):
                self.assertEqual(self.bridge.events(self.req(sess, query=query)).status, 400)

    def test_job_done_result_becomes_the_view(self):
        sess = self.opened()
        entry = self.bridge._logins[sess.sid_hash]
        entry['jobs']['7'] = 0
        event = {'seq': 3, 'kind': 'job_done', 'f': {'name': 'ports', 'ok': True, 'id': 7,
                                                     'result': {1: {'port_id': 1, 'name': 'AXIP'}}}}
        out = self.bridge._event(entry, event)
        self.assertNotIn('result', out['f'])
        self.assertEqual(out['f']['view']['rows'][0][:2], ['1', 'AXIP'])
        self.assertEqual(entry['jobs'], {})
        unknown = self.bridge._event(entry, {'kind': 'job_done', 'f': {'name': 'channels', 'result': [1]}})
        self.assertNotIn('result', unknown['f'])        # no view: the raw value is left out
        self.assertNotIn('view', unknown['f'])


class TestTls(Env):
    """ SECURITY>WEB-77 MUSS 1: tls of the System-Web listener; without it clear_net (no plain answers for an admin,
    PRIO 137), also on loopback; a config that cannot be read counts as without TLS """
    HOST = '192.0.2.77'

    def setUp(self):
        super().setUp()
        from core.ui_port import queries
        queries.query('zzsys.host', role='admin', local_only=False)(
            lambda core: {'host': self.HOST, 'name': 'MD1BOX'})
        self.addCleanup(queries.QUERIES.pop, 'zzsys.host', None)
        fmt = sys_views.rows_view.__globals__['table']
        patcher = mock.patch.dict(FORMATS, {'zzsys.host': lambda v, o: fmt([v], (('host', 'Host', 'text'),
                                                                              ('name', 'Name', 'text')), o)})
        patcher.start()
        self.addCleanup(patcher.stop)

    def bridge_with(self, cfg):
        listener = SimpleNamespace(app=SimpleNamespace(route=lambda *a, **k: None), sessions=self.sessions,
                                   tick_hooks=[], cfg=cfg)
        api = SimpleNamespace(listener=listener)
        with mock.patch.object(sys_bridge, 'SysBridge', side_effect=lambda core, sessions, **kw: kw):
            return sys_bridge.install_bridge(api, self.core)

    def test_tls_from_the_listener(self):
        self.assertEqual(self.bridge_with({'tls_cert': 'c.pem', 'tls_key': 'k.pem'})['tls'], True)
        self.assertEqual(self.bridge_with({'host': '127.0.0.1'})['tls'], False)
        with mock.patch('web.web_cfg.uses_tls', side_effect=RuntimeError('broken')):
            self.assertEqual(self.bridge_with({'tls_cert': 'c.pem', 'tls_key': 'k.pem'})['tls'], False)

    def test_guiapi_flags_and_audit(self):
        for tls in (False, True):
            with self.subTest(tls=tls):
                bridge = SysBridge(self.core, self.sessions, get_security=lambda: self.sec, tls=tls)
                self.addCleanup(bridge.api.close, 'test_end')
                self.assertEqual((bridge.api.tls, bridge.api.clear_net), (tls, not tls))
                bridge.api._login_fn, bridge.api._account_fn = self.acc.login, self.acc.state
                self.sec.calls.clear()
                self.assertTrue(bridge.open(self.sess('t%d' % tls, 'admin'), ADMIN, PW, IP))
                self.assertEqual(self.sec.audits('login_ok')[0][5].get('tls'), tls)
        self.assertFalse(SysBridge(None, self.sessions, tls='yes').api)

    def ask_host(self, tls):
        bridge = SysBridge(self.core, self.sessions, get_security=lambda: self.sec, tls=tls)
        self.addCleanup(bridge.api.close, 'test_end')
        bridge.api._login_fn, bridge.api._account_fn = self.acc.login, self.acc.state
        bridge.api._lock_mod = self.lock
        sess = self.sess('h%d' % tls, 'admin')
        self.assertTrue(bridge.open(sess, ADMIN, PW, IP))
        resp = bridge.query(self.req(sess, {'name': 'zzsys.host'}))
        self.assertEqual(resp.status, 200, resp.body)
        return self.body(resp)['view']['rows'][0], resp.body.decode('utf-8')

    def test_without_tls_an_address_stays_redacted(self):
        row, raw = self.ask_host(False)
        self.assertNotIn(self.HOST, raw)
        self.assertEqual(row[1], 'MD1BOX')

    @unittest.skipUnless(hasattr(GuiApi, '_transport_plain'), 'PRIO 137 (2ddbe8fa5/63267fbdd) not in this tree')
    def test_with_tls_an_admin_sees_it_plain(self):
        row, _raw = self.ask_host(True)
        self.assertEqual(row[0], self.HOST)

    def test_events_only_job_done_shaped(self):
        sess = self.opened()
        events = [{'seq': 1, 'kind': 'sysmsg', 'f': {'text': 'from ' + self.HOST, 'target': 'monitor'}},
                  {'seq': 2, 'kind': 'job_done', 'f': {'name': 'ports', 'ok': True, 'id': 3,
                                                        'result': {1: {'port_id': 1}}}},
                  {'seq': 3, 'kind': 'job_done', 'f': {'name': 'x.cmd', 'ok': True, 'id': 4}},
                  {'seq': 4, 'kind': 'job_done', 'f': {'name': 'mh.list', 'ok': False, 'id': 5, 'error': 'no MH'}},
                  {'seq': 5, 'kind': 'alarm', 'f': {'name': 'bell', 'on': True}}]
        with mock.patch.object(self.api, 'request', return_value=(200, {'seq': 5, 'events': events, 'versions': {}})):
            data = self.body(self.bridge.events(self.req(sess, query='seq=0&wait=0')))
        self.assertEqual([e['seq'] for e in data['events']], [2, 4])
        self.assertNotIn(self.HOST, json.dumps(data))
        self.assertNotIn('result', data['events'][0]['f'])


class TestViews(Env):
    def test_views_need_all_their_queries(self):
        names = [v.name for v in VIEWS]
        self.assertIn('ui_ports', names)
        got = [v['name'] for v in views_for('operator', ['ports'])]
        self.assertIn('ui_ports', got)
        self.assertNotIn('ui_overview', got)        # needs core_state too
        self.assertEqual(views_for('viewer', []), [])

    def test_views_route_of_a_login(self):
        sess = self.opened(ADMIN, 'admin')
        data = self.body(self.bridge.views(self.req(sess)))
        self.assertTrue(data['available'])
        self.assertIn('ui_overview', [v['name'] for v in data['views']])

    def test_every_view_query_is_a_facade_name(self):
        from core.ui_port import areas, queries
        areas.load_areas() if hasattr(areas, 'load_areas') else None
        for view in VIEWS:
            for name in view.queries:
                self.assertIn(name, FORMATS, name)
                self.assertIn(name, queries.QUERIES, name)


SCRAMBLED = ('*', '', None, 0, -1, 1.5, True, [], {}, ['*'], {'x': '*'}, 'x' * 500, '\x1b[31m', 10 ** 20)


class TestGuardRedacted(unittest.TestCase):
    """ P137: no view breaks on redacted, scrambled or missing values """
    def check(self, out):
        self.assertIsInstance(out, dict)
        for key in ('cols', 'rows', 'total', 'offset', 'more'):
            self.assertIn(key, out)
        for row in out['rows']:
            self.assertEqual(len(row), len(out['cols']))
            for c in row:
                self.assertIsInstance(c, str)
                self.assertTrue(c.isprintable(), repr(c))
                self.assertLessEqual(len(c), sys_views.CELL_MAX)

    def test_every_format(self):
        keys = ('port_id', 'name', 'type', 'running', 'device_state', 'connections', 'baud', 'calls', 'key',
                'my_call', 'to_call', 'typ', 'conn_start', 'ending', 'can_restart', 'rx_echo', 'glb_port_blocking',
                'dx_alarm')
        for name, fnc in FORMATS.items():
            for junk in SCRAMBLED:
                row = {k: junk for k in keys}
                for value in (junk, [row], {1: row, 2: junk}, [junk, row], row):
                    with self.subTest(name=name, value=repr(value)[:60]):
                        self.check(fnc(value, 0))

    def test_paging(self):
        value = [{'port_id': i} for i in range(PAGE_ROWS + 5)]
        out = FORMATS['ports'](value, 0)
        self.assertEqual((len(out['rows']), out['total'], out['more']), (PAGE_ROWS, PAGE_ROWS + 5, True))
        out = FORMATS['ports'](value, PAGE_ROWS)
        self.assertEqual((len(out['rows']), out['more']), (5, False))

    def test_render_never_raises(self):
        with mock.patch.dict(FORMATS, {'boom': lambda v, o: 1 / 0}):
            self.check(render('boom', {}))
        self.assertIsNone(render('nothing_here', {}))


class TestPasswordHook(unittest.TestCase):
    def test_hook_of_the_listener_kept(self):
        got = []
        old = clients._PW_HOOK[0]
        self.addCleanup(clients.set_password_changed_hook, old)
        clients.set_password_changed_hook(lambda a, c: got.append(('listener', a)))
        bridge = SysBridge(fake_core(), Sessions(), get_security=FakeSec)
        self.addCleanup(bridge.api.close, 'test_end')
        clients.password_changed('MD1GUI', 'c1')
        self.assertEqual(got, [('listener', 'MD1GUI')])
        self.assertIsNot(clients._PW_HOOK[0], old)

    def test_one_raising_hook_does_not_stop_the_other(self):
        got = []
        hook = sys_bridge._both(lambda a, c: 1 / 0, lambda a, c: got.append(a))
        hook('MD1GUI', 'c1')
        self.assertEqual(got, ['MD1GUI'])


class TestSysApiRoutes(unittest.TestCase):
    def test_routes_and_login_answer(self):
        from tests.test_web_sys import TestSysApi
        with open('web/api_sys.py', encoding='utf-8') as f:
            src = f.read()
        self.assertIn("'facade': facade", src)
        self.assertIn('self.bridge.close(sess, req.ip)', src)
        listener = SimpleNamespace(app=SimpleNamespace(routes={}), sessions=Sessions(), tick_hooks=[], cfg={})
        listener.app.route = lambda m, p, fn, role='': listener.app.routes.__setitem__((m, p), role)
        api = SimpleNamespace(listener=listener)
        api.bridge = sys_bridge.install_bridge(api, None)
        self.assertEqual(listener.app.routes, {('POST', '/api/ui/query'): 'sysop', ('GET', '/api/ui/events'): 'sysop',
                                               ('GET', '/api/ui/views'): 'sysop'})
        self.assertEqual(len(listener.tick_hooks), 1)
        self.assertTrue(TestSysApi)


class TestPage(unittest.TestCase):
    """ the page: a nav group and one view for the facade; it never sends a command by itself (P137) """
    @staticmethod
    def read(name):
        with open('web/static/sys/' + name, encoding='utf-8') as f:
            return f.read()

    def test_html_has_the_facade_view(self):
        html = self.read('index.html')
        self.assertIn('id="nav-ui"', html)
        self.assertIn('data-view="ui"', html)
        self.assertIn('id="ui-tables"', html)

    def test_js_reads_only_and_without_a_beat_of_commands(self):
        js = self.read('sys.js')
        for way in ('/api/ui/query', '/api/ui/events', '/api/ui/views'):
            self.assertIn(way, js)
        self.assertNotIn('/api/ui/call', js)            # W1: no command way
        self.assertNotIn('setInterval', js)             # no beat at all
        self.assertNotIn('innerHTML', js)               # text only
        self.assertIn("r.status === 413", js)            # P131: too large is shown


class TestPollTouch(unittest.TestCase):
    """ X-Poll on POST /api/ui/query is a background read: it does not keep the session alive (hunt R42 W-H4) """
    def touched(self, method, path, poll):
        from web import server
        from web.app import App, Request, json_response as jr
        app = App('sys')
        app.route(method, path, lambda req: jr({}))
        listener = server.WebListener('sys', dict(enabled=True, host='127.0.0.1', port=0), app=app)
        got = []
        listener.sessions.get = lambda token, touch=True: got.append(touch)
        listener.origin_allowed = lambda headers: True
        headers = {'Cookie': 'popt_sys=x', 'X-Poll': '1' if poll else '0'}
        req = Request(method, path, '', headers, b'{}', '127.0.0.1', 'sys')
        listener._cookie = lambda h, name='': 'x'
        listener.dispatch(req)
        return got

    def test_poll_post_of_the_bridge(self):
        self.assertEqual(self.touched('POST', '/api/ui/query', True), [False])
        self.assertEqual(self.touched('POST', '/api/ui/query', False), [True])

    def test_other_posts_always_touch(self):
        self.assertEqual(self.touched('POST', '/api/act/rule_off', True), [True])
        self.assertEqual(self.touched('GET', '/api/me', True), [False])


if __name__ == '__main__':
    unittest.main()
