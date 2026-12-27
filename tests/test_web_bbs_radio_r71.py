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
from web.security_hook import WebSecurity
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
        # a station with its rights check (the core's cli_sysop_check); no CLI sysop among the test calls
        self.api = RadioBbsApi(self.listener, self.accounts, BbsWebFacade(self.db), cli_sysop=lambda call: False)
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

    def test_via_on_every_call_that_takes_it(self):
        """ spec §5a/§8: via='netrom_ip' with every security call of the radio listener the engine takes it in """
        class Engine:
            def __init__(self):
                self.calls = []

            def accept(self, service, ip, port_id=-1):              # no via in the engine (today)
                self.calls.append(('accept', {}))
                return True

            def allow(self, service, ip, via=''):                   # a later engine
                self.calls.append(('allow', {'via': via}))
                return True

            def audit(self, service, action, call='', ip='', **detail):
                self.calls.append(('audit', detail))
        eng = Engine()
        hook = RadioWebSecurity(get_security=lambda: eng, probe=lambda d, e: '', report=lambda *a, **k: None)
        self.assertTrue(hook.admit(RADIO_PEER))                     # not refused: via not forced on it
        self.assertTrue(hook.allow(RADIO_PEER))
        hook.audit('radio_login_refused', 'MD4ADM', RADIO_PEER, why='role')
        self.assertEqual(eng.calls, [('accept', {}), ('allow', {'via': 'netrom_ip'}),
                                     ('audit', {'why': 'role', 'via': 'netrom_ip'})])
        lan = WebSecurity('bbs', get_security=lambda: eng, probe=lambda d, e: '')
        eng.calls.clear()
        lan.allow(RADIO_PEER)
        lan.audit('login', 'MD1ABC', RADIO_PEER)
        self.assertEqual(eng.calls, [('allow', {'via': ''}), ('audit', {})])   # the LAN listener without via

    def test_via_on_every_report_of_a_login(self):
        """ the radio listener's report and audit calls over a real login: all with via """
        sec = FakeSec()
        got = []
        sec.report = lambda *a, **k: got.append(('report', a[2], k.get('via')))
        sec.audit = lambda *a, **k: got.append(('audit', a[1], k.get('via')))
        with mock.patch('core.security.get_security', lambda: sec):
            hook = RadioWebSecurity(get_security=lambda: sec, probe=lambda d, e: '')
            hook.login_fail(RADIO_PEER, 'MD1ABC', 'pw')
            hook.login_ok(RADIO_PEER, 'MD1ABC')
            hook.audit('login', 'MD1ABC', RADIO_PEER)
            hook.refuse(RADIO_PEER)
        self.assertEqual([g[2] for g in got], ['netrom_ip'] * 4, got)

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

    def test_two_connections_per_sender_the_third_refused(self):
        with mock.patch.object(ip_servers, 'peer_allowed', lambda ip: True):
            first, second = self.conn(), self.conn()
            self.assertEqual(self.req(first, 'GET', '/lite/')[0], 200)
            self.assertEqual(self.req(second, 'GET', '/lite/')[0], 200)
            third = self.conn()
            with self.assertRaises((ConnectionError, http.client.HTTPException, OSError)):
                self.req(third, 'GET', '/lite/')
            self.assertEqual(self.listener.gate._open, {LOCAL: 2})
            first.close()
            second.close()
            end = time.monotonic() + 3
            while self.listener.gate._open and time.monotonic() < end:
                time.sleep(0.02)
            self.assertEqual(self.listener.gate._open, {})      # the places are free again

    def test_gate_limits(self):
        gate = self.listener.gate
        self.assertEqual((gate.max_conn, gate.max_per_ip, gate.per_min), (2, 2, 6))
        self.assertEqual(self.listener.cfg['max_conn_ip'], 2)
        self.assertEqual(ip_servers.RADIO_MAX_PER_IP, 1)        # telnet and mail keep 1 per sender
        self.assertTrue(gate.enter(RADIO_PEER, now=0.0))
        self.assertTrue(gate.enter(RADIO_PEER, now=0.1))
        self.assertFalse(gate.enter(RADIO_PEER, now=0.2))       # the third of the same sender
        self.assertFalse(gate.enter('10.0.0.8', now=0.3))       # a second sender while the first holds two
        gate.leave(RADIO_PEER)
        self.assertTrue(gate.enter('10.0.0.8', now=0.4))
        gate.leave(RADIO_PEER)
        gate.leave('10.0.0.8')
        for i in range(4):                                      # 6 new per sender and minute
            self.assertTrue(gate.enter(RADIO_PEER, now=1.0 + i))
            gate.leave(RADIO_PEER)
        self.assertFalse(gate.enter(RADIO_PEER, now=10.0))
        self.assertTrue(gate.enter(RADIO_PEER, now=61.0))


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

    def login_with(self, call='MD1ABC', **patch):
        """ one login on its own connection, closed again (the radio gate holds 2 per sender) """
        with mock.patch.multiple(ip_servers, **patch) if patch else mock.patch.object(ip_servers, 'VIA', 'netrom_ip'):
            self.cookies.clear()
            c = self.conn()
            try:
                return self.login(c, call)[0]
            finally:
                c.close()
                end = time.monotonic() + 3
                while self.listener.gate._open and time.monotonic() < end:
                    time.sleep(0.02)

    def test_the_one_rule_of_ip_servers(self):
        """ ip_servers.radio_login_refused (DEV-Core ad73b1dbe) decides as well: own call, CLI sysop, a broken check """
        from cfg import log_helpers
        self.addCleanup(log_helpers._THROTTLE.reset, ('nrip_radio_login', 'RuntimeError'))   # no trace in other tests
        self.assertEqual(self.login_with(own_calls=lambda: {'MD1ABC'}), 401)              # an own call
        self.api._cli_sysop = lambda call: call == 'MD1ABC'                                # CLI routing_sysop / all
        self.assertEqual(self.login_with(own_calls=lambda: set()), 401)
        self.api._cli_sysop = None                                                         # no rights check
        self.addCleanup(log_helpers._THROTTLE.reset, ('nrip_radio_login', 'no_rights_check'))
        self.assertEqual(self.login_with(own_calls=lambda: set()), 401)                    # refused (65f8e5ee2)
        self.api._cli_sysop = lambda call: False
        self.assertEqual(self.login_with(own_calls=mock.Mock(side_effect=RuntimeError('x'))), 401)   # fail closed
        self.assertEqual(self.login_with(own_calls=lambda: set()), 200)
        whys = [k.get('why') for n, a, k in self.sec.calls if n == 'audit' and a[1] == 'radio_login_refused']
        self.assertEqual(whys, ['sysop'] * 4)

    def test_the_rule_gets_the_cli_rights_and_user_db(self):
        seen = []
        with mock.patch.object(ip_servers, 'radio_login_refused',
                               lambda call, cli_sysop=None, user_db=None: seen.append((call, cli_sysop, user_db))):
            self.api._cli_sysop, self.api._user_db = 'CLI', 'DB'
            self.assertEqual(self.login_with(), 200)
        self.assertEqual(seen, [('MD1ABC', 'CLI', 'DB')])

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

    def test_sysop_checks_from_the_core(self):
        svc = self.service()
        self.assertEqual(svc.sysop_checks_for_radio(), (None, None))       # no core: no CLI rights step
        db = object()
        svc.popt_core = mock.Mock(userDB=db)
        with mock.patch.object(ip_servers, 'cli_sysop_check', lambda core: ('check', core)):
            check, user_db = svc.sysop_checks_for_radio()
        self.assertEqual((check, user_db), (('check', svc.popt_core), db))

    def test_waits_without_popt0(self):
        self.kernel.dev['exists'] = False
        svc = self.service()
        svc.start()
        self.assertEqual((svc.radio.second.state, svc.radio.second.reason), ('waiting', 'no_device'))


class TestWarning(unittest.TestCase):
    """ SECURITY>WEB-51 KANN 2: the warning for the switch web.bbs, in every language (setup check and help) """
    LANGS = ('de', 'en', 'nl', 'fr', 'cz', 'pl', 'pt', 'it', 'ru', 'ua', 'esp')

    def test_setup_check_warns_when_web_bbs_on(self):
        from core.wizard import setup_check
        from cfg.string_tab_wizard import STR_TABLE_WIZARD
        cfg = Kernel(10095).cfg

        def keys(c):
            return [f.text_key for f in setup_check._check_netrom_ip(c)]
        self.assertIn('wz_ck_nrip_web_plain', keys(cfg))
        cfg['servers'] = {'web.bbs': {'on': False, 'port': 10095}, 'pop3': {'on': True, 'port': 10094}}
        self.assertNotIn('wz_ck_nrip_web_plain', keys(cfg))
        texts = STR_TABLE_WIZARD['wz_ck_nrip_web_plain']
        self.assertEqual(len(texts), 11)
        self.assertIn('Klartext über Funk', texts[0])
        self.assertIn('plain text', texts[1])
        self.assertTrue(all('admin' in t and 'sysop' in t.lower() for t in texts))

    def test_help_topic_in_every_language(self):
        import os
        root = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'data', 'help')
        for lang in self.LANGS:
            with open(os.path.join(root, lang, 'topics', 'weblite.txt'), encoding='utf-8') as f:
                text = f.read()
            self.assertIn('@short ', text, lang)
            self.assertIn('admin', text.lower(), lang)
            self.assertIn('telne', text.lower(), lang)
            self.assertTrue(all(len(line) <= 79 for line in text.splitlines()[1:]), lang)


if __name__ == '__main__':
    unittest.main()
