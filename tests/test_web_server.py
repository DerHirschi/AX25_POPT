""" DEV-Web W0: listener on loopback – limits, headers, CSRF, security system (fake and real engine).
Ports: always 0 (the OS picks a free one); example addresses RFC 5737. """
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)

import gzip
import http.client
import json
import os
import shutil
import socket
import ssl
import tempfile
import time
import unittest

from cfg import log_helpers
from types import SimpleNamespace
from unittest import mock

from core.security import install, uninstall
from core.security.admin import SecurityAdmin
from core.security.api import SecurityAPI
from core.security.config import getNew_security_cfg
from core.security.engine import SecurityEngine
from web.app import App, Response, json_response
from web.security_hook import WebSecurity
from web import server as web_server
from web.server import AreaHTTPServer, ConnState, WebListener

LOCAL = '127.0.0.1'


class FakeSec:
    """ Records every call of the web server; switches to refuse. """
    active = True

    def __init__(self):
        self.trusted_proxies = {}
        self.enabled = True
        self.admin = SimpleNamespace(get_cfg=lambda: {'enabled': self.enabled, 'trusted_proxies': self.trusted_proxies})
        self.calls = []
        self.deny_accept = set()
        self.deny_allow = set()
        self.deny_tx = set()

    def _rec(self, name, *args, **kwargs):
        self.calls.append((name, args, kwargs))

    def register_service(self, *a, **k):
        self._rec('register_service', *a, **k)

    def unregister_service(self, *a, **k):
        self._rec('unregister_service', *a, **k)

    def accept(self, service, ip, port_id=-1):
        self._rec('accept', service, ip)
        return ip not in self.deny_accept

    def allow(self, service, ip):
        self._rec('allow', service, ip)
        return ip not in self.deny_allow

    def allow_tx(self, service, ip):
        self._rec('allow_tx', service, ip)
        return ip not in self.deny_tx

    def check_data(self, service, ip, data, expect='any', port_id=-1):
        self._rec('check_data', service, ip, data, expect=expect)
        return not data.startswith(b'SSH-')

    def count(self, service, ip, rx=0, tx=0, port_id=-1, packets=1):
        self._rec('count', service, ip, rx=rx, tx=tx, packets=packets)

    def report(self, service, ip, kind, port_id=-1, **detail):
        self._rec('report', service, ip, kind, **detail)

    def is_trusted_proxy(self, service, ip):
        return any(n['net'] == ip for n in self.trusted_proxies.get(service, []))

    def audit(self, service, action, call='', ip='', **detail):
        self._rec('audit', service, action, call=call, ip=ip, **detail)

    def names(self, name):
        return [c for c in self.calls if c[0] == name]

    def reports(self, kind):
        return [c for c in self.calls if c[0] == 'report' and c[1][2] == kind]


def make_hook(area, sec, http_expect=True, client_ip=None):
    return WebSecurity(area, get_security=lambda: sec,
                       probe=(lambda d, e: '') if http_expect else (lambda d, e: 'http'),
                       client_ip=client_ip, fail_kinds=('http_bad', 'slow_client'))


class WebEnv(unittest.TestCase):
    area = 'bbs'
    extra_cfg = {}

    def setUp(self):
        self.sec = FakeSec()
        self.listener = self.make_listener(self.extra_cfg)
        self.socks = []

    def make_listener(self, extra, hook=None):
        cfg = dict(enabled=True, host=LOCAL, head_timeout=1.0, body_timeout=1.0, keepalive=2.0)
        cfg.update(extra)
        app = App(self.area)
        app.route('POST', '/api/echo', lambda req: json_response({'got': req.json()}))
        app.route('GET', '/api/me', lambda req: json_response({'user': req.session.user}), auth=True)
        listener = WebListener(self.area, cfg, app=app, security=hook or make_hook(self.area, self.sec))
        listener.cfg['port'] = 0
        self.assertEqual(listener.start(), '')
        self.addCleanup(listener.stop)
        return listener

    def tearDown(self):
        for s in self.socks:
            s.close()

    @property
    def port(self):
        return self.listener.address[1]

    def host(self, listener=None):
        return f'127.0.0.1:{(listener or self.listener).address[1]}'

    def conn(self, listener=None):
        c = http.client.HTTPConnection(LOCAL, (listener or self.listener).address[1], timeout=3)
        self.addCleanup(c.close)
        return c

    def raw(self, data=b'', listener=None):
        s = socket.create_connection((LOCAL, (listener or self.listener).address[1]), timeout=3)
        self.socks.append(s)
        if data:
            s.sendall(data)
        return s

    @staticmethod
    def read_all(s, timeout=3.0) -> bytes:
        s.settimeout(timeout)
        out = b''
        try:
            while True:
                chunk = s.recv(4096)
                if not chunk:
                    break
                out += chunk
        except (socket.timeout, ConnectionResetError):
            pass
        return out

    def session(self, c=None, listener=None):
        """ A live session (as after a login) with its CSRF token. GET /api/session no longer makes anonymous
        sessions (O-9: login token); the store makes one, as a login does. """
        listener = listener or self.listener
        token, sess = listener.sessions.create(ip=LOCAL)
        return f'{listener.cookie_name}={token}', sess.csrf


class TestBasics(WebEnv):
    def test_index_headers_etag_gzip(self):
        c = self.conn()
        c.request('GET', '/', headers={'Host': self.host()})
        r = c.getresponse()
        body = r.read()
        self.assertEqual(r.status, 200)
        self.assertTrue(body.startswith(b'<!DOCTYPE html>'))
        csp = r.getheader('Content-Security-Policy')
        self.assertIn("script-src 'self'", csp)
        self.assertIn("frame-ancestors 'none'", csp)
        self.assertEqual(r.getheader('X-Content-Type-Options'), 'nosniff')
        self.assertEqual(r.getheader('Referrer-Policy'), 'no-referrer')
        self.assertIsNone(r.getheader('Strict-Transport-Security'))
        self.assertEqual(r.getheader('Server'), 'PoPT')
        etag = r.getheader('ETag')
        c.request('GET', '/', headers={'Host': self.host(), 'If-None-Match': etag})
        r = c.getresponse()
        self.assertEqual((r.status, r.read()), (304, b''))
        c.request('GET', '/app.css', headers={'Host': self.host(), 'Accept-Encoding': 'gzip'})
        r = c.getresponse()
        data = r.read()
        if r.getheader('Content-Encoding') == 'gzip':
            data = gzip.decompress(data)
        self.assertIn(b'color-scheme', data)
        self.assertIn('camera=()', r.getheader('Permissions-Policy'))

    def test_etag_per_encoding(self):
        c = self.conn()
        c.request('GET', '/app.css', headers={'Host': self.host(), 'Accept-Encoding': 'gzip'})
        r = c.getresponse()
        r.read()
        self.assertEqual(r.getheader('Content-Encoding'), 'gzip')
        gz_tag = r.getheader('ETag')
        c.request('GET', '/app.css', headers={'Host': self.host(), 'Accept-Encoding': 'gzip;q=0'})
        r = c.getresponse()
        r.read()
        self.assertIsNone(r.getheader('Content-Encoding'))
        self.assertNotEqual(r.getheader('ETag'), gz_tag)
        # the gzip ETag does not validate the plain representation
        c.request('GET', '/app.css', headers={'Host': self.host(), 'If-None-Match': gz_tag})
        self.assertEqual(c.getresponse().status, 200)

    def test_security_switched_off_at_run_time(self):
        self.sec.enabled = False
        self.listener.check_security()
        self.assertFalse(self.listener.security_on)
        s = self.raw(b'GET /api/health HTTP/1.1\r\nHost: ' + self.host().encode() + b'\r\n\r\n')
        self.assertEqual(self.read_all(s), b'')
        self.sec.enabled = True
        self.listener.check_security()
        c = self.conn()
        c.request('GET', '/api/health', headers={'Host': self.host()})
        self.assertEqual(c.getresponse().status, 200)

    def test_keep_alive_and_api_no_store(self):
        c = self.conn()
        for _ in range(3):
            c.request('GET', '/api/health', headers={'Host': self.host()})
            r = c.getresponse()
            self.assertEqual(json.loads(r.read()), {'ok': True, 'area': 'bbs'})
            self.assertEqual(r.getheader('Cache-Control'), 'no-store')
        self.assertEqual(len(self.sec.names('accept')), 1)
        self.assertEqual(len(self.sec.names('allow')), 3)       # every request on keep-alive

    def test_unknown_paths_and_methods(self):
        c = self.conn()
        for path in ('/../web/web_cfg.py', '/%2e%2e/server.py', '/sys', '/api/sys/ports', '/index.html/'):
            c.request('GET', path, headers={'Host': self.host()})
            r = c.getresponse()
            r.read()
            self.assertEqual(r.status, 404, path)
        c.request('GET', '/api/echo', headers={'Host': self.host()})
        r = c.getresponse()
        r.read()
        self.assertEqual(r.status, 405)
        self.assertEqual(r.getheader('Allow'), 'POST')                  # SECURITY>WEB-23 N3
        s = self.raw(b'PUT / HTTP/1.1\r\nHost: ' + self.host().encode() + b'\r\nContent-Length: 0\r\n\r\n')
        self.assertIn(b' 405 ', self.read_all(s).split(b'\r\n')[0])

    def test_header_line_with_space_before_colon_refused(self):
        """ SECURITY>WEB-23 N6: 'Forwarded : x' is no header for the parser, it and every line after it would
        vanish unseen (also from the proxy header check) - 400 and a bad request report """
        for line in (b'Forwarded : for=192.0.2.1', b'X-Real-IP\t: 192.0.2.1'):
            s = self.raw(b'GET /api/health HTTP/1.1\r\nHost: ' + self.host().encode() + b'\r\n' + line +
                         b'\r\nCookie: x=y\r\n\r\n')
            self.assertIn(b' 400 ', self.read_all(s).split(b'\r\n')[0], line)
        self.assertEqual([c[2]['reason'] for c in self.sec.reports('http_bad')], ['header', 'header'])

    def test_absolute_url_refused(self):
        s = self.raw(f'GET http://192.0.2.1/ HTTP/1.1\r\nHost: {self.host()}\r\n\r\n'.encode())
        self.assertTrue(self.read_all(s).startswith(b'HTTP/1.1 400'))

    def test_wrong_host_dns_rebinding(self):
        for host in ('attacker.example', '127.0.0.1', f'127.0.0.1:{self.port + 1}'):
            c = self.conn()
            c.request('GET', '/', headers={'Host': host})
            r = c.getresponse()
            r.read()
            self.assertEqual(r.status, 400, host)
        self.assertEqual(len(self.sec.reports('http_bad')), 3)
        self.assertEqual(self.sec.reports('http_bad')[0][2]['reason'], 'host')
        s = self.raw(b'GET / HTTP/1.1\r\n\r\n')
        self.assertTrue(self.read_all(s).startswith(b'HTTP/1.1 400'))
        for host in (f'localhost:{self.port}', f'[::1]:{self.port}', f'LOCALHOST:{self.port}'):
            c = self.conn()
            c.request('GET', '/api/health', headers={'Host': host})
            r = c.getresponse()
            r.read()
            self.assertEqual(r.status, 200, host)

    def test_count_rx_tx(self):
        c = self.conn()
        c.request('GET', '/api/health', headers={'Host': self.host()})
        c.getresponse().read()
        end = time.monotonic() + 2         # the server counts tx right after its write
        while time.monotonic() < end and not any(k['tx'] for (_, _, k) in self.sec.names('count')):
            time.sleep(0.01)
        counts = self.sec.names('count')
        rx = [k for (_, _, k) in counts if k['rx']]
        tx = [k for (_, _, k) in counts if k['tx']]
        self.assertEqual(len(rx), 1)
        self.assertEqual(rx[0]['packets'], 1)
        self.assertEqual(len(tx), 1)
        self.assertEqual(tx[0]['packets'], 0)
        self.assertTrue(self.sec.names('allow_tx'))
        self.assertTrue(self.sec.names('check_data'))
        self.assertEqual(self.sec.names('check_data')[0][2]['expect'], 'http')

    def test_registered_service(self):
        reg = self.sec.names('register_service')
        self.assertEqual(reg[0][1][0], 'web_bbs')
        self.assertEqual(reg[0][2]['local'][1], self.port)
        self.listener.stop()
        self.assertEqual(self.sec.names('unregister_service')[0][1][0], 'web_bbs')


class TestCsrfAndSession(WebEnv):
    def test_post_needs_csrf(self):
        c = self.conn()
        hdr = {'Host': self.host(), 'Content-Type': 'application/json'}
        c.request('POST', '/api/echo', body=b'{"a": 1}', headers=hdr)
        r = c.getresponse()
        r.read()
        self.assertEqual(r.status, 403)
        cookie, csrf = self.session(c)
        self.assertIn('HttpOnly', self.listener.cookie_header('x')[1])
        self.assertIn('SameSite=Strict', self.listener.cookie_header('x')[1])
        c.request('POST', '/api/echo', body=b'{"a": 1}', headers=dict(hdr, Cookie=cookie))
        r = c.getresponse()
        r.read()
        self.assertEqual(r.status, 403)
        c.request('POST', '/api/echo', body=b'{"a": 1}', headers=dict(hdr, Cookie=cookie, **{'X-CSRF': 'nope'}))
        r = c.getresponse()
        r.read()
        self.assertEqual(r.status, 403)
        c.request('POST', '/api/echo', body=b'{"a": 1}', headers=dict(hdr, Cookie=cookie, **{'X-CSRF': csrf}))
        r = c.getresponse()
        self.assertEqual((r.status, json.loads(r.read())), (200, {'got': {'a': 1}}))
        self.assertEqual([c[2]['reason'] for c in self.sec.reports('http_bad')], ['csrf', 'csrf', 'csrf'])

    def post(self, c, path, headers):
        c.request('POST', path, body=b'{}', headers=dict({'Host': self.host(), 'Content-Type': 'application/json'},
                                                         **headers))
        r = c.getresponse()
        return r.status, json.loads(r.read() or b'{}')

    def get_pre(self, c, cookie=''):
        headers = {'Host': self.host()}
        if cookie:
            headers['Cookie'] = cookie
        c.request('GET', '/api/session', headers=headers)
        r = c.getresponse()
        data = json.loads(r.read())
        return data['csrf'], r.getheader('Set-Cookie') or ''

    def test_login_token_without_session(self):
        """ O-9 (1) / hunt O-1 (Sec-24: yes): GET /api/session without a session stores nothing - it hands out a
        signed token (cookie HttpOnly SameSite=Strict and answer). A flood of them pushes out nobody. A POST
        without login is good with header == cookie, signed here, at most PRE_TOKEN_TTL old. """
        from web import server as srv
        c = self.conn()
        before = len(self.listener.sessions._sessions)
        for _ in range(300):
            token, set_cookie = self.get_pre(c)
        self.assertEqual(len(self.listener.sessions._sessions), before)            # nothing stored
        self.assertTrue(set_cookie.startswith('popt_bbs_pre=' + token + ';'))
        for attr in ('HttpOnly', 'SameSite=Strict', 'Path=/'):
            self.assertIn(attr, set_cookie)
        pre = 'popt_bbs_pre=' + token
        self.assertEqual(self.get_pre(c, pre), (token, ''))                       # the same again (other tabs)
        self.assertEqual(self.post(c, '/api/echo', {'Cookie': pre, 'X-CSRF': token}), (200, {'got': {}}))
        # an auth route: a login token is no login
        self.listener.app.route('POST', '/api/secret', lambda req: json_response({'ran': True}), auth=True)
        self.assertEqual(self.post(c, '/api/secret', {'Cookie': pre, 'X-CSRF': token})[0], 401)
        self.assertEqual(self.sec.reports('http_bad'), [])
        # a second tab won the cookie: both signed here -> 'session' (the page fetches anew), no attack
        other = self.listener.new_pre_token()
        self.assertEqual(self.post(c, '/api/echo', {'Cookie': 'popt_bbs_pre=' + other, 'X-CSRF': token}),
                         (403, {'error': 403, 'key': 'session'}))
        # too old -> 'session'; the page gets a new one
        old = self.listener.new_pre_token(now=time.monotonic() - srv.PRE_TOKEN_TTL - 10)
        self.assertEqual(self.post(c, '/api/echo', {'Cookie': 'popt_bbs_pre=' + old, 'X-CSRF': old})[1]['key'],
                         'session')
        self.assertNotEqual(self.get_pre(c, 'popt_bbs_pre=' + old)[0], old)
        self.assertEqual(self.sec.reports('http_bad'), [])
        # made up, of another listener, header missing, header made up: 403 csrf, reported
        stamp, nonce, _mac = token.split('.')
        alien = WebListener('bbs', {'enabled': True, 'host': LOCAL}, security=make_hook('bbs', FakeSec()))
        for cookie_val, header in ((f'{stamp}.{nonce}.' + '0' * 32,) * 2, (alien.new_pre_token(),) * 2,
                                   (token, ''), (token, f'{stamp}.{nonce}.' + '1' * 32), ('x', 'x')):
            self.assertEqual(self.post(c, '/api/echo', {'Cookie': 'popt_bbs_pre=' + cookie_val, 'X-CSRF': header}),
                             (403, {'error': 403, 'key': 'csrf'}), (cookie_val, header))
        self.assertEqual(len(self.sec.reports('http_bad')), 5)

    def test_made_up_cookies_reported_in_batches(self):
        """ Hunt O-8 (Sec-24 NIT): the server cannot tell an ended cookie from a made-up one. One or a few stay
        unreported (normal use, W-H1); the STALE_COOKIE_MAX-th from one IP group in the window is http_bad
        'session_unknown', then once per batch. Other groups, a new window: from zero. Bounded. """
        from web import server as srv
        c = self.conn()
        for n in range(1, srv.STALE_COOKIE_MAX):
            self.assertEqual(self.post(c, '/api/echo', {'Cookie': 'popt_bbs=made-up-%d' % n, 'X-CSRF': 'x'})[0], 403)
        self.assertEqual(self.sec.reports('http_bad'), [])                    # nine: still normal use
        self.assertEqual(self.post(c, '/api/echo', {'Cookie': 'popt_bbs=made-up-x', 'X-CSRF': 'x'}),
                         (403, {'error': 403, 'key': 'session'}))            # the page sees the same answer
        bad = self.sec.reports('http_bad')
        self.assertEqual([b[2]['reason'] for b in bad], ['session_unknown'])
        for n in range(srv.STALE_COOKIE_MAX - 1):
            self.post(c, '/api/echo', {'Cookie': 'popt_bbs=more-%d' % n, 'X-CSRF': 'x'})
        self.assertEqual(len(self.sec.reports('http_bad')), 1)                 # one report per batch
        self.post(c, '/api/echo', {'Cookie': 'popt_bbs=more-x', 'X-CSRF': 'x'})
        self.assertEqual(len(self.sec.reports('http_bad')), 2)
        lst = self.listener
        t = 1000.0
        for n in range(srv.STALE_COOKIE_MAX - 1):                               # another group: its own count
            self.assertFalse(lst._stale_cookie('2001:db8:1:2::%d' % (n + 1), now=t))
        self.assertFalse(lst._stale_cookie('2001:db8:9::1', now=t))
        self.assertTrue(lst._stale_cookie('2001:db8:1:2::99', now=t))            # same /64
        self.assertFalse(lst._stale_cookie('2001:db8:1:2::1', now=t + srv.STALE_COOKIE_WINDOW + 1))   # new window
        with mock.patch.object(srv, 'STALE_GROUPS_MAX', 50):
            for n in range(500):
                lst._stale_cookie('198.51.%d.%d' % (n // 200, n % 200), now=t + n)
            self.assertLessEqual(len(lst._stale), 50)

    def test_ended_session_401_or_session_not_reported(self):
        """ Hunt R42 W-H1: a POST with the cookie of a session that ended is no attack: an auth route says 401
        (the page shows the login), any other 403 'session' (the page fetches a new token) - no http_bad. """
        self.listener.app.route('POST', '/api/secret', lambda req: json_response({'ran': True}), auth=True)
        c = self.conn()
        cookie, csrf = self.session(c)
        self.listener.sessions.drop(cookie.split('=', 1)[1])                  # idle, logout in another tab
        self.assertEqual(self.post(c, '/api/secret', {'Cookie': cookie, 'X-CSRF': csrf}), (401, {'error': 401}))
        self.assertEqual(self.post(c, '/api/secret', {}), (401, {'error': 401}))
        self.assertEqual(self.post(c, '/api/echo', {'Cookie': cookie, 'X-CSRF': csrf}),
                         (403, {'error': 403, 'key': 'session'}))
        self.assertEqual(self.sec.reports('http_bad'), [])
        # a live anonymous session on an auth route: 401 as well, the route never runs
        cookie2, csrf2 = self.session(c)
        self.assertEqual(self.post(c, '/api/secret', {'Cookie': cookie2, 'X-CSRF': csrf2})[0], 401)
        # a wrong token on a live session or no cookie at all: still 403 'csrf', reported
        self.assertEqual(self.post(c, '/api/echo', {'Cookie': cookie2, 'X-CSRF': 'nope'}),
                         (403, {'error': 403, 'key': 'csrf'}))
        self.assertEqual(self.post(c, '/api/echo', {})[0], 403)
        self.assertEqual([r[2]['reason'] for r in self.sec.reports('http_bad')], ['csrf', 'csrf'])

    def test_logged_in_auth_route_still_needs_csrf(self):
        self.listener.app.route('POST', '/api/secret', lambda req: json_response({'ran': True}), auth=True)
        c = self.conn()
        cookie, csrf = self.session(c)
        sess = self.listener.sessions.get(cookie.split('=', 1)[1])
        sess.user = 'MD1ABC'
        self.assertEqual(self.post(c, '/api/secret', {'Cookie': cookie, 'X-CSRF': 'nope'}),
                         (403, {'error': 403, 'key': 'csrf'}))
        self.assertEqual(self.post(c, '/api/secret', {'Cookie': cookie}), (403, {'error': 403, 'key': 'csrf'}))
        self.assertEqual(self.post(c, '/api/secret', {'Cookie': cookie, 'X-CSRF': csrf}), (200, {'ran': True}))
        self.assertEqual(self.post(c, '/api/secret', {'Cookie': cookie, 'X-CSRF': csrf,
                                                      'Origin': 'http://attacker.example'})[0], 403)

    def test_background_poll_is_no_activity(self):
        """ Hunt R42 W-H4: GET with X-Poll: 1 (count, converse, map, sys timer) does not move the idle timeout -
        an open tab nobody uses ends after idle_minutes, not after abs_hours. Other requests do. """
        now = [1000.0]
        store = self.listener.sessions
        store._clock = lambda: now[0]
        c = self.conn()
        cookie, _ = self.session(c)
        store.get(cookie.split('=', 1)[1]).user = 'MD1ABC'
        idle = store.idle_seconds

        def me(poll):
            hdr = {'Host': self.host(), 'Cookie': cookie}
            if poll:
                hdr['X-Poll'] = '1'
            c.request('GET', '/api/me', headers=hdr)
            r = c.getresponse()
            r.read()
            return r.status
        for _ in range(3):                      # real requests keep it alive far past the idle time
            now[0] += idle * 0.6
            self.assertEqual(me(False), 200)
        now[0] += idle * 0.6
        self.assertEqual(me(True), 200)         # a poll inside the idle time still works ...
        now[0] += idle * 0.6
        self.assertEqual(me(True), 401)         # ... but never extends it
        self.assertEqual(me(False), 401)

    def test_x_poll_only_on_get(self):
        now = [1000.0]
        store = self.listener.sessions
        store._clock = lambda: now[0]
        c = self.conn()
        cookie, csrf = self.session(c)
        now[0] += store.idle_seconds * 0.6
        self.assertEqual(self.post(c, '/api/echo', {'Cookie': cookie, 'X-CSRF': csrf, 'X-Poll': '1'})[0], 200)
        now[0] += store.idle_seconds * 0.6
        self.assertEqual(self.post(c, '/api/echo', {'Cookie': cookie, 'X-CSRF': csrf})[0], 200)   # POST touched

    def test_origin_and_fetch_site(self):
        c = self.conn()
        cookie, csrf = self.session(c)
        base = {'Host': self.host(), 'Cookie': cookie, 'X-CSRF': csrf}
        for extra, status in (({'Origin': 'http://attacker.example'}, 403),
                              ({'Origin': f'https://{self.host()}'}, 403),
                              ({'Sec-Fetch-Site': 'cross-site'}, 403),
                              ({'Origin': f'http://{self.host()}', 'Sec-Fetch-Site': 'same-origin'}, 200)):
            c.request('POST', '/api/echo', body=b'{}', headers=dict(base, **extra))
            r = c.getresponse()
            r.read()
            self.assertEqual(r.status, status, extra)

    def test_auth_route_and_cookie_of_other_area(self):
        c = self.conn()
        cookie, _ = self.session(c)
        c.request('GET', '/api/me', headers={'Host': self.host(), 'Cookie': cookie})
        r = c.getresponse()
        r.read()
        self.assertEqual(r.status, 401)
        token = cookie.split('=', 1)[1]
        self.listener.sessions.get(token).user = 'MD1ABC'
        c.request('GET', '/api/me', headers={'Host': self.host(), 'Cookie': cookie})
        r = c.getresponse()
        self.assertEqual(json.loads(r.read()), {'user': 'MD1ABC'})
        # the same token under the name of the other area's cookie is unknown here
        c.request('GET', '/api/me', headers={'Host': self.host(), 'Cookie': f'popt_sys={token}'})
        r = c.getresponse()
        r.read()
        self.assertEqual(r.status, 401)


class TestLimits(WebEnv):
    extra_cfg = {'max_conn': 3, 'max_conn_ip': 2, 'max_head': 1024, 'max_body': 2048}

    def test_connections_per_ip(self):
        a, b = self.raw(), self.raw()
        time.sleep(0.2)
        third = self.raw()
        self.assertEqual(self.read_all(third, 2), b'')          # closed at once
        a.close()
        b.close()
        time.sleep(0.3)
        c = self.conn()
        c.request('GET', '/api/health', headers={'Host': self.host()})
        self.assertEqual(c.getresponse().status, 200)

    def test_head_too_large(self):
        s = self.raw(b'GET / HTTP/1.1\r\nHost: ' + self.host().encode() + b'\r\nX-Pad: ' + b'a' * 2000 + b'\r\n\r\n')
        self.assertTrue(self.read_all(s).startswith(b'HTTP/1.1 431'))
        self.assertEqual(self.sec.reports('http_bad')[-1][2]['reason'], 'head_size')

    def test_body_limits(self):
        h = self.host().encode()
        s = self.raw(b'POST /api/echo HTTP/1.1\r\nHost: ' + h + b'\r\nContent-Length: 5000\r\n\r\n')
        self.assertTrue(self.read_all(s).startswith(b'HTTP/1.1 413'))
        s = self.raw(b'POST /api/echo HTTP/1.1\r\nHost: ' + h + b'\r\n\r\n')
        self.assertTrue(self.read_all(s).startswith(b'HTTP/1.1 411'))
        s = self.raw(b'POST /api/echo HTTP/1.1\r\nHost: ' + h + b'\r\nTransfer-Encoding: chunked\r\n\r\n0\r\n\r\n')
        self.assertTrue(self.read_all(s).startswith(b'HTTP/1.1 501'))
        s = self.raw(b'POST /api/echo HTTP/1.1\r\nHost: ' + h + b'\r\nContent-Length: -1\r\n\r\n')
        self.assertTrue(self.read_all(s).startswith(b'HTTP/1.1 400'))

    def test_ambiguous_headers(self):
        h = self.host().encode()
        for extra in (b'Host: ' + h + b'\r\n', b'Content-Length: 2\r\nContent-Length: 3\r\n',
                      b'Content-Length: \xb2\r\n', b'Content-Length: 1e3\r\n'):
            s = self.raw(b'POST /api/echo HTTP/1.1\r\nHost: ' + h + b'\r\n' + extra + b'\r\nab')
            self.assertTrue(self.read_all(s).startswith(b'HTTP/1.1 400'), extra)

    def test_bad_request_line(self):
        for line in (b'GET\r\n\r\n', b'GET / HTTP/2.0\r\n\r\n', b'GET / FOO/1.1\r\n\r\n'):
            s = self.raw(line)
            self.assertTrue(self.read_all(s).startswith(b'HTTP/1.1 '), line)
        self.assertTrue(self.sec.reports('http_bad'))

    def test_slowloris_head_deadline(self):
        s = self.raw(b'GET / HTTP/1.1\r\n')
        start = time.monotonic()
        # one byte every 0.3 s never ends the head: the deadline counts from the first byte
        try:
            for _ in range(10):
                time.sleep(0.3)
                s.sendall(b'X')
        except OSError:
            pass
        self.assertEqual(self.read_all(s, 2), b'')
        self.assertLess(time.monotonic() - start, 3.5)
        time.sleep(0.3)
        self.assertEqual(len(self.sec.reports('slow_client')), 1)

    def test_slow_body(self):
        s = self.raw(b'POST /api/echo HTTP/1.1\r\nHost: ' + self.host().encode() + b'\r\nContent-Length: 100\r\n\r\nab')
        start = time.monotonic()
        self.assertEqual(self.read_all(s, 3), b'')
        self.assertLess(time.monotonic() - start, 2.5)

    def test_idle_keepalive_closed(self):
        c = self.conn()
        c.request('GET', '/api/health', headers={'Host': self.host()})
        c.getresponse().read()
        time.sleep(2.6)
        self.assertEqual(self.listener.open_connections(), 0)


class TestSecurityDecisions(WebEnv):
    def test_refused_at_accept_gets_nothing(self):
        self.sec.deny_accept.add(LOCAL)
        s = self.raw(b'GET / HTTP/1.1\r\nHost: ' + self.host().encode() + b'\r\n\r\n')
        self.assertEqual(self.read_all(s), b'')

    def test_ban_during_keep_alive(self):
        c = self.conn()
        c.request('GET', '/api/health', headers={'Host': self.host()})
        r = c.getresponse()
        r.read()
        self.assertEqual(r.status, 200)
        self.sec.deny_allow.add(LOCAL)
        c.request('GET', '/api/health', headers={'Host': self.host()})
        with self.assertRaises((http.client.RemoteDisconnected, ConnectionError)):
            c.getresponse()

    def test_no_tx_to_banned(self):
        self.sec.deny_tx.add(LOCAL)
        s = self.raw(b'GET / HTTP/1.1\r\nHost: ' + self.host().encode() + b'\r\n\r\n')
        self.assertEqual(self.read_all(s), b'')

    def test_foreign_protocol_closed(self):
        s = self.raw(b'SSH-2.0-OpenSSH_9.0\r\n')
        self.assertEqual(self.read_all(s), b'')

    def test_tls_hello_on_plain(self):
        s = self.raw(b'\x16\x03\x01\x00\xa5\x01\x00\x00\xa1\x03\x03' + b'\x00' * 32)
        self.assertEqual(self.read_all(s), b'')
        self.assertEqual(self.sec.reports('http_bad')[0][2]['reason'], 'tls_on_plain')
        self.assertEqual(self.sec.names('check_data'), [])

    def test_check_data_not_called_before_a2(self):
        listener = self.make_listener({}, hook=make_hook('bbs', self.sec, http_expect=False))
        c = self.conn(listener)
        c.request('GET', '/api/health', headers={'Host': self.host(listener)})
        self.assertEqual(c.getresponse().status, 200)
        self.assertEqual(self.sec.names('check_data'), [])

    def test_xff_ignored_without_proxy(self):
        c = self.conn()
        c.request('GET', '/api/health', headers={'Host': self.host(), 'X-Forwarded-For': '198.51.100.7'})
        c.getresponse().read()
        self.assertEqual({a[1] for (_, a, _) in self.sec.names('allow')}, {LOCAL})

    def test_xff_through_security_behind_proxy(self):
        seen = []

        def client_ip(svc, peer, xff):
            seen.append((svc, peer, xff))
            return ','.join(xff).split(',')[-1].strip()
        self.sec.trusted_proxies = {'web_bbs': [{'net': LOCAL, 'note': ''}]}
        listener = self.make_listener({'behind_proxy': True},
                                      hook=make_hook('bbs', self.sec, client_ip=client_ip))
        self.assertTrue(listener.cookie_name.startswith('__Host-'))
        c = self.conn(listener)
        c.request('GET', '/api/health', headers={'Host': self.host(listener),
                                                 'X-Forwarded-For': '203.0.113.9, 198.51.100.7'})
        c.getresponse().read()
        self.assertEqual(seen, [('web_bbs', LOCAL, ['203.0.113.9, 198.51.100.7'])])
        self.assertIn(('allow', ('web_bbs', '198.51.100.7'), {}), self.sec.calls)

    def test_direct_connection_past_proxy_refused(self):
        self.sec.trusted_proxies = {'web_bbs': [{'net': '192.0.2.1', 'note': ''}]}
        listener = self.make_listener({'behind_proxy': True}, hook=make_hook('bbs', self.sec, client_ip=lambda s, p, x: p))
        s = self.raw(b'GET /api/health HTTP/1.1\r\nHost: ' + self.host(listener).encode() + b'\r\n\r\n',
                     listener=listener)
        self.assertEqual(self.read_all(s), b'')
        self.assertEqual(self.sec.reports('http_bad')[-1][2]['reason'], 'not_proxy')

    def test_requests_per_client_behind_proxy(self):
        self.sec.trusted_proxies = {'web_bbs': [{'net': LOCAL, 'note': ''}]}
        listener = self.make_listener({'behind_proxy': True, 'max_conn_ip': 1},
                                      hook=make_hook('bbs', self.sec,
                                                     client_ip=lambda s, p, x: ','.join(x).split(',')[-1].strip()))
        # client 198.51.100.7 has one request in work (slow body); a second one of it gets 503,
        # another client behind the same proxy is served
        head = ('POST /api/echo HTTP/1.1\r\nHost: %s\r\nX-Forwarded-For: %%s\r\n'
                'Content-Length: 10\r\n\r\n' % self.host(listener))
        slow = self.raw((head % '198.51.100.7').encode(), listener=listener)
        end = time.monotonic() + 2
        while time.monotonic() < end and not listener.server._per_client:
            time.sleep(0.01)
        c = self.conn(listener)
        c.request('GET', '/api/health', headers={'Host': self.host(listener), 'X-Forwarded-For': '198.51.100.7'})
        self.assertEqual(c.getresponse().status, 503)
        self.assertTrue(self.sec.reports('http_bad'))
        c2 = self.conn(listener)
        c2.request('GET', '/api/health', headers={'Host': self.host(listener), 'X-Forwarded-For': '203.0.113.9'})
        self.assertEqual(c2.getresponse().status, 200)
        slow.close()


class TestTlsFirstBytes(unittest.TestCase):
    """ TLS listener: bytes before the handshake (SECURITY>WEB-2 KANN 2), without a certificate. """
    def setUp(self):
        self.sec = FakeSec()
        self.listener = WebListener('bbs', {'enabled': True, 'host': LOCAL}, security=make_hook('bbs', self.sec))
        self.listener.cfg['port'] = 0
        self.listener.server = server = AreaHTTPServer(self.listener)
        self.addCleanup(server.server_close)

    def first(self, data):
        a, b = socket.socketpair()
        self.addCleanup(a.close)
        self.addCleanup(b.close)
        b.sendall(data)
        state = ConnState(LOCAL, a)
        return self.listener.server._tls_first_bytes(a, state)

    def test_tls_record_goes_on(self):
        self.assertTrue(self.first(b'\x16\x03\x01\x00\x05hello'))
        self.assertEqual(self.sec.calls, [])

    def test_plain_http_on_tls(self):
        self.assertFalse(self.first(b'GET / HTTP/1.1\r\nHost: x\r\n\r\n'))
        self.assertEqual(self.sec.reports('http_bad')[0][2]['reason'], 'plain_on_tls')

    def test_scanner_is_probe(self):
        self.assertFalse(self.first(b'SSH-2.0-scanner\r\n'))
        self.assertTrue(self.sec.names('check_data'))
        self.assertEqual(self.sec.reports('http_bad'), [])


class TestStartRefused(unittest.TestCase):
    def test_null_security_refused(self):
        from core.security.api import NullSecurity
        listener = WebListener('bbs', {'enabled': True, 'host': LOCAL},
                               security=WebSecurity('bbs', get_security=lambda: NullSecurity(),
                                                    probe=lambda d, e: '', fail_kinds=()))
        self.assertEqual(listener.start(), 'security system not running')
        self.assertIsNone(listener.server)

    def test_security_disabled_refused(self):
        sec = FakeSec()
        sec.enabled = False
        listener = WebListener('bbs', {'enabled': True, 'host': LOCAL}, security=make_hook('bbs', sec))
        self.assertEqual(listener.start(), 'security system not running')

    def test_proxy_without_trusted_entry_refused(self):
        listener = WebListener('bbs', {'enabled': True, 'host': LOCAL, 'behind_proxy': True},
                               security=make_hook('bbs', FakeSec(), client_ip=lambda s, p, x: p))
        self.assertIn('trusted_proxies', listener.start())
        self.assertIsNone(listener.server)

    def test_not_loopback_without_tls(self):
        listener = WebListener('bbs', {'enabled': True, 'host': '192.0.2.10'},
                               security=make_hook('bbs', FakeSec()))
        self.assertIn('TLS', listener.start())
        self.assertIsNone(listener.server)

    def test_bad_tls_files(self):
        listener = WebListener('bbs', {'enabled': True, 'host': LOCAL, 'tls_cert': '/nonexistent/c.pem',
                                       'tls_key': '/nonexistent/k.pem'}, security=make_hook('bbs', FakeSec()))
        self.assertTrue(listener.start().startswith('TLS'))


    @unittest.skipUnless(os.name == 'posix', 'mode bits are POSIX only')
    def test_sys_refuses_a_key_others_can_read(self):
        """ SECURITY N5 (before stage B): the System-Web does not start with a TLS key that group/others may read;
        the BBS-Web only warns (as before). chmod 600 -> starts. """
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp, True)
        cert, key = os.path.join(tmp, 'c.pem'), os.path.join(tmp, 'k.pem')
        for path in (cert, key):
            with open(path, 'w') as f:
                f.write('x')
        os.chmod(key, 0o640)
        with mock.patch.object(ssl.SSLContext, 'load_cert_chain', lambda *a, **k: None):
            sys_web = WebListener('sys', {'enabled': True, 'host': LOCAL, 'tls_cert': cert,
                                          'tls_key': key}, security=make_hook('sys', FakeSec()))
            sys_web.cfg['port'] = 0
            self.assertEqual(sys_web.start(), 'TLS key file is readable for group/others (chmod 600)')
            self.assertIsNone(sys_web.server)
            self.assertIsNone(sys_web.ssl_ctx)
            bbs_web = WebListener('bbs', {'enabled': True, 'host': LOCAL, 'tls_cert': cert,
                                          'tls_key': key}, security=make_hook('bbs', FakeSec()))
            bbs_web.cfg['port'] = 0
            with self.assertLogs(level='WARNING') as logs:
                self.assertEqual(bbs_web.start(), '')
            bbs_web.stop()
            self.assertIn('readable for group/others', '\n'.join(logs.output))
            os.chmod(key, 0o600)
            sys_web = WebListener('sys', {'enabled': True, 'host': LOCAL, 'tls_cert': cert,
                                          'tls_key': key}, security=make_hook('sys', FakeSec()))
            sys_web.cfg['port'] = 0
            self.assertEqual(sys_web.start(), '')
            sys_web.stop()


class TestLogo(WebEnv):
    """ Logo and favicon (copies in web/static/common, never a path into gui/ or data/). """
    PNG = b'\x89PNG\r\n\x1a\n'

    def check_area(self, listener):
        c = self.conn(listener)
        for path in ('/popt_logo.png', '/favicon.png', '/icon_in.png', '/icon_out.png'):
            c.request('GET', path, headers={'Host': self.host(listener)})
            r = c.getresponse()
            body = r.read()
            self.assertEqual((r.status, r.getheader('Content-Type')), (200, 'image/png'), path)
            self.assertTrue(body.startswith(self.PNG), path)
            self.assertIsNone(r.getheader('Content-Encoding'))          # images are not gzipped
            self.assertLess(len(body), 64 * 1024, path)                 # small, not popt.png (2.4 MB)
        c.request('GET', '/', headers={'Host': self.host(listener)})
        page = c.getresponse().read().decode('utf-8')
        self.assertIn('src="/popt_logo.png"', page)
        self.assertIn('alt="PoPT-Logo"', page)
        self.assertIn('rel="icon" type="image/png" sizes="32x32" href="/favicon.png"', page)
        self.assertIn('substantially reworked and extended with the help of AI tools (not fully AI-generated). '
                      'Logo: AI-generated.', page)                     # footer note (user, via KOORDINATION)
        for path in ('/../gui/popt_logo_128.png', '/%2e%2e/%2e%2e/gui/popt_logo_128.png', '/common/popt_logo.png',
                     '/gui/popt_logo_128.png', '/popt.png', '/data/image/gui_png/status_ok.png', '/icons/x.png',
                     '/popt_logo.png/', '/POPT_LOGO.PNG'):
            c.request('GET', path, headers={'Host': self.host(listener)})
            r = c.getresponse()
            r.read()
            self.assertEqual(r.status, 404, path)

    def test_bbs_logo_favicon_no_escape(self):
        self.check_area(self.listener)

    def test_sys_logo_favicon_no_escape(self):
        sys_listener = WebListener('sys', dict(enabled=True, host=LOCAL), security=make_hook('sys', FakeSec()))
        sys_listener.cfg['port'] = 0
        self.assertEqual(sys_listener.start(), '')
        self.addCleanup(sys_listener.stop)
        self.check_area(sys_listener)


class TestSysArea(WebEnv):
    area = 'sys'

    def test_sys_listener_own_service_and_cookie(self):
        self.assertEqual(self.sec.names('register_service')[0][1][0], 'web_sys')
        c = self.conn()
        c.request('GET', '/api/session', headers={'Host': self.host()})
        r = c.getresponse()
        r.read()
        self.assertTrue(r.getheader('Set-Cookie').startswith('popt_sys_pre='))     # login token (O-9)
        cookie, _ = self.session()
        self.assertTrue(cookie.startswith('popt_sys='))


class TestRealEngine(WebEnv):
    """ The real security engine (no worker thread); localhost taken off the protection list. """
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix='popt_web_sec_')
        cfg = getNew_security_cfg()
        self.eng = SecurityEngine(cfg, self.dir)
        self.eng.protect.replace([])
        self.api = SecurityAPI(self.eng, SecurityAdmin(self.eng))
        install(self.api)
        self.addCleanup(uninstall)
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.sec = None
        hook = WebSecurity('bbs')       # the real get_security()
        self.listener = self.make_listener({}, hook=hook)
        self.socks = []

    def test_service_registered_and_counted(self):
        self.assertIn(('web_bbs', -1), self.eng._services)
        c = self.conn()
        c.request('GET', '/api/health', headers={'Host': self.host()})
        c.getresponse().read()
        end = time.monotonic() + 2
        while time.monotonic() < end and not (self.eng.traffic.ip_totals(LOCAL) or {}).get('tx_bytes'):
            time.sleep(0.01)
        totals = self.eng.traffic.ip_totals(LOCAL)
        self.assertTrue(totals['rx_bytes'] and totals['tx_bytes'])
        self.assertIn('web_bbs', totals['services'])
        self.eng.pump()
        kinds = {(e['service'], e['kind']) for e in self.eng._events}
        self.assertIn(('web_bbs', 'tcp_connect'), kinds)

    def test_banned_ip_refused(self):
        ban, err = self.api.ban(LOCAL, duration=600, reason='test')
        self.assertEqual(err, '')
        s = self.raw(b'GET / HTTP/1.1\r\nHost: ' + self.host().encode() + b'\r\n\r\n')
        self.assertEqual(self.read_all(s), b'')

    def test_ban_during_keep_alive(self):
        c = self.conn()
        c.request('GET', '/api/health', headers={'Host': self.host()})
        c.getresponse().read()
        self.api.ban(LOCAL, duration=600, reason='test')
        c.request('GET', '/api/health', headers={'Host': self.host()})
        with self.assertRaises((http.client.RemoteDisconnected, ConnectionError)):
            c.getresponse()

    def test_whitelist(self):
        cfg = getNew_security_cfg()
        cfg['whitelist'] = {'web_bbs': {'enabled': True, 'nets': [{'net': '192.0.2.0/24', 'note': ''}]}}
        self.eng.apply_cfg(cfg)
        self.eng.protect.replace([])
        s = self.raw(b'GET / HTTP/1.1\r\nHost: ' + self.host().encode() + b'\r\n\r\n')
        self.assertEqual(self.read_all(s), b'')


class TestReviewR20b(WebEnv):
    """ R20b W-S1 (500 as account oracle), W-S2 (silent connection), NITs W-N1/-N2/-N5/-N7. """
    extra_cfg = {'max_conn': 3, 'max_conn_ip': 3}

    def make_listener(self, extra, hook=None):
        listener = super().make_listener(extra, hook)

        def boom(req):
            raise RuntimeError('handler broken')
        listener.app.route('GET', '/api/boom', boom)
        return listener

    def test_silent_connection_ends_with_slow_client(self):
        start = time.monotonic()
        s = self.raw()                                  # not a single byte
        self.assertEqual(self.read_all(s, 3), b'')
        self.assertLess(time.monotonic() - start, 2.0)  # head_timeout 1 s from the accept, not keepalive
        time.sleep(0.3)
        self.assertEqual(len(self.sec.reports('slow_client')), 1)

    def test_silent_sockets_per_ip_limited(self):
        a, b = self.raw(), self.raw()
        time.sleep(0.2)
        third = self.raw()                              # 3rd silent socket of the IP: refused at once
        self.assertEqual(self.read_all(third, 0.5), b'')
        self.assertEqual(self.listener.open_connections(), 2)
        a.close()
        time.sleep(0.3)
        c = self.conn()                                 # one silent socket left: the IP gets service again
        c.request('GET', '/api/health', headers={'Host': self.host()})
        self.assertEqual(c.getresponse().status, 200)

    def test_head_deadline_counts_from_accept(self):
        s = self.raw()
        time.sleep(0.7)
        s.sendall(b'GET / HTTP/1.1\r\n')               # first byte late, head never ends
        start = time.monotonic()
        self.assertEqual(self.read_all(s, 3), b'')
        self.assertLess(time.monotonic() - start, 0.9)

    def test_full_listener_drops_idle_keepalive(self):
        idle = []
        for _ in range(3):
            c = self.conn()
            c.request('GET', '/api/health', headers={'Host': self.host()})
            c.getresponse().read()
            idle.append(c)
        c = self.conn()                                 # 4th: an idle one makes room
        c.request('GET', '/api/health', headers={'Host': self.host()})
        self.assertEqual(c.getresponse().status, 200)

    def test_empty_transfer_encoding_refused(self):
        s = self.raw(b'POST /api/echo HTTP/1.1\r\nHost: ' + self.host().encode() +
                     b'\r\nTransfer-Encoding:\r\nContent-Length: 2\r\n\r\n{}')
        self.assertTrue(self.read_all(s).startswith(b'HTTP/1.1 501'))

    def test_keepalive_ends_when_security_off(self):
        c = self.conn()
        c.request('GET', '/api/health', headers={'Host': self.host()})
        self.assertEqual(c.getresponse().read() != b'', True)
        self.listener.security_on = False
        c.request('GET', '/api/health', headers={'Host': self.host()})
        with self.assertRaises((http.client.HTTPException, OSError)):
            c.getresponse()

    def test_handler_error_is_http_bad_internal(self):
        log_helpers._THROTTLE.reset()
        with self.assertLogs('PoPT', level='ERROR') as logs:
            c = self.conn()
            c.request('GET', '/api/boom', headers={'Host': self.host()})
            self.assertEqual(c.getresponse().status, 500)
        self.assertEqual(self.sec.reports('http_bad')[-1][2]['reason'], 'internal')
        self.assertFalse(any('Traceback' in line for line in logs.output))

    def test_handler_error_log_throttled(self):
        """ LOGS>WEB-1 W1: a broken handler under load writes one ERROR line, not one per request. """
        log_helpers._THROTTLE.reset()
        with self.assertLogs('PoPT', level='ERROR') as logs:
            c = self.conn()
            for _ in range(5):
                c.request('GET', '/api/boom', headers={'Host': self.host()})
                r = c.getresponse()
                r.read()
                self.assertEqual(r.status, 500)
        self.assertEqual(len([x for x in logs.output if 'handler error' in x]), 1)
        self.assertEqual(len(self.sec.reports('http_bad')), 5)      # the security system still counts each

    def test_deep_json_no_500(self):
        c = self.conn()
        cookie, csrf = self.session(c)
        c.request('POST', '/api/echo', body=b'[' * 60000,
                  headers={'Host': self.host(), 'Cookie': cookie, 'X-CSRF': csrf, 'Content-Type': 'application/json'})
        r = c.getresponse()
        self.assertEqual((r.status, json.loads(r.read())), (200, {'got': None}))

    def test_account_recheck_ends_session(self):
        c = self.conn()
        token, sess = self.listener.sessions.create('MD1ABC', 'bbs_user')
        cookie = f'{self.listener.cookie_name}={token}'
        allowed = {'MD1ABC': True}
        self.listener.account_check = lambda user, data: allowed.get(user, False)
        c.request('GET', '/api/me', headers={'Host': self.host(), 'Cookie': cookie})
        self.assertEqual(c.getresponse().read(), b'{"user":"MD1ABC"}')
        allowed['MD1ABC'] = False                        # blocked meanwhile
        sess.data['checked'] = 0.0                       # SESSION_RECHECK over
        c.request('GET', '/api/me', headers={'Host': self.host(), 'Cookie': cookie})
        r = c.getresponse()
        r.read()
        self.assertEqual(r.status, 401)
        self.assertIsNone(self.listener.sessions.get(token))


class _NoHandshake:
    """ Stands in for the SSLContext (no certificate in the tests). """
    def __init__(self):
        self.wrapped = 0

    def wrap_socket(self, sock, server_side=True):
        """ Like a handshake with a stalled client: read until the reaper closes the socket. """
        self.wrapped += 1
        try:
            while sock.recv(64):
                pass
        except OSError:
            pass
        raise ssl.SSLError('test: no certificate')


class TestReviewR21cTls(WebEnv):
    """ R21c W-S2 on TLS: silent sockets get the first-byte deadline and count for SILENT_PER_IP,
    the handshake gets head_timeout from the accept once a byte came. No certificate needed.
    Wide margins (first byte 0.5 s, head 3 s): the tests also run on loaded machines. """
    extra_cfg = {'max_conn': 4, 'max_conn_ip': 4, 'head_timeout': 3.0}

    def setUp(self):
        patcher = mock.patch.object(web_server, 'FIRST_BYTE_TIMEOUT', 0.5)
        patcher.start()
        self.addCleanup(patcher.stop)
        super().setUp()
        self.ctx = self.listener.ssl_ctx = _NoHandshake()

    def phases(self):
        with self.listener.server._conn_lock:
            return sorted(st.phase for st in self.listener.server._conns.values())

    @staticmethod
    def wait_for(cond, timeout=2.0):
        end = time.monotonic() + timeout
        while not cond() and time.monotonic() < end:
            time.sleep(0.01)
        return cond()

    def test_silent_tls_socket_first_byte_deadline(self):
        start = time.monotonic()
        s = self.raw()                                  # TLS port, not a single byte
        self.assertEqual(self.read_all(s, 5), b'')
        self.assertLess(time.monotonic() - start, 2.0)  # first-byte deadline 0.5 s, far below head_timeout 3 s
        self.assertTrue(self.wait_for(lambda: len(self.sec.reports('slow_client')) == 1))
        self.assertEqual(self.ctx.wrapped, 0)

    def test_silent_tls_sockets_per_ip_limited(self):
        a, b = self.raw(), self.raw()
        self.assertTrue(self.wait_for(lambda: self.phases() == ['first', 'first'], 0.4))
        third = self.raw()                              # 3rd silent socket of the IP: refused at once
        self.assertEqual(self.read_all(third, 0.2), b'')
        self.assertLessEqual(self.listener.open_connections(), 2)

    def test_handshake_byte_gets_head_timeout_from_accept(self):
        start = time.monotonic()
        s = self.raw(b'\x16')                          # ClientHello starts at once, then the client stalls
        self.assertTrue(self.wait_for(lambda: self.phases() == ['head'], 0.4))
        self.assertEqual(self.read_all(s, 6), b'')
        elapsed = time.monotonic() - start
        self.assertGreater(elapsed, 1.0)                # well past the 0.5 s first-byte deadline
        self.assertLess(elapsed, 5.0)                   # head_timeout 3 s counted from the accept
        self.assertTrue(self.wait_for(lambda: len(self.sec.reports('slow_client')) == 1))

class TestAcceptGzip(unittest.TestCase):
    def test_explicit_gzip_wins(self):
        from web.server import _accepts_gzip
        self.assertTrue(_accepts_gzip('*;q=0, gzip'))
        self.assertFalse(_accepts_gzip('gzip;q=0, *'))
        self.assertTrue(_accepts_gzip('br, *'))
        self.assertFalse(_accepts_gzip('br'))


class TestIpGroup(unittest.TestCase):
    def test_ipv4_mapped_counts_as_ipv4(self):
        """ SECURITY>WEB-24 S1: ::ffff:a.b.c.d is that IPv4 client, not '::/64' together with every other one """
        from web.session import ip_group, net_group
        self.assertEqual(ip_group('::ffff:198.51.100.7'), '198.51.100.7')
        self.assertNotEqual(ip_group('::ffff:198.51.100.7'), ip_group('::ffff:203.0.113.9'))
        self.assertEqual(net_group('::ffff:198.51.100.7'), '198.51.100.0/24')
        self.assertEqual(net_group('::FFFF:198.51.100.7'), net_group('198.51.100.200'))
        # counter-check: real IPv6 stays /64 and /48, rubbish stays itself
        self.assertEqual(ip_group('2001:db8:1:2::5'), '2001:db8:1:2::/64')
        self.assertEqual(net_group('2001:db8:1:2::5'), '2001:db8:1::/48')
        self.assertEqual(ip_group('::1'), '::/64')
        self.assertEqual(ip_group('nonsense:x'), 'nonsense:x')

    def test_ipv6_per_64(self):
        from web.session import SessionStore, ip_group
        self.assertEqual(ip_group('2001:db8:1:2::5'), ip_group('2001:db8:1:2:ffff::9'))
        self.assertNotEqual(ip_group('2001:db8:1:2::5'), ip_group('2001:db8:1:3::5'))
        self.assertEqual(ip_group('192.0.2.7'), '192.0.2.7')
        store = SessionStore(60, 600, max_anon_ip=2)
        first = store.create(ip='2001:db8:1:2::1')[0]
        for i in range(2, 5):
            store.create(ip='2001:db8:1:2::%d' % i)
        self.assertIsNone(store.get(first))              # the /64 only pushes out its own


class TestHardeningR40(WebEnv):
    """ SECURITY>WEB-19 (hardening review R40): Slow-Read, sessions per account, anonymous sessions per net """

    def test_slow_read_ends_at_the_send_deadline(self):
        """ SOLL-1: a client that never reads a large answer keeps its slot only until the send deadline """
        from web import server as web_server
        big = b'x' * (8 * 1024 * 1024)                  # far more than the socket buffers of both sides
        self.listener.app.route('GET', '/api/big', lambda req: Response(200, big, 'application/octet-stream'))
        old_rate = web_server.SEND_MIN_RATE
        web_server.SEND_MIN_RATE = 1e12                 # deadline = body_timeout (1 s) - the size adds nothing
        self.addCleanup(setattr, web_server, 'SEND_MIN_RATE', old_rate)
        # small buffers on both sides (accepted sockets inherit SO_SNDBUF from the listening one), so the
        # write blocks on every machine, also where the kernel would buffer many MB
        self.listener.server.socket.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, 4096)
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        s.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 4096)
        s.settimeout(3)
        s.connect((LOCAL, self.port))
        self.socks.append(s)
        s.sendall(b'GET /api/big HTTP/1.1\r\nHost: ' + self.host().encode() + b'\r\n\r\n')
        start = time.monotonic()
        while not self.listener.open_connections() and time.monotonic() - start < 2:
            time.sleep(0.02)                            # the server has accepted the connection
        self.assertEqual(self.listener.open_connections(), 1)
        while self.listener.open_connections() and time.monotonic() - start < 5:
            time.sleep(0.1)                             # never read: the server blocks in write
        self.assertEqual(self.listener.open_connections(), 0)
        self.assertLess(time.monotonic() - start, 4)
        self.assertEqual(len(self.sec.reports('slow_client')), 1)

    def test_normal_answer_keeps_the_connection(self):
        """ the send deadline ends after sending: keep-alive works as before """
        c = self.conn()
        for _ in range(3):
            c.request('GET', '/api/health', headers={'Host': self.host()})
            self.assertEqual(c.getresponse().read() != b'', True)
            time.sleep(1.2)                             # longer than body_timeout, shorter than keepalive
        self.assertEqual(self.sec.reports('slow_client'), [])

    def test_sessions_per_account(self):
        """ SOLL-2: at most max_user sessions per account; the oldest of that account goes, nobody else's """
        from web.session import SessionStore
        store = SessionStore(60, 600, max_user=3)
        other = store.create('MD2XYZ', 'bbs_user', ip='192.0.2.9')[0]
        tokens = [store.create('MD1ABC', 'bbs_user', ip='192.0.2.%d' % i)[0] for i in range(5)]
        self.assertEqual([store.get(t) is not None for t in tokens], [False, False, True, True, True])
        self.assertIsNotNone(store.get(other))

    def test_anonymous_sessions_per_net(self):
        """ SOLL-3: many IPs of one /24 (or IPv6 /48) only push out anonymous sessions of that net """
        from web.session import SessionStore, net_group
        self.assertEqual(net_group('192.0.2.7'), '192.0.2.0/24')
        self.assertEqual(net_group('2001:db8:1:2::5'), net_group('2001:db8:1:ffff::9'))
        self.assertNotEqual(net_group('2001:db8:1::5'), net_group('2001:db8:2::5'))
        store = SessionStore(60, 600, max_anon=100, max_anon_net=4)
        keep = [store.create(ip='198.51.100.%d' % i)[0] for i in range(3)]
        user = store.create('MD1ABC', 'bbs_user', ip='192.0.2.1')[0]
        flood = [store.create(ip='192.0.2.%d' % i)[0] for i in range(10, 60)]
        self.assertTrue(all(store.get(t) is not None for t in keep))      # other net untouched
        self.assertIsNotNone(store.get(user))                             # logged in: never pushed out
        self.assertEqual(sum(store.get(t) is not None for t in flood), 4)
        v6 = [store.create(ip='2001:db8:7:%x::1' % i)[0] for i in range(6)]
        self.assertEqual(sum(store.get(t) is not None for t in v6), 4)    # one /48, different /64s


class TestThreadGuardsL6(WebEnv):
    """ CLEANUP>WEB-4 L6: an error in a reaper round or in verify_request must not stop the server. """
    def setUp(self):
        log_helpers._THROTTLE.reset()
        super().setUp()

    def get_me(self):
        c = self.conn()
        c.request('GET', '/api/session', headers={'Host': self.host()})
        r = c.getresponse()
        r.read()
        return r.status

    def test_reaper_survives_a_failing_round(self):
        server = self.listener.server
        real, calls = server.reap, []

        def flaky(now):
            calls.append(now)
            if len(calls) == 1:
                raise RuntimeError('reap broken')
            return real(now)
        server.reap = flaky
        with self.assertLogs('PoPT', level='ERROR') as logs:
            deadline = time.monotonic() + 3
            while len(calls) < 3 and time.monotonic() < deadline:
                time.sleep(0.05)
        self.assertGreaterEqual(len(calls), 3)                           # the thread went on
        self.assertIn('reaper round failed (RuntimeError)', '\n'.join(logs.output))
        self.assertTrue(all(th.is_alive() for th in self.listener._threads))

    def test_verify_request_error_refuses_and_serving_goes_on(self):
        from unittest import mock
        with mock.patch('web.server._norm_ip', side_effect=RuntimeError('verify broken')):
            with self.assertLogs('PoPT', level='ERROR') as logs:
                s = self.raw(b'GET /api/session HTTP/1.1\r\nHost: x\r\n\r\n')
                self.assertEqual(self.read_all(s, timeout=2.0), b'')     # refused: closed, no answer
        text = '\n'.join(logs.output)
        self.assertIn('connection check failed for', text)
        self.assertIn('(RuntimeError) - refused', text)
        self.assertNotIn('127.0.0.1', text)                             # host masked
        self.assertEqual(self.get_me(), 200)                            # serve_forever still runs


if __name__ == '__main__':
    unittest.main()
