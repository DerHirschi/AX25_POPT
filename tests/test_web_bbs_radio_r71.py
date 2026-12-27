"""
R71 PRIO 105 (SERVER_NETROM_IP.md §5a/§6, N186): BBS-Web /lite over the NET/ROM IP - web/radio_bbs.py.
The helper's false kernel interface (ip_servers.set_provider) puts kernel.ip on 127.0.0.1, so the second listener
binds on loopback; a loopback sender is never allowed over radio, so the way in is tested with peer_allowed
patched. Calls MD<n>xxx, addresses RFC 5737 / the radio net placeholder 10.0.0.x.
"""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)

import http.client
import json
import socket
import time
import unittest
from unittest import mock

from bbs.bbs_web_facade import BbsWebFacade
from core.routing.ip import ip_servers
from web import radio_bbs
from web.auth import Account, STATE_FULL, hash_web_password
from web.radio_bbs import RadioBbs, RadioBbsApi, RadioListener, RadioWebSecurity
from web.server import WebListener
from web.service import WebService
from tests.test_web_bbs_facade import RefDB
from tests.test_web_server import FakeSec, LOCAL, make_hook

PW = 'korrekt-pferd-42'
HASH = hash_web_password(PW)
RADIO_PEER = '10.0.0.7'


class Accounts:
    def __init__(self, **accounts):
        self.accounts = accounts

    def lookup(self, call):
        return self.accounts.get(call)


def free_port() -> int:
    s = socket.socket()
    s.bind((LOCAL, 0))
    port = s.getsockname()[1]
    s.close()
    return port


class Kernel:
    def __init__(self, port, on=True):
        self.cfg = dict(my_ip='10.0.0.1', my_bits=24, kernel=dict(enabled=True, dev='popt0', ip=LOCAL, bits=32),
                        servers={'web.bbs': {'on': on, 'port': port}}, allowed_nets=[])
        self.dev = dict(exists=True, operstate='unknown')

    def __call__(self):
        return self.cfg, self.dev


def radio_security(sec, reports):
    return RadioWebSecurity(get_security=lambda: sec, probe=lambda d, e: '', client_ip=None,
                            fail_kinds=('http_bad', 'slow_client'),
                            report=lambda *a, **k: reports.append((a, k)))


class Env(unittest.TestCase):
    def setUp(self):
        self.addCleanup(ip_servers._reset_for_tests)
        self.sec = FakeSec()
        self.reports = []
        self.db = RefDB()
        self.db.add_in('P', 'MD1ABC', from_call='MD2XYZ', subject=b'Hallo', msg=b'Zeile 1')
        self.accounts = Accounts(MD1ABC=Account('MD1ABC', HASH, STATE_FULL),
                                 MD4ADM=Account('MD4ADM', HASH, STATE_FULL, role='admin'))
        self.listener = RadioListener({'enabled': True, 'host': LOCAL}, LOCAL, 0,
                                      security=radio_security(self.sec, self.reports))
        self.listener.cfg['port'] = 0
        self.api = RadioBbsApi(self.listener, self.accounts, BbsWebFacade(self.db))
        self.assertEqual(self.listener.start(), '')
        self.addCleanup(self.listener.stop)
        self.port = self.listener.address[1]
        self.cookies = {}

    def conn(self):
        c = http.client.HTTPConnection(LOCAL, self.port, timeout=5)
        self.addCleanup(c.close)
        return c

    def req(self, c, method, path, body=None, csrf=''):
        h = {'Host': f'{LOCAL}:{self.port}'}
        if self.cookies:
            h['Cookie'] = '; '.join(f'{k}={v}' for k, v in self.cookies.items())
        data = None
        if body is not None:
            data = json.dumps(body).encode()
            h['Content-Type'] = 'application/json'
        if csrf:
            h['X-CSRF'] = csrf
        c.request(method, path, body=data, headers=h)
        r = c.getresponse()
        raw = r.read()
        for value in r.headers.get_all('Set-Cookie') or []:
            name, _, rest = value.partition('=')
            self.cookies[name.strip()] = rest.split(';', 1)[0]
        return r.status, raw, r

    def login(self, c, call='MD1ABC'):
        status, raw, _ = self.req(c, 'GET', '/api/session')
        csrf = json.loads(raw)['csrf']
        status, raw, _ = self.req(c, 'POST', '/api/login', {'call': call, 'password': PW}, csrf)
        return status, json.loads(raw)


class TestConfig(unittest.TestCase):
    def test_radio_cfg_plain_bound_and_slow(self):
        cfg = radio_bbs.radio_cfg({'enabled': True, 'host': '0.0.0.0', 'tls_cert': '/x/c.pem', 'tls_key': '/x/k',
                                   'behind_proxy': True, 'converse': True, 'aprs_map': True, 'idle_minutes': 1},
                                  '10.0.0.2', 10095)
        self.assertEqual((cfg['host'], cfg['port']), ('10.0.0.2', 10095))
        self.assertEqual((cfg['tls_cert'], cfg['tls_key'], cfg['behind_proxy'], cfg['allow_plain']),
                         ('', '', False, True))
        self.assertEqual((cfg['converse'], cfg['aprs_map']), (False, False))
        self.assertEqual(cfg['max_conn'], ip_servers.RADIO_MAX_CONN)
        self.assertGreaterEqual(cfg['keepalive'], 120)
        self.assertGreaterEqual(cfg['idle_minutes'], 2)
        self.assertEqual((RadioListener.first_byte_timeout, RadioListener.send_min_rate), (60.0, 20.0))
        self.assertIsNone(WebListener.first_byte_timeout)       # the LAN listener keeps its own limits

    def test_lite_pages_small_and_own(self):
        files = radio_bbs.load_lite()
        self.assertIs(files['/'], files['/lite/index.html'])
        self.assertIs(files['/lite'], files['/lite/index.html'])
        self.assertNotIn('/bbs.js', files)
        self.assertNotIn('/app.css', files)                     # no common assets over radio
        self.assertNotIn('/popt_logo.png', files)
        size = sum(len(files[p].body) for p in ('/lite/index.html', '/lite/lite.js'))
        self.assertLess(size, 8 * 1024)
        page = files['/lite/index.html'].body.decode()
        self.assertIn('Passwörter gehen im Klartext über Funk', page)
        self.assertNotIn('<style', page)                          # CSP style-src 'self'
        self.assertNotIn('onclick=', page)
        js = files['/lite/lite.js'].body.decode()
        self.assertNotIn('innerHTML', js)                         # data only by textContent
        self.assertNotIn('/api/register', js)
        self.assertNotIn('/api/password', js)


class TestSecurityHook(unittest.TestCase):
    def test_every_report_carries_the_radio_way(self):
        captured = []
        with mock.patch.object(ip_servers, 'report', lambda *a, **k: captured.append((a, k))):
            hook = RadioWebSecurity(get_security=lambda: FakeSec(), probe=lambda d, e: '',
                                    fail_kinds=('http_bad', 'slow_client'))
            hook.bad_request(RADIO_PEER, 'x')
            hook.slow_client(RADIO_PEER)
            hook.login_fail(RADIO_PEER, 'MD1ABC', 'pw')
            hook.refuse(RADIO_PEER)
        self.assertEqual([a[2] for a, _ in captured], ['http_bad', 'slow_client', 'login_fail', 'not_whitelisted'])
        self.assertTrue(all(a[1] == RADIO_PEER and a[0] == 'web_bbs' for a, _ in captured))

    def test_real_report_adds_via(self):
        sec = FakeSec()
        got = []
        sec.report = lambda *a, **k: got.append((a, k))
        with mock.patch('core.security.get_security', lambda: sec):
            RadioWebSecurity(get_security=lambda: sec, probe=lambda d, e: '',
                             fail_kinds=('http_bad', 'slow_client')).slow_client(RADIO_PEER)
        self.assertEqual(got[0][1].get('via'), 'netrom_ip')

    def test_no_service_registration(self):
        sec = FakeSec()
        hook = RadioWebSecurity(get_security=lambda: sec, probe=lambda d, e: '', report=lambda *a, **k: None)
        hook.register((LOCAL, 1))
        hook.unregister()
        self.assertEqual([c for c in sec.calls if 'service' in c[0]], [])     # web_bbs stays the LAN listener's


class TestSenders(Env):
    def test_loopback_never_over_radio(self):
        c = self.conn()
        with self.assertRaises((ConnectionError, http.client.HTTPException, OSError)):
            self.req(c, 'GET', '/lite/')
        self.assertEqual([a[2] for a, _ in self.reports], ['not_whitelisted'])
        self.assertEqual(self.reports[0][1].get('server'), 'web.bbs')
        self.assertEqual([c for c in self.sec.calls if c[0] == 'accept'], [])   # refused before anything

    def test_one_connection_per_sender(self):
        with mock.patch.object(ip_servers, 'peer_allowed', lambda ip: True):
            first = self.conn()
            self.assertEqual(self.req(first, 'GET', '/lite/')[0], 200)
            second = self.conn()
            with self.assertRaises((ConnectionError, http.client.HTTPException, OSError)):
                self.req(second, 'GET', '/lite/')
            first.close()
            end = time.monotonic() + 3
            while self.listener.gate._open and time.monotonic() < end:
                time.sleep(0.02)
            self.assertEqual(self.listener.gate._open, {})      # the place is free again


class TestPagesAndApi(Env):
    def setUp(self):
        super().setUp()
        patcher = mock.patch.object(ip_servers, 'peer_allowed', lambda ip: True)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_lite_served_full_bbs_not(self):
        c = self.conn()
        status, raw, r = self.req(c, 'GET', '/')
        self.assertEqual(status, 200)
        self.assertIn('Klartext über Funk'.encode(), raw)
        self.assertIn('script-src', r.getheader('Content-Security-Policy'))
        self.assertEqual(self.req(c, 'GET', '/lite/lite.js')[0], 200)
        self.assertEqual(self.req(c, 'GET', '/bbs.js')[0], 404)
        self.assertEqual(self.req(c, 'GET', '/app.css')[0], 404)

    def test_login_read_and_no_admin(self):
        c = self.conn()
        status, answer = self.login(c)
        self.assertEqual(status, 200, answer)
        self.assertIn('popt_bbs_nr', self.cookies)                  # its own cookie
        status, raw, _ = self.req(c, 'GET', '/api/mail?box=P')
        self.assertEqual(status, 200)
        self.assertEqual([i['subject'] for i in json.loads(raw)['items']], ['Hallo'])
        self.cookies.clear()
        status, answer = self.login(c, 'MD4ADM')
        self.assertEqual(status, 401)                               # like a wrong password
        self.assertIn(('audit', ('web_bbs', 'radio_login_refused')),
                      [(n, a[:2]) for n, a, _ in self.sec.calls])

    def test_no_registration_no_password_change(self):
        self.assertNotIn(('POST', '/api/register'), self.listener.app.routes)
        self.assertNotIn(('POST', '/api/password'), self.listener.app.routes)
        c = self.conn()
        self.login(c)
        self.assertEqual(self.req(c, 'POST', '/api/register', {}, 'x')[0], 404)


class TestService(unittest.TestCase):
    """ the BBS area starts the second listener; it opens on kernel.ip only with the switch, stops with the area """

    def setUp(self):
        self.addCleanup(ip_servers._reset_for_tests)
        self.addCleanup(ip_servers.set_provider, None)
        self.sec = FakeSec()
        self.radio_port = free_port()
        self.kernel = Kernel(self.radio_port)
        ip_servers.set_provider(self.kernel)
        self.db = RefDB()

    def factory(self, area, cfg):
        li = WebListener(area, cfg, security=make_hook(area, self.sec))
        li.cfg['port'] = 0
        return li

    def service(self):
        svc = WebService(get_cfg=lambda: {'bbs': {'enabled': True, 'host': LOCAL}},
                         accounts=Accounts(MD1ABC=Account('MD1ABC', HASH, STATE_FULL)),
                         facade=BbsWebFacade(self.db), notify=lambda *a: None, listener_factory=self.factory,
                         get_bbs=lambda: None, get_security=lambda: self.sec)
        self.addCleanup(svc.stop)
        return svc

    def test_switch_on_listens_on_kernel_ip(self):
        with mock.patch.object(radio_bbs, 'RadioWebSecurity',
                               lambda: radio_security(self.sec, [])):
            svc = self.service()
            svc.start()
            self.assertIsInstance(svc.radio, RadioBbs)
            self.assertEqual(svc.radio.second.state, 'listening')
            self.assertEqual(svc.radio.listener.address, (LOCAL, self.radio_port))
            self.assertIn(self.radio_port, ip_servers.listening_ports())
            self.assertIsNot(svc.radio.listener.sessions, svc.listeners['bbs'].sessions)
            svc.stop()
            self.assertIsNone(svc.radio)
            self.assertNotIn(self.radio_port, ip_servers.listening_ports())
            self.assertNotIn('web.bbs', ip_servers._listeners)

    def test_switch_off_no_listener(self):
        self.kernel.cfg['servers']['web.bbs']['on'] = False
        svc = self.service()
        svc.start()
        self.assertEqual(svc.radio.second.state, 'off')
        self.assertIsNone(svc.radio.listener)

    def test_waits_without_popt0(self):
        self.kernel.dev['exists'] = False
        svc = self.service()
        svc.start()
        self.assertEqual((svc.radio.second.state, svc.radio.second.reason), ('waiting', 'no_device'))


if __name__ == '__main__':
    unittest.main()
