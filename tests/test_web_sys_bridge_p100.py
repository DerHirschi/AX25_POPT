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
        resp = self.bridge.query(self.req(sess, {'name': 'port_groups'}))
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
        unknown = self.bridge._event(entry, {'kind': 'job_done', 'f': {'name': 'port_groups', 'result': [1]}})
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
        import importlib
        from core.ui_port import areas, queries
        for module in areas.AREA_MODULES:
            importlib.import_module(module)
        for view in VIEWS:
            for name in view.queries:
                self.assertIn(name, FORMATS, name)
                # W2-5: an alias view (sys_views.ALIASES) is a facade query with the bridge's fixed arguments
                real, fixed, cursor = sys_views.ALIASES.get(name, (name, {}, ()))
                self.assertIn(real, queries.QUERIES, name)
                q = queries.QUERIES[real]
                required = [a for a, t in (q.args or {}).items() if not isinstance(t, tuple)
                            and a not in fixed and not (fixed.get('kind') and a == 'since')]
                self.assertEqual(required, [], name)        # W1: a view asks without arguments of its own
        for name in sys_views.PAGED:
            self.assertEqual({'offset', 'limit'} & set(queries.QUERIES[name].args), {'offset', 'limit'}, name)

    def test_no_view_of_a_read_that_changes_something(self):
        from web.sys_views import areas as view_areas
        for name in view_areas.READ_SIDE_EFFECTS:
            self.assertNotIn(name, FORMATS)

    def test_paged_query_gets_offset_and_limit(self):
        sess = self.opened()
        got = []
        real = self.api.request

        def spy(way, token, body, conn, ip, **kw):
            got.append(body)
            return 200, {'ok': True, 'value': {'total': 450, 'offset': 400, 'rows': [{'call': 'MD1ABC'}] * 50}}
        with mock.patch.object(self.api, 'request', spy):
            resp = self.bridge.query(self.req(sess, {'name': 'mh.list', 'offset': 400}))
        self.assertTrue(real)
        self.assertEqual(got[0]['args'], {'offset': 400, 'limit': PAGE_ROWS})
        view = self.body(resp)['view']
        self.assertEqual((view['total'], view['offset'], len(view['rows']), view['more']), (450, 400, 50, False))

    def test_page_cut_by_bytes(self):
        # TW-P147-1: mh.list gives a page shorter than its limit and 'next'; None at the end
        fnc = FORMATS['mh.list']
        rows = [{'call': 'MD%dAA' % i} for i in range(70)]
        cut = fnc({'total': 1000, 'offset': 200, 'next': 270, 'rows': rows}, 200)
        self.assertEqual((cut['offset'], len(cut['rows']), cut['more'], cut['page']), (200, 70, True, PAGE_ROWS))
        last = fnc({'total': 1000, 'offset': 930, 'next': None, 'rows': rows}, 930)
        self.assertFalse(last['more'])
        old = fnc({'total': 1000, 'offset': 0, 'rows': rows}, 0)        # a core before TW-P147-1: no next
        self.assertTrue(old['more'])

    def test_auto_view_shapes(self):
        from web.sys_views import areas as view_areas
        fnc = FORMATS['udbsync.partners']
        rows = fnc([{'call': 'MD2BBS', 'state': 'ok'}, {'call': 'MD3BBS', 'cursor': 4}], 0)
        self.assertEqual(rows['cols'], ['call', 'state', 'cursor'])
        self.assertEqual(rows['rows'][1], ['MD3BBS', '', '4'])
        keyed_rows = fnc({'MD2BBS': {'state': 'ok'}}, 0)
        self.assertEqual((keyed_rows['cols'], keyed_rows['rows']), (['Partner', 'state'], [['MD2BBS', 'ok']]))
        flat = fnc({'keys_load_failed': False}, 0)
        self.assertEqual(flat['cols'], ['Feld', 'Wert'])
        wide = fnc([{('k%d' % i): i for i in range(30)}], 0)
        self.assertEqual(len(wide['cols']), view_areas.AUTO_COLS)

    def test_list_rows_and_keyed_rows(self):
        q = FORMATS['bbs.fwd_queue']({'rows': [['F1', 'BID1', 'MD1A', 'MD1BBS', 'MD2B', 'MD2BBS', 'MD3BBS', 'P',
                                                 'Hallo', '120', 'N', '']]}, 0)
        self.assertEqual(q['rows'][0][:2], ['BID1', 'MD3BBS'])
        p = FORMATS['bbs.partner_states']({'MD2BBS': {'state': 'idle', 'queued_pn': 3}}, 0)
        self.assertEqual(p['rows'][0][:4], ['MD2BBS', 'idle', '', '3'])
        st = FORMATS['dx_state']({'active': True, 'until_ts': 0}, 0)
        self.assertEqual(st['cols'], ['Feld', 'Wert'])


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
                'dx_alarm', 'rows', 'edges', 'lines', 'rules', 'entries', 'partners', 'total', 'offset', 'call',
                'state', 'last_seen', 'route', 'id', 'ch_id')
        for name, fnc in FORMATS.items():
            for junk in SCRAMBLED:
                row = {k: junk for k in keys}
                for value in (junk, [row], {1: row, 2: junk}, [junk, row], row, {'rows': [row, [junk] * 12, junk],
                              'edges': [[junk] * 8, row], 'lines': [row], 'rules': junk, 'entries': [row],
                              'partners': [junk, row], 'total': junk, 'offset': junk}):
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


class TestInflated(unittest.TestCase):
    """ P147 (KOORDINATION: test with inflated data): every view with x1 / x10 / x20 / x50 of a base size per table
    (own guesses until the Testwache generators of P147 exist), long values in every cell: one page is at most
    PAGE_ROWS rows, its JSON far below ANSWER_MAX, built in well under a second """
    BASE = {'mh.list': 1000, 'mh.paths': 1000, 'userdb.overview': 3000, 'bbs.fwd_queue': 2000, 'net.live_edges': 500,
            'security.lines': 60, 'channels': 40, 'bbs.partner_states': 80, 'bbs.state': 80, 'web.status': 3,
            'automation.rules_list': 100, 'sched.plan': 100, 'prp.stations': 50, 'stats.providers': 30,
            'mh_recent': 20, 'ft.rows': 50, 'ports': 40, 'connections': 200,
            'sec.audit': 500, 'sec.events': 500}     # W2-5: one archive page of the core (its byte budget)

    @staticmethod
    def value(name, n):
        row = {k: 'MD%dLONG-15 ' % (i % 10) * 4 for i, k in enumerate(
            ('call', 'name', 'port', 'qth', 'locator', 'subject', 'reason', 'text', 'state', 'title', 'kind'))}
        row.update(port_id=7, pac_n=123456, last_seen=1798400000.0, route=['MD1DIG-1'] * 8)
        lst = [list(row.values())[:12] + [''] * 12][0]
        if name in ('mh.list', 'mh.paths'):
            return {'total': n, 'offset': 0, 'rows': [row] * min(n, PAGE_ROWS)}      # the query pages itself
        if name in ('userdb.overview',):
            return [lst[:9]] * n
        if name in ('bbs.fwd_queue',):
            return {'rows': [lst[:12]] * n}
        if name in ('net.live_edges',):
            return {'edges': [lst[:8]] * n, 'total': n}
        if name in ('security.lines',):
            return {'lines': [row] * n}
        if name in ('automation.rules_list',):
            return {'rules': [row] * n}
        if name in ('sec.audit', 'sec.events'):         # W2-5: security.archive, a page with the core's cursor
            return {'rows': [dict(row, t=1798400000.0, ip='198.51.100.9')] * n, 'more': True, 'until': 1.0, 'skip': 0}
        if name in ('sched.plan',):
            return {'entries': [row] * n}
        if name in ('bbs.state',):
            return {'partners': [row] * n}
        if name in ('channels', 'bbs.partner_states', 'web.status', 'ports'):
            return {i: dict(row) for i in range(n)}
        if isinstance(FORMATS.get(name)(None, 0), dict) and name in self_pairs():
            return {('k%d' % i): 'x' * 60 for i in range(n)}
        return [row] * n

    def test_factors(self):
        for name in FORMATS:
            base = self.BASE.get(name, 50)
            for factor in (1, 10, 20, 50):
                value = self.value(name, base * factor)
                with self.subTest(name=name, factor=factor):
                    t0 = time.monotonic()
                    out = render(name, value, 0)
                    size = len(json.dumps({'ok': True, 'view': out}, ensure_ascii=False).encode('utf-8'))
                    took = time.monotonic() - t0
                    self.assertLessEqual(len(out['rows']), PAGE_ROWS)
                    self.assertLess(size, ANSWER_MAX // 2, size)
                    self.assertLess(took, 1.0, took)
                    if name not in self_pairs():
                        self.assertGreaterEqual(out['total'], min(base * factor, PAGE_ROWS))


def self_pairs():
    """ the views that show one dict as field / value """
    return {name for name, fnc in FORMATS.items() if fnc({}, 0).get('cols') == ['Feld', 'Wert']}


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
                                               ('GET', '/api/ui/views'): 'sysop', ('POST', '/api/ui/call'): 'sysop',
                                               ('POST', '/api/ui/step_up'): 'sysop', ('GET', '/api/ui/form'): 'sysop',
                                               ('GET', '/api/ui/commands'): 'sysop',     # W2-1
                                               ('POST', '/api/ui/form'): 'sysop',
                                               ('POST', '/api/ui/row'): 'sysop'})     # W2-3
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
        # W2-2 (PLAN_P100_W2W3_R83): a command from the page at one place only - cmdSend, after the question
        self.assertEqual(js.count("'/api/ui/call', {"), 1)
        send = js[js.index('function cmdSend'):js.index('function cmdAnswer')]
        self.assertLess(send.index('window.confirm(ask)'), send.index("'/api/ui/call', {"))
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
