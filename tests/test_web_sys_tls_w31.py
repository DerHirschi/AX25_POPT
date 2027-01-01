"""
PRIO 100 W3-1 (berichte/PLAN_P100_W2W3_R83.md W3-1): TLS for System-Web.

- stage A keeps TLS now (tls_cert / tls_key no longer ignored and cleared); proxy and allowed hosts still are; a host
  outside loopback does not start while web.sys.net is off (W3-2);
- with the certificate of the fixture: the login over HTTPS works, the cookie is __Host- and Secure; TLS 1.0 / 1.1
  are refused (the listener: TLS 1.2 at least); a key readable by others keeps System-Web from starting;
- ActionGate check 2: W3-1 had 'loopback or TLS'; since W3-2 (review W3-1 B1) 'loopback or web.sys.net on' - TLS
  alone opens nothing (tests/test_web_sys_net_w32.py); kept here: the old TLS rows with the switch;
- addresses plain (user decision, KOORDINATION 30.12.): only for an admin on a TLS listener; without TLS and for
  every other role the archive views stay masked;
- the GUI takes the remote GUI's files (web_model.gui_tls_files), never a redacted value.
Calls MD<n>xxx, addresses loopback and RFC 5737.
"""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)

import http.client
import json
import os
import shutil
import ssl
import tempfile
import unittest
from types import SimpleNamespace
from unittest import mock

from test_gui_net_client_r71 import make_cert
from test_web_server import LOCAL, FakeSec, WebEnv, make_hook
from web.server import WebListener
from test_web_sys import PW, StubFacade, SysAccounts, factory, user_db
from web.api_sys import SysApi
from web import register
from web.service import WebService
from web.sys_actions import ActionGate, ActionRegistry

HAS_OPENSSL = shutil.which('openssl') is not None
V4 = '198.51.100.31'


def _cert_dir():
    folder = tempfile.mkdtemp()
    cert, key = make_cert(folder, 'sysweb')
    return folder, cert, key


@unittest.skipUnless(HAS_OPENSSL and os.name == 'posix', 'openssl and POSIX mode bits needed')
class TestTlsLogin(WebEnv):
    """ the System-Web API (as test_web_sys.TestSysApi) over HTTPS with the fixture's certificate """
    area = 'sys'

    @classmethod
    def setUpClass(cls):
        cls.folder, cls.cert, cls.key = _cert_dir()
        cls.extra_cfg = {'tls_cert': cls.cert, 'tls_key': cls.key}

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.folder, True)

    def setUp(self):
        super().setUp()
        self.api = SysApi(self.listener, SysAccounts(user_db(), {'block_list': []}), StubFacade())

    def request(self, method, path, body=None, cookie='', csrf=''):
        c = self.conn()
        headers = {'Host': self.host()}
        if cookie:
            headers['Cookie'] = cookie
        if method != 'GET':
            headers.update({'X-CSRF': csrf, 'Content-Type': 'application/json'})
        c.request(method, path, body=json.dumps(body or {}) if method != 'GET' else None, headers=headers)
        r = c.getresponse()
        raw = r.read()
        return r.status, (json.loads(raw) if raw else {}), r.getheader('Set-Cookie')

    def conn(self, listener=None):
        ctx = ssl.create_default_context(cafile=self.cert)
        ctx.check_hostname = False
        c = http.client.HTTPSConnection(LOCAL, (listener or self.listener).address[1], timeout=5, context=ctx)
        self.addCleanup(c.close)
        return c

    def test_login_over_tls_and_a_secure_cookie(self):
        self.assertIsNotNone(self.listener.ssl_ctx)
        self.assertEqual(self.listener.ssl_ctx.minimum_version, ssl.TLSVersion.TLSv1_2)
        cookie, csrf = self.session(self.conn())
        status, data, set_cookie = self.request('POST', '/api/login', {'call': 'MD1SYS', 'password': PW}, cookie,
                                                csrf)
        self.assertEqual((status, data['role']), (200, 'admin'))
        self.assertTrue(set_cookie.startswith('__Host-popt_sys='))
        self.assertIn('Secure', set_cookie)

    def test_tls_1_0_and_1_1_refused(self):
        for version in (ssl.TLSVersion.TLSv1, ssl.TLSVersion.TLSv1_1):
            with self.subTest(version=version):
                ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
                ctx.check_hostname = False
                ctx.verify_mode = ssl.CERT_NONE
                try:
                    ctx.minimum_version = version
                    ctx.maximum_version = version
                except (ValueError, ssl.SSLError):
                    continue                                    # this OpenSSL cannot even offer it: refused
                c = http.client.HTTPSConnection(LOCAL, self.listener.address[1], timeout=5, context=ctx)
                self.addCleanup(c.close)
                with self.assertRaises((ssl.SSLError, OSError)):
                    c.request('GET', '/api/session', headers={'Host': self.host()})
                    c.getresponse().read()

    def test_counter_plain_http_on_the_tls_port_gets_no_page(self):
        c = http.client.HTTPConnection(LOCAL, self.listener.address[1], timeout=3)
        self.addCleanup(c.close)
        with self.assertRaises((http.client.HTTPException, OSError)):
            c.request('GET', '/api/session', headers={'Host': self.host()})
            c.getresponse().read()


@unittest.skipUnless(HAS_OPENSSL and os.name == 'posix', 'openssl and POSIX mode bits needed')
class TestTlsService(unittest.TestCase):
    def setUp(self):
        self.addCleanup(register.set_active, None)
        self.folder, self.cert, self.key = _cert_dir()
        self.addCleanup(shutil.rmtree, self.folder, True)
        self.cleared = []

    def start(self, **sys_cfg):
        cfg = dict(enabled=True, host=LOCAL, tls_cert=self.cert, tls_key=self.key)
        cfg.update(sys_cfg)
        svc = WebService(get_cfg=lambda: {'sys': cfg}, listener_factory=factory,
                         sys_accounts=SysAccounts(user_db(), {'block_list': []}),
                         clear_cfg=lambda area, values: self.cleared.append((area, values)))
        self.addCleanup(svc.stop)
        return svc, svc.start()['sys']

    def test_stage_a_keeps_tls_now(self):
        svc, problem = self.start()
        self.assertEqual(problem, '')
        listener = svc.listeners['sys']
        self.assertIsNotNone(listener.ssl_ctx)
        self.assertEqual((listener.cfg['tls_cert'], listener.cfg['tls_key']), (self.cert, self.key))
        self.assertEqual(self.cleared, [])                      # nothing cleared any more
        self.assertTrue(listener.refuse_proxy_headers)          # the proxy: W3-3

    def test_still_this_computer_only(self):
        svc, problem = self.start(host='0.0.0.0')
        self.assertTrue(problem)
        self.assertNotIn('sys', svc.listeners)

    def test_a_key_others_can_read_keeps_it_from_starting(self):
        os.chmod(self.key, 0o640)
        svc, problem = self.start()
        self.assertIn('chmod 600', problem)
        self.assertNotIn('sys', svc.listeners)
        os.chmod(self.key, 0o600)
        svc, problem = self.start()
        self.assertEqual(problem, '')


class _Api:
    def __init__(self, tls, net='home'):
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

    def test_loopback_or_the_net_switch(self):
        # W3-2: the switch decides, TLS or not (TLS without the switch: tests/test_web_sys_net_w32.py)
        for tls, net, ip, ok in ((False, 'off', '127.0.0.1', True), (False, 'off', '192.0.2.5', False),
                                 (True, 'off', '192.0.2.5', False), (True, 'home', '192.0.2.5', True),
                                 (False, 'public', '192.0.2.5', True), (True, 'off', '127.0.0.1', True)):
            with self.subTest(tls=tls, net=net, ip=ip):
                gate = ActionGate(_Api(tls, net), ActionRegistry(), lambda: True)
                got = gate.admit(self.req(ip), 'ui:x', 'admin')
                if ok:
                    self.assertIsNone(got)
                else:
                    self.assertEqual((got.status, json.loads(got.body)['key']), (403, 'local'))

    def test_sudo_the_same(self):
        for tls, net, ok in ((False, 'off', False), (True, 'off', False), (True, 'home', True)):
            gate = ActionGate(_Api(tls, net), ActionRegistry(), lambda: True)
            with mock.patch.object(gate.registry, 'names', return_value=['x']):
                got = gate.sudo(self.req('192.0.2.5'))
            refused = got.status == 403 and json.loads(got.body).get('key') == 'local'
            self.assertEqual(refused, not ok, tls)

    def test_a_net_check_that_fails_is_off(self):
        api = _Api(True)
        api.listener = SimpleNamespace()                        # no cfg at all
        gate = ActionGate(api, ActionRegistry(), lambda: True)
        self.assertFalse(gate._net_on())


class TestPlainForAdminWithTls(unittest.TestCase):
    ROWS = {'rows': [{'t': 1798400000.0, 'service': 'web', 'action': 'login_ok', 'call': 'MD1ABC', 'ip': V4,
                      'detail': {'peer': 'gw.example.net'}}], 'more': False}

    def plain_for(self, tls, role):
        from web.sys_bridge import SysBridge
        bridge = SysBridge(None, None, tls=tls)
        return bridge._plain(SimpleNamespace(session=SimpleNamespace(data={'gui_role': role})))

    def test_only_an_admin_on_tls(self):
        self.assertTrue(self.plain_for(True, 'admin'))
        for tls, role in ((False, 'admin'), (True, 'operator'), (True, 'viewer'), (True, '')):
            with self.subTest(tls=tls, role=role):
                self.assertFalse(self.plain_for(tls, role))

    def test_archive_view_plain_or_masked(self):
        from web.sys_views import render
        masked = json.dumps(render('sec.audit', self.ROWS, 0))
        plain = json.dumps(render('sec.audit', self.ROWS, 0, plain=True))
        self.assertNotIn(V4, masked)
        self.assertNotIn('gw.example.net', masked)
        self.assertIn(V4, plain)
        self.assertIn('gw.example.net', plain)
        # a view without plain_ok ignores plain
        self.assertEqual(render('ports', [], 0, plain=True), render('ports', [], 0))


class TestJobPath(unittest.TestCase):
    """ job_done: plain only from an entry stored with plain True; old entries (int, 3-tuple) stay masked """
    ROWS = TestPlainForAdminWithTls.ROWS

    def view_of(self, job):
        from web.sys_bridge import SysBridge
        bridge = SysBridge(None, None, tls=True)
        entry = {'calls': {}, 'jobs': {'7': job}}
        event = bridge._event(entry, {'kind': 'job_done', 'f': {'id': 7, 'name': 'sec.audit', 'result': self.ROWS}})
        return json.dumps(event['f'].get('view'))

    def test_plain_only_when_stored(self):
        self.assertIn(V4, self.view_of((0, frozenset(), 'sec.audit', True)))
        for job in ((0, frozenset(), 'sec.audit', False), (0, frozenset(), 'sec.audit'), 0,
                    (0, frozenset(), 'sec.audit', 'yes')):
            with self.subTest(job=job):
                got = self.view_of(job)
                self.assertNotIn(V4, got)
                self.assertIn('rows', got)

    def test_a_facade_token_stays_a_token(self):
        from web.sys_views import render
        rows = {'rows': [{'t': 1798400000.0, 'service': 'web', 'action': 'login_ok', 'ip': '***#ab12'}],
                'more': False}
        self.assertIn('***#ab12', json.dumps(render('sec.audit', rows, 0, plain=True)))


class TestHsts(unittest.TestCase):
    """ review W3-1: no HSTS on a loopback bind (a browser keys it by host name - every http://localhost service
    would be forced to HTTPS); with TLS on another host it stays """

    def headers(self, host):
        listener = WebListener('sys', {'enabled': True, 'host': host, 'tls_cert': '/x/c.pem', 'tls_key': '/x/k.pem'},
                               security=make_hook('sys', FakeSec()))
        return ' '.join(listener.security_headers)

    def test_loopback_none_else_hsts(self):
        for host in ('127.0.0.1', 'localhost', '::1', '127.0.0.2'):
            self.assertNotIn('Strict-Transport-Security', self.headers(host), host)
        for host in ('192.0.2.10', '0.0.0.0', 'popt.example'):
            self.assertIn('Strict-Transport-Security', self.headers(host), host)


class TestGuiFiles(unittest.TestCase):
    def test_the_remote_gui_files_never_a_mark(self):
        from gui.settings import web_model as wm
        self.assertEqual(wm.gui_tls_files({'gui': {'tls_cert': '/x/c.pem', 'tls_key': '/x/k.pem'}}),
                         ('/x/c.pem', '/x/k.pem'))
        self.assertEqual(wm.gui_tls_files({'gui': {'tls_cert': '***', 'tls_key': '/x/k.pem'}}), ('', ''))
        for bad in ({}, None, {'gui': None}, {'gui': 'x'}, 'x'):
            self.assertEqual(wm.gui_tls_files(bad), ('', ''), bad)


if __name__ == '__main__':
    unittest.main()
