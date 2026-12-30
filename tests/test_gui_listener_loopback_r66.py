"""
S3.1 layer 2 (DEV-Core/berichte/BAUPLAN_S3_1_GUI_LISTENER.md §6.2): the gui listener over loopback 127.0.0.1 with
http.client - transport rules of doc/protokolle/fern_gui.md §2 and §7: Origin, Host list, content type, Content-Length,
chunked, body size, proxy headers, binding of the token to the TCP connection, the event connection, limits of
connections without a login, start rules (off by default, loopback, TLS outside, key file mode), "remote off".
Port 0 (any free port); calls MD<n>xxx, addresses RFC 5737.
"""
import http.client
import json
import os
import shutil
import socket
import ssl
import subprocess
import tempfile
import threading
import time
import unittest
import unittest.mock

from core.ui_port import commands, wire
from core.ui_port.clients import registry
from core.ui_port.commands import COMMANDS
from core.ui_port.net.api import GuiApi
from test_gui_net_api_r66 import PW, Accounts, Clock, FakeSec as ApiSec, Lock
from test_ui_port_s2_facade import fake_core, tasker_round
from test_web_server import FakeSec as WebSec, make_hook
from web.gui_listener import GuiListener

LOCAL = '127.0.0.1'
CALL = 'MD1GUI'
JSON = 'application/json; charset=utf-8'


class Sec(WebSec, ApiSec):
    """ the web stack's calls (accept, allow, count ...) and the login ones (login_wait, report, audit) """

    def __init__(self):
        WebSec.__init__(self)
        self.admin.notice_state = lambda ids, state, who='': self.calls.append(
            ('notice_state', list(ids), state, who)) or list(ids)
        self.wait = self.wait_ip = 0.0
        self.raise_wait = False

    def report(self, service, ip, kind, port_id=-1, **detail):
        self.calls.append(('report', service, ip, kind, detail))

    def audit(self, service, action, call='', ip='', **detail):
        self.calls.append(('audit', service, action, call, ip, detail))

    def reports(self, kind):
        return [c for c in self.calls if c[0] == 'report' and len(c) > 3 and c[3] == kind]

    def notice(self, area, kind, text='', text_key='', args=None, severity='warn', ref='', key=''):
        self.calls.append(('notice', area, kind, dict(args or {}), severity))
        return 7


    def notices(self, kind):
        return [c for c in self.calls if c[0] == 'notice' and c[2] == kind]


class Env(unittest.TestCase):
    extra = {}

    def setUp(self):
        self.core = fake_core()
        self.sec = Sec()
        self.acc = Accounts()
        self.lock = Lock()
        self.stop_ev = threading.Event()
        th = threading.Thread(target=self._tasker, daemon=True)
        th.start()
        self.addCleanup(lambda: (self.stop_ev.set(), th.join(2)))
        self.ran = []
        commands.command('zzgui.mark', role='operator', local_only=False, args={'n': (int, 0)})(
            lambda core, n: self.ran.append(n))
        self.addCleanup(COMMANDS.pop, 'zzgui.mark', None)
        self.listener = self.make_listener(self.extra)

    def _tasker(self):
        while not self.stop_ev.is_set():
            tasker_round(self.core)
            time.sleep(0.005)

    def make_listener(self, extra, start=True):
        cfg = dict(enabled=True, host=LOCAL, port=0, head_timeout=2.0, body_timeout=2.0, login_deadline_s=2.0,
                   max_unauth=8)
        cfg.update(extra)
        api = GuiApi(self.core, get_security=lambda: self.sec, login_fn=self.acc.login,
                     account_fn=self.acc.state, lock=self.lock)
        listener = GuiListener(cfg, core=self.core, api=api, security=make_hook('gui', self.sec))
        listener.cfg['port'] = 0
        if start:
            self.assertEqual(listener.start(), '')
            self.addCleanup(listener.stop)
        return listener

    @property
    def port(self):
        return self.listener.address[1]

    def conn(self):
        c = http.client.HTTPConnection(LOCAL, self.port, timeout=5)
        self.addCleanup(c.close)
        return c

    def send(self, c, method, path, body=None, token=None, headers=None, raw=None):
        h = {'Host': f'{LOCAL}:{self.port}'}
        if body is not None or raw is not None:
            h['Content-Type'] = JSON
        if token:
            h['Authorization'] = f'Bearer {token}'
        h.update(headers or {})
        data = raw if raw is not None else (wire.dumps(body).encode() if body is not None else None)
        c.request(method, path, body=data, headers=h)
        r = c.getresponse()
        text = r.read()
        try:
            answer = wire.loads(text) if text else None
        except ValueError:
            answer = text
        return r.status, answer, r

    def login(self, c, call=CALL, pw=PW):
        return self.send(c, 'POST', '/gui/v1/login', {'call': call, 'password': pw, 'proto': ['gui/1'],
                                                       'popt_ver': '', 'client': 'test'})

    def ok_login(self, c):
        status, a, _ = self.login(c)
        self.assertEqual(status, 200, a)
        return a


class TestWays(Env):
    def test_login_query_call_events(self):
        ctl, ev = self.conn(), self.conn()
        a = self.ok_login(ctl)
        status, b, r = self.send(ctl, 'POST', '/gui/v1/query', {'name': 'channels'}, a['token'])
        self.assertEqual(status, 200)
        self.assertEqual(set(b), {'ok', 'value', 'version', 'secret'})
        self.assertEqual(r.getheader('Cache-Control'), 'no-store')
        self.assertIsNone(r.getheader('Set-Cookie'))
        self.assertEqual(self.send(ev, 'POST', '/gui/v1/events/attach', {'ticket': a['ticket']}, a['token'])[0], 200)
        status, b, _ = self.send(ctl, 'POST', '/gui/v1/call', {'name': 'zzgui.mark', 'args': {'n': 7}}, a['token'])
        self.assertEqual(status, 200, b)
        status, got, _ = self.send(ev, 'GET', '/gui/v1/events?seq=0&wait=5', token=a['token'])
        self.assertEqual(status, 200)
        self.assertIn(b['job_id'], [e['f']['id'] for e in got['events'] if e['kind'] == 'job_done'])
        self.assertEqual(self.ran, [7])
        self.assertEqual(self.send(ctl, 'POST', '/gui/v1/logout', {}, a['token'])[:2], (200, {'ok': True}))

    def test_refused_command_keeps_the_control_connection(self):
        ctl = self.conn()
        a = self.ok_login(ctl)
        status, b, _ = self.send(ctl, 'POST', '/gui/v1/call', {'name': 'core.quit'}, a['token'])
        self.assertEqual((status, b['error']), (403, 'CommandRefused'))
        self.assertEqual(self.send(ctl, 'POST', '/gui/v1/query', {'name': 'channels'}, a['token'])[0], 200)

    def test_token_on_a_second_connection(self):
        a = self.ok_login(self.conn())
        status, b, _ = self.send(self.conn(), 'POST', '/gui/v1/query', {'name': 'channels'}, a['token'])
        self.assertEqual((status, b['error']), (401, 'AuthFailed'))
        self.assertTrue(self.sec.reports('token_reuse'))

    def test_closing_the_control_connection_ends_the_token(self):
        self.listener.api.store.resume_s = 0.0      # TB-FG-2: without resume (with: test_gui_net_resume_tbfg2)
        ctl = self.conn()
        a = self.ok_login(ctl)
        ctl.close()
        end = time.monotonic() + 3
        while registry(self.core).get(a['client_id']) is not None and time.monotonic() < end:
            time.sleep(0.02)
        self.assertIsNone(registry(self.core).get(a['client_id']))

    def test_wrong_login_401_same_body(self):
        bodies = set()
        for call, pw in ((CALL, 'nope'), ('MD9XXX', PW), ('MD3GUI', PW)):
            status, b, _ = self.login(self.conn(), call, pw)
            self.assertEqual(status, 401)
            bodies.add(json.dumps(b, sort_keys=True))
        self.assertEqual(len(bodies), 1)
        self.assertEqual(len(self.sec.reports('login_fail')), 3)
        self.assertTrue(all(c[1] == 'gui' for c in self.sec.reports('login_fail')))

    def test_unknown_path_and_method(self):
        c = self.conn()
        self.assertEqual(self.send(c, 'GET', '/')[0], 403)
        self.assertEqual(self.send(self.conn(), 'GET', '/gui/v1/login')[0], 405)
        self.assertEqual(self.send(self.conn(), 'POST', '/api/health', {})[0], 403)


class TestTransport(Env):
    def test_origin_refused(self):
        for name, value in (('Origin', 'http://127.0.0.1'), ('Origin', 'null'), ('Sec-Fetch-Site', 'same-origin')):
            with self.subTest(name=name):
                status, b, _ = self.send(self.conn(), 'POST', '/gui/v1/login', {'call': CALL}, headers={name: value})
                self.assertEqual((status, b['error']), (403, 'Refused'))

    def test_host_not_on_the_list(self):
        for host in ('evil.example', f'192.0.2.10:{0}', ''):
            with self.subTest(host=host):
                status, b, _ = self.send(self.conn(), 'POST', '/gui/v1/login', {}, headers={'Host': host})
                self.assertEqual(status, 403)
                self.assertEqual(b['error'], 'Refused')

    def test_content_type(self):
        status, b, _ = self.send(self.conn(), 'POST', '/gui/v1/login', {}, headers={'Content-Type': 'text/plain'})
        self.assertEqual(status, 415)

    def test_no_length_and_chunked(self):
        for raw in (b'POST /gui/v1/login HTTP/1.1\r\nHost: %s\r\nContent-Type: application/json\r\n\r\n',
                    b'POST /gui/v1/login HTTP/1.1\r\nHost: %s\r\nContent-Type: application/json\r\n'
                    b'Transfer-Encoding: chunked\r\n\r\n2\r\n{}\r\n0\r\n\r\n'):
            with self.subTest(raw=raw[:60]):
                s = socket.create_connection((LOCAL, self.port), timeout=3)
                self.addCleanup(s.close)
                s.sendall(raw.replace(b'%s', f'{LOCAL}:{self.port}'.encode()))
                head = s.recv(200)
                self.assertTrue(head.startswith(b'HTTP/1.1 411'), head)

    def test_body_too_large_before_read(self):
        s = socket.create_connection((LOCAL, self.port), timeout=3)
        self.addCleanup(s.close)
        s.sendall((f'POST /gui/v1/login HTTP/1.1\r\nHost: {LOCAL}:{self.port}\r\nContent-Type: application/json\r\n'
                   f'Content-Length: {256 * 1024 + 1}\r\n\r\n').encode())
        self.assertTrue(s.recv(200).startswith(b'HTTP/1.1 413'))

    def test_not_wire_data(self):
        for raw in (b'{"x": NaN}', b'[' * 40 + b']' * 40, b'\xff\xfe', b'{'):
            with self.subTest(raw=raw[:10]):
                status, b, _ = self.send(self.conn(), 'POST', '/gui/v1/login', raw=raw)
                self.assertEqual((status, b['error']), (400, 'WireError'))

    def test_proxy_headers_refused(self):
        for name in ('X-Forwarded-For', 'Forwarded', 'X-Real-IP'):
            with self.subTest(name=name):
                status, _, _ = self.send(self.conn(), 'POST', '/gui/v1/login', {}, headers={name: '198.51.100.7'})
                self.assertEqual(status, 400)
        self.assertFalse([c for c in self.sec.calls if c[0] in ('allow', 'accept') and '198.51.100.7' in c[1]])

    def test_unauthenticated_connections_limited(self):
        self.listener.cfg['max_unauth'] = 2
        socks = []
        for _ in range(4):
            s = socket.create_connection((LOCAL, self.port), timeout=3)
            self.addCleanup(s.close)
            socks.append(s)
        time.sleep(0.3)
        closed = 0
        for s in socks:
            s.settimeout(0.5)
            try:
                if s.recv(1) == b'':
                    closed += 1
            except socket.timeout:
                pass
            except OSError:
                closed += 1
        self.assertGreaterEqual(closed, 2)                  # max_unauth 2

    def test_login_deadline(self):
        s = socket.create_connection((LOCAL, self.port), timeout=5)
        self.addCleanup(s.close)
        s.sendall(b'P')                                     # a byte, then nothing
        start = time.monotonic()
        self.assertEqual(s.recv(10), b'')
        self.assertLess(time.monotonic() - start, 4.5)

    def test_remote_off(self):
        ctl = self.conn()
        a = self.ok_login(ctl)
        self.lock.locked = True
        end = time.monotonic() + 3
        while registry(self.core).get(a['client_id']) is not None and time.monotonic() < end:
            time.sleep(0.05)
        self.assertIsNone(registry(self.core).get(a['client_id']))
        status, b, _ = self.login(self.conn())
        self.assertEqual((status, b['error']), (503, 'Unavailable'))

    def test_security_off_no_service(self):
        self.sec.enabled = False
        self.listener.check_security()
        s = socket.create_connection((LOCAL, self.port), timeout=3)
        self.addCleanup(s.close)
        self.assertEqual(s.recv(10), b'')

    def test_no_token_in_any_log_or_security_call(self):
        from cfg.logger_config import logger
        import logging
        lines = []
        handler = logging.Handler(logging.DEBUG)
        handler.emit = lambda record: lines.append(record.getMessage())
        logger.addHandler(handler)
        self.addCleanup(logger.removeHandler, handler)
        old = logger.level
        logger.setLevel(logging.DEBUG)
        self.addCleanup(logger.setLevel, old)
        ctl = self.conn()
        a = self.ok_login(ctl)
        self.send(self.conn(), 'POST', '/gui/v1/query', {'name': 'channels'}, a['token'])     # 401
        self.send(self.conn(), 'POST', '/gui/v1/events/attach', {'ticket': a['ticket']}, 'bad-token')
        self.send(ctl, 'POST', '/gui/v1/call', {'name': 'core.quit'}, a['token'])            # 403
        self.login(self.conn(), pw='wrong-secret-77')
        text = '\n'.join(lines) + repr(self.sec.calls)      # check_data too: it sees the request line only
        for secret in (a['token'], a['ticket'], PW, 'wrong-secret-77', 'Bearer'):
            self.assertNotIn(secret, text)



class TestUnauthLimits(Env):
    """ SECURITY>CORE-45 KANN 1: one connection without a login per address, a free place for an address with a
    login within 24 h, the login deadline reported as slow_client """
    extra = dict(max_unauth=1, head_timeout=10.0, login_deadline_s=10.0)

    def raw(self):
        s = socket.create_connection((LOCAL, self.port), timeout=3)
        self.addCleanup(s.close)
        return s

    def refused(self, s):
        try:
            return s.recv(10) == b''
        except socket.timeout:
            return False

    def test_one_per_address(self):
        with unittest.mock.patch('web.gui_listener.is_loopback', return_value=False):
            self.listener.cfg['max_unauth'] = 8
            first = self.raw()
            time.sleep(0.2)
            second = self.raw()
            second.settimeout(1.5)
            self.assertTrue(self.refused(second))
            first.settimeout(0.3)
            self.assertFalse(self.refused(first))

    def test_free_place_after_a_login(self):
        first = self.raw()
        time.sleep(0.2)
        second = self.raw()
        second.settimeout(1.5)
        self.assertTrue(self.refused(second))           # max_unauth 1, the address never logged in
        self.listener._note_login(LOCAL)
        third = self.raw()
        third.settimeout(0.3)
        self.assertFalse(self.refused(third))           # the free place
        fourth = self.raw()
        fourth.settimeout(1.5)
        self.assertTrue(self.refused(fourth))
        first.close()

    def test_ended_login_connection_takes_no_place(self):
        """ E11.23b: a relogin replaces the old login; its connection stays open until the deadline, but it had a
            login - it takes no place "without a login", the next connection of the address goes on at once """
        with unittest.mock.patch('web.gui_listener.is_loopback', return_value=False):
            old = self.conn()
            self.ok_login(old)
            new = self.conn()
            self.ok_login(new)                          # 'replaced': the old connection is unbound, still open
            third = self.raw()
            third.settimeout(1.0)
            self.assertFalse(self.refused(third))
            fourth = self.raw()                         # counter-check: a second one without a login is refused
            fourth.settimeout(1.5)
            self.assertTrue(self.refused(fourth))

    def test_known_address_forgotten_after_24h(self):
        self.listener._note_login('192.0.2.7')
        self.assertTrue(self.listener.known_ip('192.0.2.7'))
        self.listener._known_ips['192.0.2.7'] -= 24 * 3600 + 1
        self.assertFalse(self.listener.known_ip('192.0.2.7'))
        self.assertFalse(self.listener.known_ip('192.0.2.8'))

    def test_login_deadline_reported_as_slow_client(self):
        self.listener.cfg['login_deadline_s'] = 0.3
        s = self.raw()
        s.settimeout(4)
        self.assertEqual(s.recv(10), b'')
        for _ in range(40):
            if self.sec.reports('slow_client'):
                break
            time.sleep(0.05)
        self.assertEqual([c[2] for c in self.sec.reports('slow_client')], [LOCAL])


class TestUnboundSilent(Env):
    """ SECURITY>KOORDINATION-405 S3: a keep-alive connection that had a login and lost it (logout, idle_s/max_s,
    "remote off") is closed after the login deadline without a slow_client report; S5: an unreadable remote lock
    is logged with its class name and counts as off """
    extra = dict(head_timeout=10.0)

    def setUp(self):
        super().setUp()
        self.listener.cfg['login_deadline_s'] = 0.3     # below the config range: set on the running listener

    def closed(self, c):
        c.sock.settimeout(4)
        return c.sock.recv(10) == b''

    def wait_reaper(self):
        time.sleep(1.5)                     # the reaper runs about every 0.5 s: a report would be there by now

    def test_logout_closed_without_report(self):
        ctl = self.conn()
        a = self.ok_login(ctl)
        self.assertEqual(self.send(ctl, 'POST', '/gui/v1/logout', {}, a['token'])[0], 200)
        self.assertTrue(self.closed(ctl))
        self.wait_reaper()
        self.assertEqual(self.sec.reports('slow_client'), [])

    def test_lifetime_end_closed_without_report(self):
        ctl = self.conn()
        self.ok_login(ctl)
        self.listener.api.store.clear('max_s')          # idle_s/max_s end the login the same way
        self.assertTrue(self.closed(ctl))
        self.wait_reaper()
        self.assertEqual(self.sec.reports('slow_client'), [])

    def test_remote_off_closed_without_report(self):
        ctl = self.conn()
        self.ok_login(ctl)
        self.lock.locked = True
        self.assertTrue(self.closed(ctl))
        self.wait_reaper()
        self.assertEqual(self.sec.reports('slow_client'), [])

    def test_counter_check_failed_login_still_reported(self):
        ctl = self.conn()
        self.assertEqual(self.login(ctl, pw='wrong-secret-77')[0], 401)    # never bound: the deadline counts
        self.assertTrue(self.closed(ctl))
        for _ in range(40):
            if self.sec.reports('slow_client'):
                break
            time.sleep(0.05)
        self.assertEqual([c[2] for c in self.sec.reports('slow_client')], [LOCAL])

    def test_unreadable_lock_logged_and_off(self):
        from cfg.logger_config import logger
        import logging
        lines = []
        handler = logging.Handler(logging.WARNING)
        handler.emit = lambda record: lines.append(record.getMessage())
        logger.addHandler(handler)
        self.addCleanup(logger.removeHandler, handler)
        ctl = self.conn()
        a = self.ok_login(ctl)
        self.lock.raise_ = True
        end = time.monotonic() + 3
        while registry(self.core).get(a['client_id']) is not None and time.monotonic() < end:
            time.sleep(0.05)
        self.assertIsNone(registry(self.core).get(a['client_id']))          # fail closed: every login ended
        self.assertTrue(any('remote lock not readable (RuntimeError)' in t for t in lines), lines)


class TestKannR68(Env):
    """ SECURITY>KOORDINATION-405 KANN: refusals the PoPT GUI never causes are reported as http_bad with a reason;
    a 401 of a token is not (the real GUI gets it after idle_s or a replaced login); _known_ips under a lock """

    def bad(self):
        return [c[4].get('reason') for c in self.sec.reports('http_bad')]

    def test_reasons(self):
        self.send(self.conn(), 'GET', '/other')
        self.send(self.conn(), 'POST', '/gui/v1/nothing', {})
        self.send(self.conn(), 'GET', '/gui/v1/login')
        self.send(self.conn(), 'POST', '/gui/v1/login', raw=b'{}', headers={'Content-Type': 'text/plain'})
        self.send(self.conn(), 'POST', '/gui/v1/login', raw=b'{not wire')
        end = time.monotonic() + 2
        while len(self.bad()) < 5 and time.monotonic() < end:
            time.sleep(0.02)
        self.assertEqual(sorted(self.bad()), ['gui_ctype', 'gui_method', 'gui_way', 'gui_way', 'gui_wire'])

    def test_counter_check_token_401_no_reason(self):
        status = self.send(self.conn(), 'POST', '/gui/v1/query', {'name': 'channels'}, 'no-such-token')[0]
        self.assertEqual(status, 401)
        time.sleep(0.2)
        self.assertEqual(self.bad(), [])

    def test_known_ips_parallel(self):
        errors = []

        def run(n):
            try:
                for i in range(300):
                    self.listener._note_login(f'192.0.2.{(n * 7 + i) % 200}')
                    self.listener.known_ip('192.0.2.9')
            except Exception as ex:     # noqa: BLE001 - collected for the assertion
                errors.append(ex)
        threads = [threading.Thread(target=run, args=(n,)) for n in range(8)]
        for th in threads:
            th.start()
        for th in threads:
            th.join(10)
        self.assertEqual(errors, [])
        self.assertLessEqual(len(self.listener._known_ips), self.listener.KNOWN_MAX)


class TestCheckDataHead(Env):
    """ SECURITY>CORE-45 KANN 2: the first-bytes probe gets the head only, never the body of /login """

    def test_login_body_never_in_check_data(self):
        s = socket.create_connection((LOCAL, self.port), timeout=3)
        self.addCleanup(s.close)
        body = wire.dumps({'call': CALL, 'password': 'pw-probe-91', 'proto': ['gui/1'], 'popt_ver': '',
                           'client': 't'}).encode()
        s.sendall(b'POST /gui/v1/login HTTP/1.1\r\nHost: 127.0.0.1\r\nContent-Type: application/json\r\n'
                  b'Content-Length: ' + str(len(body)).encode() + b'\r\n\r\n' + body)
        s.recv(4096)
        probes = [c for c in self.sec.calls if c[0] == 'check_data']
        self.assertTrue(probes)
        for c in probes:
            data = c[1][2]
            self.assertEqual(data, b'POST /gui/v1/login HTTP/1.1\r\n')
            self.assertNotIn(b'pw-probe', data)

    def test_broken_login_requests_never_give_the_password(self):
        """ Security-366: also a broken request (LF only, no Host, a bad length, a header line without colon) """
        body = b'{"call": "MD1GUI", "password": "pw-probe-92"}'
        for head in (b'POST /gui/v1/login HTTP/1.1\nContent-Type: application/json\n\n',
                     b'POST /gui/v1/login HTTP/1.1\r\nContent-Length: 9999\r\n\r\n',
                     b'POST /gui/v1/login HTTP/1.1\r\nbroken header line\r\n\r\n',
                     b'POST /gui/v1/login HTTP/1.0\r\n\r\n'):
            self.sec.calls.clear()
            s = socket.create_connection((LOCAL, self.port), timeout=3)
            self.addCleanup(s.close)
            s.sendall(head + body)
            try:
                s.recv(4096)
            except OSError:
                pass        # refused and closed: only the probe matters here
            probes = [c[1][2] for c in self.sec.calls if c[0] == 'check_data']
            self.assertTrue(probes, head)
            self.assertNotIn(b'pw-probe', b''.join(probes), head)
            self.assertNotIn(b'pw-probe', repr(self.sec.calls).encode(), head)

    def test_hook_cuts_at_the_head_end(self):
        from test_web_server import make_hook
        for area, first in (('gui', b'POST / HTTP/1.1\n'), ('bbs', b'POST / HTTP/1.1\nHost: x\n\n')):
            self.sec.calls.clear()
            hook = make_hook(area, self.sec)
            hook.check_first(LOCAL, b'POST / HTTP/1.1\nHost: x\n\n{"password": "pw-x"}')
            hook.check_first(LOCAL, b'SSH-2.0-probe without any head end')
            data = [c[1][2] for c in self.sec.calls if c[0] == 'check_data']
            self.assertEqual(data, [first, b'SSH-2.0-probe without any head end'], area)


class TestStart(Env):
    def setUp(self):
        self.core = fake_core()
        self.sec = Sec()
        self.acc = Accounts()
        self.lock = Lock()

    def test_defaults(self):
        from cfg.web_cfg import getNew_web_area_cfg, getNew_web_cfg, normalize_web_cfg
        cfg = getNew_web_area_cfg('gui')
        self.assertFalse(cfg['enabled'])
        self.assertEqual((cfg['host'], cfg['port']), ('127.0.0.1', 10083))
        self.assertNotIn('gui', getNew_web_cfg())                 # not configured: not there, not started
        self.assertNotIn('gui', normalize_web_cfg({}))
        forced = normalize_web_cfg({'gui': {'allow_plain': True, 'behind_proxy': True, 'max_gui': 99}})['gui']
        self.assertEqual((forced['allow_plain'], forced['behind_proxy'], forced['max_gui']), (False, False, 3))

    def test_outside_loopback_without_tls_is_no_tls_refusal(self):
        """ N199: outside loopback without TLS starts (home network, tests/test_gui_listener_lan_plain_n199);
        192.0.2.10 is no address of this computer, so only the bind fails """
        listener = self.make_listener({'host': '192.0.2.10'}, start=False)
        problem = listener.start()
        self.assertNotIn('TLS', problem)
        self.assertIn('bind', problem)
        self.assertIsNone(listener.server)

    def test_allow_plain_never(self):
        listener = self.make_listener({'host': '192.0.2.10', 'allow_plain': True}, start=False)
        self.assertNotEqual(listener.start(), '')

    def test_key_readable_by_others(self):
        if os.name != 'posix':
            self.skipTest('POSIX file modes')
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d)
        key, cert = os.path.join(d, 'k.pem'), os.path.join(d, 'c.pem')
        for p in (key, cert):
            with open(p, 'w') as f:
                f.write('x')
        os.chmod(key, 0o644)
        listener = self.make_listener({'tls_cert': cert, 'tls_key': key}, start=False)
        self.assertIn('readable', listener.start())

    def test_security_not_running(self):
        self.sec.enabled = False
        listener = self.make_listener({}, start=False)
        self.assertEqual(listener.start(), 'security system not running')

    def test_service_off_by_default(self):
        from web.service import WebService
        svc = WebService(get_cfg=lambda: {}, listener_factory=lambda area, cfg: self.fail('started'))
        self.assertNotIn('gui', svc.start())
        svc = WebService(get_cfg=lambda: {'gui': {'enabled': False}},
                         listener_factory=lambda area, cfg: self.fail('started'))
        self.assertEqual(svc.start().get('gui'), 'off')

    def test_service_starts_the_gui_listener(self):
        from web.service import WebService
        made = []
        svc = WebService(get_cfg=lambda: {'gui': {'enabled': True}},
                         listener_factory=lambda area, cfg: made.append(area) or self._Started())
        self.assertEqual(svc.start().get('gui'), '')
        self.assertEqual(made, ['gui'])

    class _Started:
        cfg = {}

        def start(self):
            return ''

        def stop(self):
            pass


@unittest.skipUnless(shutil.which('openssl'), 'openssl not here')
class TestTls(Env):
    def setUp(self):
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d)
        self.cert, key = os.path.join(d, 'c.pem'), os.path.join(d, 'k.pem')
        subprocess.run(['openssl', 'req', '-x509', '-newkey', 'rsa:2048', '-nodes', '-days', '1', '-subj',
                        '/CN=localhost', '-keyout', key, '-out', self.cert], check=True, capture_output=True,
                       timeout=60)
        os.chmod(key, 0o600)
        self.extra = {'tls_cert': self.cert, 'tls_key': key}
        super().setUp()

    def conn(self):
        ctx = ssl.create_default_context(cafile=self.cert)
        ctx.check_hostname = False
        c = http.client.HTTPSConnection(LOCAL, self.port, timeout=5, context=ctx)
        self.addCleanup(c.close)
        return c

    def test_login_over_tls(self):
        c = self.conn()
        a = self.ok_login(c)
        self.assertEqual(self.send(c, 'POST', '/gui/v1/query', {'name': 'channels'}, a['token'])[0], 200)



class TestListenerNotice(Env):
    """ KOORDINATION>CORE-110: listener_open with bind address, port and TLS at the start, listener_closed at the
    stop - for the sysop, whichever way the listener went on """
    def test_open_and_closed(self):
        opened = self.sec.notices('listener_open')
        self.assertEqual(len(opened), 1)
        _, area, _, args, severity = opened[0]
        self.assertEqual((area, args, severity),
                         ('gui', {'host': LOCAL, 'port': self.port, 'tls': False, 'plain': False}, 'info'))
        self.assertEqual(self.sec.notices('listener_closed'), [])
        self.listener.stop()
        closed = self.sec.notices('listener_closed')
        self.assertEqual([c[3] for c in closed], [args])
        self.listener.stop()                                        # a second stop: no second notice
        self.assertEqual(len(self.sec.notices('listener_closed')), 1)

    def test_open_notice_done_at_the_stop(self):
        self.listener.stop()
        self.assertEqual([c for c in self.sec.calls if c[0] == 'notice_state'],
                         [('notice_state', [7], 'done', 'gui_listener')])

    def test_no_notice_when_not_started(self):
        before = len(self.sec.notices('listener_open'))
        listener = self.make_listener({'host': '192.0.2.10'}, start=False)     # outside loopback without TLS
        self.assertNotEqual(listener.start(), '')
        listener.stop()
        self.assertEqual(len(self.sec.notices('listener_open')), before)
        self.assertEqual(self.sec.notices('listener_closed'), [])



@unittest.skipUnless(shutil.which('openssl'), 'openssl not here')
class TestNoticeOutsideLoopback(TestTls):
    """ SECURITY>CORE-50: bound outside loopback the notice is 'warn' - decided by the same is_loopback as the TLS
    duty of start() (patched here: the test listens on loopback, with TLS) """
    def setUp(self):
        from unittest import mock
        from web import gui_listener
        p = mock.patch.object(gui_listener, 'is_loopback', return_value=False)
        p.start()
        self.addCleanup(p.stop)
        super().setUp()

    def test_warn(self):
        opened = self.sec.notices('listener_open')
        self.assertEqual([(c[3]['tls'], c[4]) for c in opened], [(True, 'warn')])


if __name__ == '__main__':
    unittest.main()
