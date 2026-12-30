"""
PRIO 100 W3-2 (berichte/PLAN_P100_W2W3_R83.md W3-2, KOORDINATION 30.12. question 1): System-Web from the network.

web.sys.net: 'off' (default, this computer only) / 'home' (private sources) / 'public' (every source).
- config: the default is off, an unknown value is off (fail closed); start_problem and the service start a host
  outside loopback only with the switch, then also without TLS; allowed_hosts is free with it, behind_proxy not;
- the source filter of the listener: home refuses a public peer (fail closed when the helper breaks), public without
  TLS takes it with a log warning and an audit line sysweb_plain_public at each login (never for a private one);
- ActionGate check 2 (review W3-1 B1): TLS with the switch off -> 403 'local' for a peer outside loopback, actions
  and sudo; with the switch on the peer passes;
- the switch is never set over the net (net_admin.area_rule: CORE_ONLY_TEXT) nor by an import (KEEP-local);
- the settings page (web_model): start hint, the red warning(s), the question when widening, allowed_hosts free.
Calls MD<n>xxx, addresses loopback, RFC 1918 / RFC 5737 only.
"""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)

import json
import unittest
from types import SimpleNamespace
from unittest import mock

from test_web_server import FakeSec, WebEnv, make_hook
from test_web_sys import PW, StubFacade, SysAccounts, factory, user_db
from web import register
from web.api_sys import SysApi, _loopback_or_private
from web.server import WebListener
from web.service import SYS_LOOPBACK_ONLY, WebService
from web.sys_actions import ActionGate, ActionRegistry
from web.web_cfg import start_problem, sys_net, sys_plain

PUBLIC = '203.0.113.5'
HOME = '10.0.0.5'
DOC = '198.51.100.7'


class TestConfig(unittest.TestCase):
    def test_default_off_and_unknown_off(self):
        from cfg.web_cfg import CHOICES, getNew_web_area_cfg, normalize_web_area_cfg
        self.assertEqual(getNew_web_area_cfg('sys')['net'], 'off')
        self.assertEqual(CHOICES['net'], ('off', 'home', 'public'))
        self.assertNotIn('net', getNew_web_area_cfg('bbs'))
        self.assertEqual(normalize_web_area_cfg('sys', {'net': 'everyone'})['net'], 'off')
        self.assertEqual(normalize_web_area_cfg('sys', {'net': 'home'})['net'], 'home')
        for bad in (None, 'x', {}, {'net': 1}, {'net': 'HOME'}, {'net': ''}):
            self.assertEqual(sys_net(bad), 'off', bad)

    def test_start_problem_needs_the_switch(self):
        cfg = {'enabled': True, 'host': '192.0.2.10'}
        self.assertTrue(start_problem('sys', dict(cfg)))
        self.assertTrue(start_problem('sys', dict(cfg, allow_plain=True)))     # allow_plain does not open sys
        self.assertTrue(start_problem('sys', dict(cfg, tls_cert='/x/c', tls_key='/x/k')))   # nor TLS alone
        for net in ('home', 'public'):
            self.assertEqual(start_problem('sys', dict(cfg, net=net)), '', net)
        self.assertEqual(start_problem('sys', {'enabled': True, 'host': '127.0.0.1'}), '')
        self.assertTrue(sys_plain(cfg))
        self.assertFalse(sys_plain(dict(cfg, tls_cert='/x/c', tls_key='/x/k')))
        self.assertFalse(sys_plain({'host': '127.0.0.1'}))


class TestService(unittest.TestCase):
    def setUp(self):
        self.addCleanup(register.set_active, None)
        self.cleared = []

    def start(self, **sys_cfg):
        cfg = dict(enabled=True, host='0.0.0.0')
        cfg.update(sys_cfg)
        svc = WebService(get_cfg=lambda: {'sys': cfg}, listener_factory=factory,
                         sys_accounts=SysAccounts(user_db(), {'block_list': []}),
                         clear_cfg=lambda area, values: self.cleared.append((area, values)))
        self.addCleanup(svc.stop)
        return svc, svc.start()['sys']

    def test_refused_without_the_switch(self):
        svc, problem = self.start()
        self.assertEqual(problem, SYS_LOOPBACK_ONLY)
        self.assertNotIn('sys', svc.listeners)

    def test_home_and_public_start_without_tls(self):
        for net, private_only, plain_public in (('home', True, False), ('public', False, True)):
            with self.subTest(net=net):
                svc, problem = self.start(net=net)
                self.assertEqual(problem, '')
                listener = svc.listeners['sys']
                self.assertEqual((listener.private_only, listener.plain_public), (private_only, plain_public))
                self.assertTrue(listener.refuse_proxy_headers)          # the proxy: W3-3
                svc.stop()

    def test_plain_on_the_net_gives_the_alarm_hint(self):
        from web import service as service_mod
        svc, problem = self.start(net='home')
        self.assertEqual(problem, '')
        hints = [h for h in service_mod.setup_hints(svc) if h['obj'] == 'sys']
        self.assertEqual([(h['check'], h['severity']) for h in hints], [('web_plain', 'alarm')])

    def test_allowed_hosts_free_with_the_switch_proxy_not(self):
        svc, problem = self.start(net='home', allowed_hosts=['popt.example'], behind_proxy=True)
        self.assertEqual(problem, '')
        listener = svc.listeners['sys']
        self.assertEqual(listener.cfg['allowed_hosts'], ['popt.example'])
        self.assertFalse(listener.cfg['behind_proxy'])
        self.assertEqual([(area, sorted(values)) for area, values in self.cleared], [('sys', ['behind_proxy'])])

    def test_counter_switch_off_ignores_allowed_hosts_keeps_them(self):
        svc, problem = self.start(host='127.0.0.1', allowed_hosts=['popt.example'])
        self.assertEqual(problem, '')
        self.assertEqual(svc.listeners['sys'].cfg['allowed_hosts'], [])
        self.assertEqual(self.cleared, [])                          # back on with the net: still in the config

    def test_start_line_warns_without_tls(self):
        with self.assertLogs('PoPT', level='WARNING') as logs:
            svc, problem = self.start(net='home')
        self.assertEqual(problem, '')
        self.assertTrue(any('SYSTEM-WEB WITHOUT TLS on the network' in ln for ln in logs.output))

    def test_switching_the_net_is_audited(self):
        sec = mock.Mock()
        svc = WebService(get_cfg=lambda: {}, listener_factory=factory, get_security=lambda: sec)
        svc._audit_switches({'sys': {'net': 'off'}}, {'sys': {'net': 'public'}}, who='MD1SYS')
        sec.audit.assert_any_call('web', 'sysweb_net_public', call='MD1SYS', area='sys', was='off')
        sec.reset_mock()
        svc._audit_switches({'sys': {'net': 'home'}}, {'sys': {'net': 'home'}})
        self.assertFalse([c for c in sec.audit.call_args_list if 'sysweb_net' in str(c)])


class TestSourceFilter(unittest.TestCase):
    def listener(self, net, tls=False):
        cfg = {'enabled': True, 'host': '0.0.0.0', 'net': net}
        if tls:
            cfg.update(tls_cert='/x/c.pem', tls_key='/x/k.pem')
        listener = WebListener('sys', cfg, security=make_hook('sys', FakeSec()))
        SysApi(listener, SysAccounts(user_db(), {'block_list': []}))
        return listener

    def test_home_takes_private_sources_only(self):
        listener = self.listener('home')
        for ip in ('127.0.0.1', '::1', HOME, '172.16.4.1', '192.168.20.9', 'fd00::5'):
            self.assertTrue(listener.source_ok(ip), ip)
        with mock.patch('web.server.log_throttled') as log:
            for ip in (PUBLIC, DOC, '100.64.0.1', '', None, 'name.example'):
                self.assertFalse(listener.source_ok(ip), ip)
        self.assertTrue(log.called)

    def test_mapped_and_tls_and_no_area_api(self):
        listener = self.listener('home', tls=True)              # TLS does not lift the filter
        with mock.patch('web.server.log_throttled'):
            self.assertFalse(listener.source_ok('::ffff:' + PUBLIC))
            self.assertFalse(listener.source_ok(PUBLIC))
        self.assertTrue(listener.source_ok('::ffff:' + HOME))
        bare = WebListener('sys', {'enabled': True, 'host': '0.0.0.0', 'net': 'home'},
                           security=make_hook('sys', FakeSec()))   # no SysApi: the filter all the same
        self.assertTrue(bare.private_only)
        other = WebListener('bbs', {'enabled': True, 'host': '0.0.0.0', 'net': 'home'},
                            security=make_hook('bbs', FakeSec()))
        self.assertFalse(other.private_only or other.plain_public)

    def test_home_fails_closed(self):
        listener = self.listener('home')
        with mock.patch('core.security.private_source.is_private_source', side_effect=RuntimeError('x')):
            self.assertFalse(listener.source_ok(HOME))
            self.assertTrue(listener.source_ok('127.0.0.1'))        # loopback needs no helper

    def test_public_takes_every_source_with_a_warning(self):
        listener = self.listener('public')
        self.assertTrue(listener.plain_public)
        with mock.patch('web.server.log_throttled') as log:
            self.assertTrue(listener.source_ok(PUBLIC))
            self.assertTrue(log.called)
            log.reset_mock()
            self.assertTrue(listener.source_ok(HOME))
            self.assertFalse(log.called)

    def test_public_with_tls_no_warning_off_no_filter(self):
        listener = self.listener('public', tls=True)
        self.assertFalse(listener.plain_public)
        with mock.patch('web.server.log_throttled') as log:
            self.assertTrue(listener.source_ok(PUBLIC))
        self.assertFalse(log.called)
        self.assertTrue(self.listener('off').source_ok(PUBLIC))     # off: the loopback host is the filter


class TestFilterOnTheWire(WebEnv):
    """ the filter in the accept path (_verify): a peer counted as public gets no answer under 'home' """
    area = 'sys'
    extra_cfg = {'net': 'home'}

    def test_refused_at_accept(self):
        import http.client
        self.assertTrue(self.listener.private_only)
        with mock.patch('web.server._loopback_host', return_value=False), \
                mock.patch('core.security.private_source.is_private_source', return_value=False), \
                mock.patch('web.server.log_throttled'):
            c = self.conn()
            with self.assertRaises((http.client.HTTPException, OSError)):
                c.request('GET', '/api/session', headers={'Host': self.host()})
                c.getresponse().read()

    def test_counter_private_gets_the_page(self):
        with mock.patch('web.server._loopback_host', return_value=False), \
                mock.patch('core.security.private_source.is_private_source', return_value=True):
            c = self.conn()
            c.request('GET', '/api/session', headers={'Host': self.host()})
            self.assertEqual(c.getresponse().status, 200)


class TestLoginAudit(unittest.TestCase):
    def api(self, plain_public):
        sec = mock.Mock()
        api = SysApi.__new__(SysApi)
        api.listener = SimpleNamespace(plain_public=plain_public, security=sec)
        return api, sec

    def test_public_login_without_tls_audited(self):
        api, sec = self.api(True)
        api._audit_plain_public('MD1SYS', PUBLIC)
        sec.audit.assert_called_once_with('sysweb_plain_public', 'MD1SYS', PUBLIC)

    def test_counter_private_loopback_or_tls_not(self):
        for plain_public, ip in ((True, HOME), (True, '127.0.0.1'), (False, PUBLIC)):
            api, sec = self.api(plain_public)
            api._audit_plain_public('MD1SYS', ip)
            self.assertFalse(sec.audit.called, (plain_public, ip))

    def test_audit_error_never_fails_and_unknown_is_public(self):
        api, sec = self.api(True)
        sec.audit.side_effect = RuntimeError('x')
        api._audit_plain_public('MD1SYS', PUBLIC)                   # no raise
        self.assertFalse(_loopback_or_private('name.example'))
        self.assertFalse(_loopback_or_private(None))


class TestLoginWiring(WebEnv):
    """ the real login (HTTP, the System-Web API as in test_web_sys) writes the line - the peer counted as public """
    area = 'sys'

    def setUp(self):
        super().setUp()
        SysApi(self.listener, SysAccounts(user_db(), {'block_list': []}), StubFacade())

    def login(self):
        cookie, csrf = self.session(self.conn())
        c = self.conn()
        c.request('POST', '/api/login', body=json.dumps({'call': 'MD1SYS', 'password': PW}),
                  headers={'Host': self.host(), 'Cookie': cookie, 'X-CSRF': csrf, 'Content-Type': 'application/json'})
        r = c.getresponse()
        r.read()
        return r.status

    def lines(self):
        return [c[1][1] for c in self.sec.calls if c[0] == 'audit' and len(c[1]) > 1]

    def test_login_writes_the_line(self):
        self.listener.plain_public = True
        with mock.patch('web.api_sys._loopback_or_private', return_value=False):
            self.assertEqual(self.login(), 200)
        self.assertIn('sysweb_plain_public', self.lines())

    def test_counter_no_line_without_plain_public(self):
        with mock.patch('web.api_sys._loopback_or_private', return_value=False):
            self.assertEqual(self.login(), 200)
        self.assertIn('login', self.lines())
        self.assertNotIn('sysweb_plain_public', self.lines())


class _Api:
    def __init__(self, tls, net):
        self.listener = SimpleNamespace(ssl_ctx=object() if tls else None, security=FakeSec(), cfg={'net': net},
                                        sessions=SimpleNamespace(drop=lambda c: None))

    def _locked_out(self, req, what):
        return None

    def _account_ok(self, user, data=None):
        return True


class TestCheckTwo(unittest.TestCase):
    def req(self, ip):
        sess = SimpleNamespace(user='MD1SYS', data={'gui_role': 'admin'})
        return SimpleNamespace(ip=ip, session=sess, headers={'X-Act': '1'}, cookie='c', json=lambda: {})

    def refused(self, got):
        return got is not None and got.status == 403 and json.loads(got.body).get('key') == 'local'

    def test_tls_with_the_switch_off_is_403_local(self):
        gate = ActionGate(_Api(True, 'off'), ActionRegistry(), lambda: True)
        self.assertTrue(self.refused(gate.admit(self.req(DOC), 'ui:x', 'admin')))
        with mock.patch.object(gate.registry, 'names', return_value=['x']):
            self.assertTrue(self.refused(gate.sudo(self.req(DOC))))

    def test_with_the_switch_the_peer_passes(self):
        for tls in (False, True):
            for net in ('home', 'public'):
                gate = ActionGate(_Api(tls, net), ActionRegistry(), lambda: True)
                self.assertIsNone(gate.admit(self.req(DOC), 'ui:x', 'admin'), (tls, net))

    def test_a_bad_switch_is_off(self):
        gate = ActionGate(_Api(True, 'yes'), ActionRegistry(), lambda: True)
        self.assertTrue(self.refused(gate.admit(self.req(DOC), 'ui:x', 'admin')))


class TestNeverOverTheNet(unittest.TestCase):
    def test_net_admin_refuses_the_switch(self):
        from core.ui_port.net_admin import CORE_ONLY_TEXT, area_rule
        old = {'sys': {'net': 'off'}, 'gui': {}}
        for new in ({'sys': {'net': 'public'}, 'gui': {}}, {'sys': {'net': 'home'}, 'gui': {}}, {'sys': 'x'}):
            self.assertEqual(area_rule('web', old, new), CORE_ONLY_TEXT, new)
        self.assertNotEqual(area_rule('web', old, {'sys': {'net': 'off'}, 'gui': {}}), CORE_ONLY_TEXT)

    def test_an_import_keeps_the_local_value(self):
        from cfg import cfg_transfer
        tables = [v for k, v in vars(cfg_transfer).items() if isinstance(v, dict) and 'web' in v
                  and isinstance(v['web'], tuple) and ('sys', 'host') in v['web']]
        self.assertTrue(tables)
        self.assertTrue(all(('sys', 'net') in t['web'] for t in tables))


class TestSettingsModel(unittest.TestCase):
    def setUp(self):
        from gui.settings import web_model
        self.wm = web_model

    def test_schema_field_local_only(self):
        field = next(f for f in self.wm.fields('sys') if f['key'] == 'net')
        self.assertEqual(field['type'], 'choice')
        self.assertFalse(field['remote'])
        self.assertEqual([v for v, _n in field['choices']], ['off', 'home', 'public'])
        for lang in range(11):
            self.assertEqual(len({n for _v, n in self.wm.choice_names(field, lang)}), 3, lang)

    def test_start_hint(self):
        form = {'enabled': True, 'host': '192.0.2.10', 'net': 'off', 'allow_plain': True}
        self.assertEqual(self.wm.start_hint(form), ('down', 'web_hint_sys_net'))
        self.assertEqual(self.wm.start_hint(dict(form, net='home')), ('down', 'web_hint_plain'))
        # public without TLS: the second red warning in the start line (WEB-74: no extra row)
        self.assertEqual(self.wm.start_hint(dict(form, net='public')), ('down', 'web_sys_net_public'))
        self.assertEqual(self.wm.start_hint(dict(form, net='public', tls_cert='c', tls_key='k')),
                         ('up', 'web_hint_tls'))
        self.assertEqual(self.wm.start_hint(dict(form, host='127.0.0.1')), ('up', 'web_hint_local'))

    def test_red_warning_and_the_second_for_public(self):
        """ the first warning under the switch, the second (public) in the start line - see test_start_hint """
        from fnc.str_fnc import get_strTab
        form = {'host': '0.0.0.0', 'net': 'home'}
        tag, home = self.wm.sys_net_warning(form, 0)
        self.assertEqual(tag, 'down')
        self.assertEqual(home, get_strTab('web_sys_net_plain', 0))
        self.assertEqual(self.wm.sys_net_warning(dict(form, net='public'), 0), ('down', home))
        for lang in range(11):
            self.assertIn('TLS', get_strTab('web_sys_net_public', lang), lang)
        for quiet in (dict(form, net='off'), dict(form, tls_cert='c', tls_key='k'), dict(form, host='127.0.0.1')):
            self.assertIsNone(self.wm.sys_net_warning(quiet, 0), quiet)

    def test_widening_asks(self):
        ask = self.wm.needs_choice_confirm
        self.assertTrue(ask('net', 'off', 'home'))
        self.assertTrue(ask('net', 'home', 'public'))
        self.assertTrue(ask('net', 'off', 'public'))
        self.assertTrue(ask('net', 'junk', 'home'))
        self.assertFalse(ask('net', 'public', 'home'))
        self.assertFalse(ask('net', 'home', 'off'))
        self.assertFalse(ask('net', 'home', 'home'))

    def test_allowed_hosts_free_with_the_switch(self):
        self.assertIn('allowed_hosts', self.wm.sys_fixed({'net': 'off'}))
        for net in ('home', 'public'):
            fixed = self.wm.sys_fixed({'net': net})
            self.assertNotIn('allowed_hosts', fixed)
            self.assertIn('behind_proxy', fixed)
            self.assertIn('allow_plain', fixed)


class TestPage(unittest.TestCase):
    def test_login_warning_on_plain_http(self):
        import os
        root = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'web', 'static', 'sys')
        with open(os.path.join(root, 'index.html'), encoding='utf-8') as f:
            html = f.read()
        with open(os.path.join(root, 'sys.js'), encoding='utf-8') as f:
            js = f.read()
        self.assertIn('id="plain-warn" hidden', html)
        self.assertIn("$('plain-warn').hidden = !plainNet()", js)
        self.assertIn("location.protocol === 'http:' && !loop", js)


if __name__ == '__main__':
    unittest.main()
