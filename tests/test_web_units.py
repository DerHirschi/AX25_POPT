""" DEV-Web W0: settings, sessions, routes, static files – no network. """
import os
import shutil
import tempfile
import unittest

from web.app import App
from web.security_hook import WebSecurity, is_tls_hello
from web.session import SessionStore
from web.static_files import load_area
from web.web_cfg import (AREAS, BROWSER_BLOCKED_PORTS, clean_area_cfg, clean_web_cfg, getNew_web_cfg, is_loopback,
                         start_problem)


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


class TestWebCfg(unittest.TestCase):
    def test_off_by_default_and_loopback(self):
        cfg = getNew_web_cfg()
        for area in ('bbs', 'sys'):
            self.assertFalse(cfg[area]['enabled'])
            self.assertEqual(cfg[area]['host'], '127.0.0.1')
            self.assertFalse(cfg[area]['behind_proxy'])
        self.assertNotEqual(cfg['bbs']['port'], cfg['sys']['port'])

    def test_invalid_values_fall_back(self):
        cfg = clean_area_cfg('bbs', {'port': 70000, 'max_conn': 'x', 'enabled': 1, 'keepalive': True,
                                     'allowed_hosts': ['BBS.Example.org', 5, ''], 'future_key': {'a': 1}})
        self.assertEqual(cfg['port'], 10081)
        self.assertEqual(cfg['max_conn'], 16)
        self.assertFalse(cfg['enabled'])
        self.assertEqual(cfg['keepalive'], 15.0)
        self.assertEqual(cfg['allowed_hosts'], ['bbs.example.org'])
        self.assertEqual(cfg['future_key'], {'a': 1})
        self.assertEqual(clean_web_cfg(None)['sys']['port'], 10082)

    def test_default_ports_not_blocked_by_browsers(self):
        cfg = getNew_web_cfg()
        for area in AREAS:
            self.assertNotIn(cfg[area]['port'], BROWSER_BLOCKED_PORTS, area)
        self.assertIn(10080, BROWSER_BLOCKED_PORTS)
        self.assertIn('blocked by browsers', start_problem('sys', clean_area_cfg('sys', {'port': 10080})))
        self.assertIn('blocked by browsers', start_problem('bbs', clean_area_cfg('bbs', {'port': 6667})))

    def test_allow_plain_switch(self):
        for area in AREAS:
            cfg = clean_area_cfg(area, {'host': '192.0.2.10'})
            self.assertFalse(cfg['allow_plain'])
            self.assertTrue(start_problem(area, cfg))
            # own switch per area (N51, KOORDINATION): only this area's switch counts; System-Web (PRIO 100
            # W3-2): web.sys.net decides, allow_plain has no effect there
            self.assertEqual(start_problem(area, dict(cfg, allow_plain=True)) == '', area != 'sys', area)
        web = clean_web_cfg({'bbs': {'host': '192.0.2.10', 'allow_plain': True}, 'sys': {'host': '192.0.2.10'}})
        self.assertEqual(start_problem('bbs', web['bbs']), '')
        self.assertIn('web.sys.net', start_problem('sys', web['sys']))
        self.assertEqual(start_problem('sys', dict(web['sys'], net='home')), '')

    def test_start_needs_real_security(self):
        self.assertEqual(start_problem('bbs', clean_area_cfg('bbs', {}), security_active=False),
                         'security system not running')

    def test_proxy_needs_trusted_entry(self):
        cfg = clean_area_cfg('bbs', {'behind_proxy': True})       # loopback, proxy on the same host
        self.assertIn('trusted_proxies', start_problem('bbs', cfg, proxy_support=True, proxy_ready=False))
        self.assertEqual(start_problem('bbs', cfg, proxy_support=True, proxy_ready=True), '')

    def test_loopback(self):
        for host in ('127.0.0.1', '::1', '[::1]', 'localhost', '127.0.0.5'):
            self.assertTrue(is_loopback(host), host)
        for host in ('0.0.0.0', '192.0.2.1', '', 'example.org'):
            self.assertFalse(is_loopback(host), host)

    def test_start_refused_outside_loopback(self):
        bbs = clean_area_cfg('bbs', {'host': '192.0.2.10'})
        self.assertTrue(start_problem('bbs', bbs))
        self.assertTrue(start_problem('bbs', dict(bbs, behind_proxy=True), proxy_support=False))
        self.assertEqual(start_problem('bbs', dict(bbs, behind_proxy=True), proxy_support=True), '')
        self.assertEqual(start_problem('bbs', dict(bbs, tls_cert='c.pem', tls_key='k.pem')), '')
        sys_ = clean_area_cfg('sys', {'host': '0.0.0.0', 'behind_proxy': True})
        self.assertTrue(start_problem('sys', sys_, proxy_support=True))
        self.assertTrue(start_problem('sys', dict(sys_, tls_cert='c.pem', tls_key='k.pem'), proxy_support=True))
        self.assertEqual(start_problem('sys', dict(sys_, tls_cert='c.pem', tls_key='k.pem', net='home'),
                                       proxy_support=True), '')   # W3-2: TLS alone does not open it
        self.assertEqual(start_problem('sys', clean_area_cfg('sys', {})), '')


class TestSessions(unittest.TestCase):
    def setUp(self):
        self.clock = Clock()
        self.store = SessionStore(idle_seconds=60, abs_seconds=600, max_sessions=3, clock=self.clock, max_anon=3)

    def test_token_not_stored(self):
        token, sess = self.store.create('MD1ABC', 'bbs_user')
        self.assertGreaterEqual(len(token), 40)
        self.assertNotIn(token, repr(self.store._sessions))
        self.assertIs(self.store.get(token), sess)
        self.assertIsNone(self.store.get(token + 'x'))
        self.assertIsNone(self.store.get(None))
        self.assertIsNone(self.store.get('a' * 500))

    def test_idle_and_absolute_timeout(self):
        token, _ = self.store.create()
        self.clock.now += 59
        self.assertIsNotNone(self.store.get(token))
        self.clock.now += 61
        self.assertIsNone(self.store.get(token))
        token, _ = self.store.create()
        for _ in range(12):
            self.clock.now += 50
            self.assertIsNotNone(self.store.get(token))
        self.clock.now += 50
        self.assertIsNone(self.store.get(token))

    def test_rotate_on_login(self):
        old, sess = self.store.create()
        new, sess2 = self.store.rotate(old, 'MD1ABC', 'bbs_user')
        self.assertIsNone(self.store.get(old))
        self.assertEqual(self.store.get(new).user, 'MD1ABC')
        self.assertNotEqual(sess.csrf, sess2.csrf)

    def test_bounded(self):
        tokens = [self.store.create()[0] for _ in range(5)]
        self.assertEqual(len(self.store), 3)
        self.assertIsNone(self.store.get(tokens[0]))
        self.assertIsNotNone(self.store.get(tokens[-1]))

    def test_anonymous_never_displace_logged_in(self):
        users = [self.store.create('MD%dABC' % n, 'bbs_user')[0] for n in range(3)]
        for _ in range(50):                             # flood of anonymous sessions
            self.clock.now += 0.1
            self.store.create()
        for token in users:
            self.assertIsNotNone(self.store.get(token))
        self.assertEqual(len(self.store), 6)            # 3 logged in + 3 anonymous
        self.store.create('MD9ABC', 'bbs_user')        # logged-in limit: oldest logged-in goes
        self.assertIsNone(self.store.get(users[0]))
        self.assertEqual(len(self.store), 6)

    def test_anonymous_per_ip(self):
        store = SessionStore(60, 600, clock=self.clock, max_anon=100, max_anon_ip=2)
        victim = store.create(ip='198.51.100.7')[0]
        for _ in range(20):                             # one IP floods
            self.clock.now += 0.1
            store.create(ip='203.0.113.9')
        self.assertIsNotNone(store.get(victim))
        self.assertEqual(len(store), 3)

    def test_drop_user_and_csrf(self):
        t1, s1 = self.store.create('MD1ABC', 'bbs_user')
        self.store.create('MD2XYZ', 'bbs_user')
        self.assertEqual(self.store.drop_user('MD1ABC'), 1)
        self.assertIsNone(self.store.get(t1))
        self.assertTrue(s1.check_csrf(s1.csrf))
        self.assertFalse(s1.check_csrf(''))
        self.assertFalse(s1.check_csrf(None))
        self.assertFalse(s1.check_csrf(s1.csrf[:-1] + 'x'))


class TestApp(unittest.TestCase):
    def test_state_changing_route_needs_csrf(self):
        app = App('bbs')
        with self.assertRaises(ValueError):
            app.route('POST', '/api/x', lambda r: None, csrf=False)
        app.route('POST', '/api/x', lambda r: None)
        self.assertTrue(app.find('POST', '/api/x')[0].csrf)
        app.route('GET', '/api/y', lambda r: None)
        self.assertFalse(app.find('GET', '/api/y')[0].csrf)
        self.assertIsNotNone(app.find('HEAD', '/api/y')[0])
        self.assertEqual(app.find('GET', '/api/x'), (None, ['POST']))


class TestStatic(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix='popt_web_static_')
        os.makedirs(os.path.join(self.root, 'bbs'))
        os.makedirs(os.path.join(self.root, 'common'))
        with open(os.path.join(self.root, 'bbs', 'index.html'), 'w') as f:
            f.write('<!DOCTYPE html>' + 'x' * 3000)
        with open(os.path.join(self.root, 'common', 'app.css'), 'w') as f:
            f.write('body{}')
        for bad in ('secret.py', '.hidden.js', 'Upper.JS'):
            with open(os.path.join(self.root, 'bbs', bad), 'w') as f:
                f.write('x')

    def tearDown(self):
        shutil.rmtree(self.root, ignore_errors=True)

    def test_only_known_plain_files(self):
        files = load_area('bbs', self.root)
        self.assertEqual(sorted(files), ['/', '/app.css', '/index.html'])
        self.assertIsNotNone(files['/'].gz)
        self.assertIsNone(files['/app.css'].gz)
        self.assertTrue(files['/'].etag.startswith('"'))

    def test_shipped_pages(self):
        for area in ('bbs', 'sys'):
            files = load_area(area)
            self.assertIn('/', files)
            self.assertIn('/app.css', files)
            for path, item in files.items():
                if path.endswith('.html') or path == '/':
                    # CSP: no inline script, no foreign sources
                    body = item.body.decode('utf-8')
                    self.assertNotIn('<script>', body)
                    self.assertNotIn('http://', body)
                    self.assertNotIn('https://', body)
                if path.endswith('.js'):
                    self.assertNotIn('innerHTML', item.body.decode('utf-8'))
            # tab icons (cleared: APRS symbol set, credit in the footer); small copies in common/
            for icon in ('/icon_in.png', '/icon_out.png'):
                self.assertEqual(files[icon].ctype, 'image/png')
                self.assertLess(len(files[icon].body), 16 * 1024)
            if area == 'bbs':
                js = files['/bbs.js'].body.decode('utf-8')
                self.assertIn("P: '/icon_in.png', O: '/icon_out.png'", js)
                self.assertIn('github.com/hessu/aprs-symbols (licenses per symbol)', js)
            for img in ('/popt_logo.png', '/favicon.png'):              # logo in both areas (common/)
                self.assertEqual(files[img].ctype, 'image/png')
                self.assertIsNone(files[img].gz)


class TestSecurityHookCapabilities(unittest.TestCase):
    def test_tls_hello(self):
        self.assertTrue(is_tls_hello(b'\x16\x03\x01\x02\x00'))
        self.assertFalse(is_tls_hello(b'GET / HTTP/1.1'))

    def test_no_security_system_is_closed(self):
        hook = WebSecurity('bbs', get_security=None, probe=lambda d, e: '', client_ip=None, fail_kinds=())
        hook._get_security = None
        self.assertFalse(hook.admit('192.0.2.1'))
        self.assertFalse(hook.allow('192.0.2.1'))
        self.assertFalse(hook.allow_tx('192.0.2.1'))

    def test_raising_security_is_closed(self):
        class Broken:
            def __getattr__(self, name):
                def fail(*a, **k):
                    raise RuntimeError('boom')
                return fail
        hook = WebSecurity('bbs', get_security=lambda: Broken(), probe=lambda d, e: '', client_ip=None,
                           fail_kinds=())
        self.assertFalse(hook.admit('192.0.2.1'))
        self.assertFalse(hook.allow('192.0.2.1'))
        self.assertEqual(hook.client_ip('192.0.2.1', '198.51.100.7'), '192.0.2.1')

    def test_http_expect_detection(self):
        old = WebSecurity('bbs', get_security=lambda: None, probe=lambda d, e: 'http', fail_kinds=())
        self.assertFalse(old.http_expect)
        new = WebSecurity('bbs', get_security=lambda: None, probe=lambda d, e: '', fail_kinds=())
        self.assertTrue(new.http_expect)

    def test_xff_only_through_security(self):
        hook = WebSecurity('bbs', get_security=lambda: None, probe=lambda d, e: '', client_ip=None, fail_kinds=())
        self.assertEqual(hook.client_ip('192.0.2.1', '198.51.100.7'), '192.0.2.1')
        hook = WebSecurity('bbs', get_security=lambda: None, probe=lambda d, e: '',
                           client_ip=lambda svc, peer, xff: '198.51.100.7', fail_kinds=())
        self.assertEqual(hook.client_ip('192.0.2.1', '198.51.100.7'), '198.51.100.7')
        self.assertTrue(hook.proxy_support)

    def test_audit_text_is_plain(self):
        seen = []

        class Sec:
            def audit(self, service, action, call='', ip='', **detail):
                seen.append((service, action, call, ip))
        hook = WebSecurity('bbs', get_security=lambda: Sec(), probe=lambda d, e: '', fail_kinds=())
        hook.audit('login\nFAKE line', 'MD1ABC\r\nX', '192.0.2.1')
        self.assertEqual(seen, [('web_bbs', 'loginFAKE line', 'MD1ABCX', '192.0.2.1')])

    def test_accepts_gzip(self):
        from web.server import _accepts_gzip
        for value, want in (('gzip', True), ('gzip, deflate', True), ('gzip;q=0', False), ('br', False),
                            ('*', True), ('*;q=0', False), ('', False), ('gzip;q=0.5', True), ('gzip;q=x', False)):
            self.assertEqual(_accepts_gzip(value), want, value)



class TestSilentLimit(unittest.TestCase):
    """ R21c NIT: behind a proxy all clients share the proxy IP - silent limit half of max_conn there. """

    def test_limits(self):
        from web.server import SILENT_PER_IP, _silent_limit
        self.assertEqual(_silent_limit({'behind_proxy': False, 'max_conn': 64}), SILENT_PER_IP)
        self.assertEqual(_silent_limit({'behind_proxy': True, 'max_conn': 64}), 32)
        self.assertEqual(_silent_limit({'behind_proxy': True, 'max_conn': 3}), SILENT_PER_IP)
        self.assertEqual(_silent_limit({'behind_proxy': True}), SILENT_PER_IP)



class TestSecurityHookLogs(unittest.TestCase):
    """ LOGS>WEB-1 W2/W3: a broken security call warns once a minute, without the exception text. """

    def test_warning_throttled_without_address(self):
        from cfg import log_helpers

        class Broken:
            active = True

            def allow(self, service, ip):
                raise RuntimeError('lookup failed for 192.0.2.7')

        log_helpers._THROTTLE.reset()
        hook = WebSecurity('bbs', get_security=lambda: Broken())
        with self.assertLogs('PoPT', level='WARNING') as logs:
            for _ in range(5):
                self.assertFalse(hook.allow('192.0.2.7'))           # fail closed
        lines = [x for x in logs.output if 'WARNING' in x]
        self.assertEqual(len(lines), 1)
        self.assertIn('allow: RuntimeError', lines[0])
        self.assertNotIn('192.0.2.7', lines[0])

    def test_client_ip_warning_without_xff(self):
        from cfg import log_helpers

        def bad_client_ip(service, peer, xff):
            raise ValueError('bad header ' + str(xff))

        log_helpers._THROTTLE.reset()
        hook = WebSecurity('bbs', get_security=lambda: None, client_ip=bad_client_ip)
        with self.assertLogs('PoPT', level='WARNING') as logs:
            self.assertEqual(hook.client_ip('198.51.100.1', ['203.0.113.9']), '198.51.100.1')
        self.assertNotIn('203.0.113.9', '\n'.join(logs.output))


if __name__ == '__main__':
    unittest.main()
