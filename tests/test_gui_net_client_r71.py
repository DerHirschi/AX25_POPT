"""
R71 (KOORDINATION>WEB-31/32, GUI>WEB-11, SECURITY>KOORDINATION-448): core/ui_port/net/client.NetClient against the
real gui listener over loopback - login, events, queries, commands, state, logout - and the pin check: on
CertUnknown and CertChanged not one byte goes out after the handshake (login and relogin). Port 0 (any free port),
calls MD<n>xxx, addresses RFC 5737.
"""
import hashlib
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

from core.ui_port import net_admin
from core.ui_port.call_book import RESULT_UNKNOWN
from core.ui_port.net import client as nc
from core.ui_port.net.client import NetClient
from test_gui_listener_loopback_r66 import CALL, LOCAL, Env
from test_gui_net_api_r66 import PW

ADMIN = 'MD4ADM'


def wait_for(test, client, cond, timeout=5.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        client.poll()
        if cond():
            return True
        time.sleep(0.01)
    test.fail('condition not reached')


def make_cert(folder, name):
    cert, key = os.path.join(folder, f'{name}.pem'), os.path.join(folder, f'{name}.key')
    subprocess.run(['openssl', 'req', '-x509', '-newkey', 'rsa:2048', '-nodes', '-days', '1', '-subj',
                    '/CN=localhost', '-keyout', key, '-out', cert], check=True, capture_output=True, timeout=60)
    os.chmod(key, 0o600)
    return cert, key


def pin_of(cert_file):
    with open(cert_file) as f:
        return hashlib.sha256(ssl.PEM_cert_to_DER_cert(f.read())).hexdigest()


class CaptureServer:
    """ a TLS server that records every byte a client sends after the handshake (it never answers) """

    def __init__(self, cert, key):
        self.ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        self.ctx.load_cert_chain(cert, key)
        self.sock = socket.socket()
        self.sock.bind((LOCAL, 0))
        self.sock.listen(4)
        self.port = self.sock.getsockname()[1]
        self.got = []
        self.handshakes = 0
        self._stop = False
        self.thread = threading.Thread(target=self._run, daemon=True)
        self.thread.start()

    def _run(self):
        self.sock.settimeout(0.2)
        while not self._stop:
            try:
                raw, _ = self.sock.accept()
            except (socket.timeout, OSError):
                continue
            threading.Thread(target=self._serve, args=(raw,), daemon=True).start()

    def _serve(self, raw):
        try:
            tls = self.ctx.wrap_socket(raw, server_side=True)
            self.handshakes += 1
            tls.settimeout(2.0)
            while True:
                data = tls.recv(65536)
                if not data:
                    break
                self.got.append(data)
        except (OSError, ssl.SSLError):
            pass
        finally:
            raw.close()

    def stop(self):
        self._stop = True
        self.sock.close()
        self.thread.join(2)


class Base(Env):
    def setUp(self):
        super().setUp()
        self.acc.users[ADMIN] = ['admin', PW, 'h4', False]

    def client(self, **kw):
        c = NetClient(LOCAL, self.port, tls=False, **kw)
        self.addCleanup(c.close)
        return c

    def logged_in(self, call=CALL):
        c = self.client()
        events = []
        c.subscribe(lambda kind, f: events.append((kind, dict(f))))
        got = []
        c.login_async(call, PW, lambda ok, error, info: got.append((ok, error, info, len(events))))
        wait_for(self, c, lambda: got and c.state == 'connected' and events)
        self.assertTrue(got[0][0], got)
        return c, events, got[0]


class TestArguments(unittest.TestCase):
    def test_types_raise_at_once(self):
        for host, port in (('', 1), (None, 1), (LOCAL, 0), (LOCAL, 65536), (LOCAL, True), (LOCAL, '1')):
            with self.assertRaises(TypeError):
                NetClient(host, port)
        c = NetClient(LOCAL, 10093, tls=False)
        with self.assertRaises(TypeError):
            c.login_async('MD1ABC', None, lambda *a: None)
        with self.assertRaises(TypeError):
            c.login_async('MD1ABC', PW, None)
        with self.assertRaises(TypeError):
            c.step_up_async(5, lambda *a: None)
        c.close()

    def test_pin_form(self):
        pin = 'ab' * 32
        self.assertEqual(nc.norm_pin(pin.upper()), pin)
        self.assertEqual(nc.norm_pin(':'.join(pin[i:i + 2] for i in range(0, 64, 2))), pin)
        self.assertIsNone(nc.norm_pin(None))
        for bad in ('ab' * 31, 'zz' * 32, ''):
            with self.assertRaises(ValueError):
                nc.norm_pin(bad)
        with self.assertRaises(TypeError):
            nc.norm_pin(42)

    def test_server_text(self):
        self.assertEqual(NetClient('192.0.2.10', 10093).server, '192.0.2.10:10093')
        self.assertEqual(NetClient('2001:db8::5', 10094).server, '[2001:db8::5]:10094')

    def test_plain_localhost_must_resolve_to_loopback(self):
        fake = [(socket.AF_INET, socket.SOCK_STREAM, 6, '', ('192.0.2.10', 10093))]
        with unittest.mock.patch.object(nc.socket, 'getaddrinfo', return_value=fake):
            self.assertIsNone(nc.loopback_address('localhost', 10093))
            c = NetClient('localhost', 10093, tls=False)
            got = []
            with unittest.mock.patch.object(nc.socket, 'create_connection', side_effect=AssertionError('connected')):
                c.login_async('MD1ABC', 'pw-not-sent', lambda *a: got.append(a))
                end = time.monotonic() + 3
                while not got and time.monotonic() < end:
                    c.poll()
                    time.sleep(0.01)
            c.close()
        self.assertTrue(got and got[0][1].startswith('Refused:'), got)
        self.assertEqual(nc.loopback_address('127.0.0.1', 10093), '127.0.0.1')

    def test_plain_only_to_this_computer(self):
        for host in ('127.0.0.1', 'localhost', '::1', '[::1]'):
            self.assertTrue(nc.is_local_host(host), host)
        self.assertFalse(nc.is_local_host('192.0.2.10'))
        c = NetClient('192.0.2.10', 10093, tls=False)
        got = []
        with unittest.mock.patch.object(nc.socket, 'create_connection', side_effect=AssertionError('connected')):
            c.login_async('MD1ABC', 'pw-not-sent', lambda *a: got.append(a))
            end = time.monotonic() + 3
            while not got and time.monotonic() < end:
                c.poll()
                time.sleep(0.01)
        self.assertEqual(got[0][0], False)
        self.assertTrue(got[0][1].startswith('Refused:'), got)
        c.close()


class TestEarlyJobDone(unittest.TestCase):
    """ a job_done that comes over the event connection before the control answer bound its job id """

    def client(self, job_id):
        c = NetClient(LOCAL, 10093, tls=False)
        self.addCleanup(c.close)
        c._ctl_request = lambda gen, way, body, sent_matters=False, **_kw: (c._take_event(
            'job_done', {'id': job_id, 'name': body['name'], 'ok': True, 'error': '', 'result': 5}) or
            (200, {'ok': True, 'job_id': job_id}))
        return c

    def test_query_async_ends_at_the_bind(self):
        c = self.client(77)
        got = []
        c._send_query(c._gen, c._tickets.new('channel', lambda *a: got.append(a), None, 10.0), 'channel',
                      {'name': 'channel'})
        c.poll()
        self.assertEqual(got, [(True, '', 5)])
        self.assertEqual(dict(c._recent), {})

    def test_call_async_ends_at_the_bind(self):
        c = self.client(78)
        got = []
        c._send_call(c._gen, c._calls.new('call#1', lambda *a: got.append(a), None, float('inf')),
                     {'name': 'zzgui.mark'})
        c.poll()
        self.assertEqual(got, [(True, '', 5)])

    def test_call_once_to_the_subscribers_and_not_left_open(self):
        c = self.client(79)
        events = []
        c.subscribe(lambda kind, f: events.append((kind, f.get('id'))))
        self.assertEqual(c._call_sync('zzgui.mark', {}, False), 79)
        c.poll()
        self.assertEqual(events, [('job_done', 79)])
        self.assertEqual(len(c._book), 0)

    def test_an_early_one_expires(self):
        c = NetClient(LOCAL, 10093, tls=False)
        self.addCleanup(c.close)
        c._take_event('job_done', {'id': 5, 'ok': True})
        c._recent[5] = (time.monotonic() - nc.RECENT_KEEP_S - 1, c._recent[5][1])
        c._take_event('job_done', {'id': 6, 'ok': True})
        self.assertEqual(list(c._recent), [6])


class TestEndedWhy(unittest.TestCase):
    """ the store keeps why a login ended by its token hash (GONE_KEEP_S): an events request after the end learns it """

    def test_kept_for_the_token_only_and_not_for_ever(self):
        from core.ui_port.net import tokens
        t = [100.0]
        store = tokens.TokenStore(clock=lambda: t[0])
        login, token, _ = store.new(CALL, 'operator', None, 'conn-a', LOCAL, 'fp', 0)
        self.assertEqual(store.ended_why(token), '')
        store.end(login, 'password_changed')
        self.assertEqual(store.ended_why(token), 'password_changed')
        self.assertEqual(store.ended_why(token + 'x'), '')
        self.assertEqual(store.ended_why(None), '')
        t[0] += tokens.GONE_KEEP_S + 1
        self.assertEqual(store.ended_why(token), '')


class TestLogin(Base):
    def test_login_answer_and_state_event_after_done(self):
        c, events, (ok, error, info, before) = self.logged_in()
        self.assertEqual((ok, error), (True, ''))
        self.assertEqual(info['role'], 'operator')
        self.assertIs(info['remote_system'], False)
        self.assertEqual(info['proto'], 'gui/1')
        self.assertIsInstance(info['warn'], list)
        self.assertEqual(before, 0)                 # done came before the client_state event
        self.assertEqual(events[0][0], 'client_state')
        self.assertEqual((events[0][1]['state'], events[0][1]['why']), ('connected', 'login'))
        self.assertEqual((c.role, c.state, c.server), ('operator', 'connected', f'{LOCAL}:{self.port}'))
        self.assertTrue(c.client_id.startswith('net'))

    def test_wrong_password(self):
        c = self.client()
        got = []
        c.login_async(CALL, 'wrong-pw-1', lambda *a: got.append(a))
        wait_for(self, c, lambda: got)
        self.assertEqual(got[0][0], False)
        self.assertTrue(got[0][1].startswith('AuthFailed'), got)
        self.assertEqual(c.state, 'closed')

    def test_no_listener(self):
        s = socket.socket()
        s.bind((LOCAL, 0))
        port = s.getsockname()[1]
        s.close()
        c = NetClient(LOCAL, port, tls=False)
        self.addCleanup(c.close)
        got = []
        c.login_async(CALL, PW, lambda *a: got.append(a))
        wait_for(self, c, lambda: got)
        self.assertTrue(got[0][1].startswith('NoConnection'), got)

    def test_remote_system_in_the_login_and_when_it_changes(self):
        with unittest.mock.patch.object(net_admin, 'remote_system_on', lambda: True):
            c, events, (_, _, info, _) = self.logged_in()
            self.assertIs(info['remote_system'], True)
            self.assertIs(c.remote_system, True)
        c.call('zzgui.mark', n=1)           # an event: the next bundle comes at once, with the switch off
        wait_for(self, c, lambda: any(k == 'client_state' and f['why'] == 'remote_system' for k, f in events))
        self.assertIs(c.remote_system, False)
        self.assertIs([f for k, f in events if f.get('why') == 'remote_system'][-1]['remote_system'], False)

    def test_close_logs_out(self):
        c, events, _ = self.logged_in()
        self.assertEqual(len(self.listener.api.store.logins()), 1)
        c.close()
        self.assertEqual(self.listener.api.store.logins(), [])
        self.assertEqual(c.state, 'closed')
        self.assertEqual(events[-1][1]['state'], 'closed')


class TestWays(Base):
    def test_query_snapshot_and_versions(self):
        c, _, _ = self.logged_in()
        self.assertIsInstance(c.query('channels'), (list, tuple, dict))
        self.assertIn('channels', c.snapshot_versions(['channels', 'zz_unknown']))
        self.assertNotIn('zz_unknown', c.snapshot_versions(['channels', 'zz_unknown']))
        with self.assertRaises(ValueError):
            c.snapshot_versions('channels')
        with self.assertRaises(ValueError):
            c.snapshot_versions(['x'] * 65)

    def test_call_and_its_job_done(self):
        c, events, _ = self.logged_in()
        job = c.call('zzgui.mark', n=7)
        self.assertGreater(job, 0)
        wait_for(self, c, lambda: any(k == 'job_done' and f.get('id') == job for k, f in events))
        self.assertEqual(self.ran, [7])

    def test_refused_command_raises(self):
        from core.ui_port.commands import CommandRefused
        c, _, _ = self.logged_in()
        with self.assertRaises(CommandRefused):
            c.call('core.quit')
        self.assertEqual(c.state, 'connected')

    def test_query_async_and_call_async(self):
        c, _, _ = self.logged_in()
        got = []
        self.assertGreater(c.query_async('channels', {}, lambda *a: got.append(('q',) + a), owner='w1'), 0)
        self.assertGreater(c.call_async('zzgui.mark', {'n': 3}, lambda *a: got.append(('c',) + a)), 0)
        wait_for(self, c, lambda: len(got) == 2)
        self.assertEqual(sorted((g[0], g[1]) for g in got), [('c', True), ('q', True)])
        self.assertEqual(self.ran, [3])

    def test_unknown_names_refused_without_a_round_trip(self):
        """ a command outside the list: 0, never sent. A query outside the list (P176, KOORDINATION>WEB-66): the
        core is asked once per login and its reason kept - the second ask is answered here, not sent """
        c, _, _ = self.logged_in()
        self.assertEqual(c.call_async('zz.no_such_command', {}, lambda *a: None), 0)
        sent = []
        real = c._ctl_request
        c._ctl_request = lambda gen, way, body, **kw: sent.append(body.get('name')) or real(gen, way, body, **kw)
        for _ in range(2):
            got = []
            self.assertGreater(c.query_async('zz_no_such_query', {}, lambda *a: got.append(a)), 0)
            wait_for(self, c, lambda: got)
            self.assertFalse(got[0][0])
            self.assertIn('unknown query', got[0][1])
        self.assertEqual(sent, ['zz_no_such_query'])

    def test_step_up_refused_below_admin(self):
        c, _, _ = self.logged_in()
        got = []
        c.step_up_async(PW, lambda *a: got.append(a))
        wait_for(self, c, lambda: got)
        self.assertEqual(got[0], (False, nc.STEP_UP_FAILED, None))
        self.assertEqual(c.state, 'connected')          # a failed step-up never ends the login

    def test_step_up_admin(self):
        c, _, _ = self.logged_in(ADMIN)
        got = []
        c.step_up_async(PW, lambda *a: got.append(a))
        wait_for(self, c, lambda: got)
        self.assertEqual(got[0][:2], (True, ''))
        self.assertGreater(got[0][2], 0)


class TestLost(Base):
    def test_login_ended_by_the_station(self):
        c, events, _ = self.logged_in()
        store = self.listener.api.store
        store.end(store.logins()[0], 'password_changed')
        wait_for(self, c, lambda: c.state == 'lost')
        last = [f for k, f in events if k == 'client_state'][-1]
        self.assertEqual((last['state'], last['why']), ('lost', 'password_changed'))

    def test_the_ended_answer_names_only_why(self):
        """ SECURITY>WEB-50 KANN 2: never the call or the address """
        api = self.listener.api
        login, token, _ = api.store.new(CALL, 'operator', None, 'conn-z', LOCAL, 'fp', 0)
        api.store.end(login, 'password_changed')
        status, answer = api.request('events', token, {}, 'conn-z', LOCAL, {'seq': '0', 'wait': '1'})
        self.assertEqual((status, answer), (200, {'seq': 0, 'events': [], 'ended': 'password_changed'}))

    def test_control_connection_lost_ends_open_commands_as_unknown(self):
        c, events, _ = self.logged_in()
        got = []
        c._calls.new('call#x', lambda *a: got.append(a), None, float('inf'))     # a sent command, no end yet
        c._resume = ''          # TB-FG-2: without a resume secret the login is lost as before
        c._ctl.close()
        with self.assertRaises(ConnectionError):
            c.query('channels')
        wait_for(self, c, lambda: c.state == 'lost' and got)
        self.assertEqual(got[0][1], RESULT_UNKNOWN)
        last = [f for k, f in events if k == 'client_state'][-1]
        self.assertEqual((last['state'], last['why']), ('lost', 'connection_closed'))

    def test_event_connection_heals_without_password(self):
        c, events, _ = self.logged_in()
        login = self.listener.api.store.logins()[0]
        stream, cut = login.stream, threading.Event()
        long_poll = stream.wait

        def wait(seq, wait_s=None, still_bound=None):
            # TESTWACHE-114: cut only while a long poll sits in the station - its token check is behind it. Cut
            # from outside, a request still on the wire meets event_conn None: token_reuse, the login ends ('lost'
            # instead of 'events_lost'; ws under load). A real station lets the event connection go only when its
            # TCP connection closed - no request can come on it after that.
            if not cut.is_set():
                cut.set()
                c._ev.close()                   # the client side goes away ...
                login.event_conn = None         # ... and the station drops the event connection
            return long_poll(seq, wait_s, still_bound)
        stream.wait = wait
        self.addCleanup(vars(stream).pop, 'wait', None)
        c.call('zzgui.mark', n=8)               # an event: a long poll parked before the patch comes back at once
        wait_for(self, c, cut.is_set, timeout=10)
        wait_for(self, c, lambda: any(f.get('state') == 'events_lost' for k, f in events), timeout=10)
        wait_for(self, c, lambda: c.state == 'connected' and events[-1][1].get('why') == 'events', timeout=10)
        job = c.call('zzgui.mark', n=9)
        wait_for(self, c, lambda: any(k == 'job_done' and f.get('id') == job for k, f in events))

    def test_relogin_after_lost(self):
        c, events, _ = self.logged_in()
        c._resume = ''          # TB-FG-2: without a resume secret
        c._ctl.close()
        with self.assertRaises(ConnectionError):
            c.query('channels')
        got = []
        c.relogin_async(PW, lambda *a: got.append(a))
        wait_for(self, c, lambda: got and c.state == 'connected')
        self.assertTrue(got[0][0], got)
        self.assertEqual(events[-1][1]['why'], 'relogin')


@unittest.skipUnless(shutil.which('openssl'), 'openssl not here')
class TestPin(unittest.TestCase):
    """ SECURITY>KOORDINATION-448: the pin check lies wholly before the password - not one byte after the TLS
    handshake on CertUnknown / CertChanged, at login and at relogin """

    @classmethod
    def setUpClass(cls):
        cls.dir = tempfile.mkdtemp()
        cls.cert, cls.key = make_cert(cls.dir, 'a')
        cls.other, _ = make_cert(cls.dir, 'b')

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.dir)

    def setUp(self):
        self.srv = CaptureServer(self.cert, self.key)
        self.addCleanup(self.srv.stop)

    def login(self, pin):
        c = NetClient(LOCAL, self.srv.port, tls=True, pin=pin)
        self.addCleanup(c.close)
        got = []
        c.login_async(CALL, PW, lambda *a: got.append(a))
        end = time.monotonic() + 10
        while not got and time.monotonic() < end:
            c.poll()
            time.sleep(0.01)
        time.sleep(0.3)                     # whatever the client might still send would arrive now
        return c, got[0]

    def assert_nothing_sent(self):
        self.assertGreaterEqual(self.srv.handshakes, 1)     # the TLS handshake happened ...
        self.assertEqual(b''.join(self.srv.got), b'')       # ... and not one byte came after it
        self.assertNotIn(PW.encode(), b''.join(self.srv.got))

    def test_unknown_certificate(self):
        _, (ok, error, info) = self.login(None)
        self.assertFalse(ok)
        self.assertTrue(error.startswith('CertUnknown'), error)
        self.assertEqual(info['fingerprint'], pin_of(self.cert))
        self.assert_nothing_sent()

    def test_changed_certificate(self):
        _, (ok, error, info) = self.login(pin_of(self.other))
        self.assertFalse(ok)
        self.assertTrue(error.startswith('CertChanged'), error)
        self.assertEqual(info['fingerprint'], pin_of(self.cert))
        self.assert_nothing_sent()

    def test_right_pin_sends_the_request(self):
        _, (ok, error, _) = self.login(pin_of(self.cert))
        self.assertFalse(ok)                                # the capture server never answers
        self.assertIn(b'POST /gui/v1/login', b''.join(self.srv.got))

    def test_relogin_checks_the_pin_first(self):
        c = NetClient(LOCAL, self.srv.port, tls=True, pin=pin_of(self.other))
        self.addCleanup(c.close)
        c._call = CALL                      # as after a login that ended (state lost)
        got = []
        c.relogin_async(PW, lambda *a: got.append(a))
        end = time.monotonic() + 10
        while not got and time.monotonic() < end:
            c.poll()
            time.sleep(0.01)
        time.sleep(0.3)
        self.assertTrue(got[0][1].startswith('CertChanged'), got)
        self.assert_nothing_sent()


@unittest.skipUnless(shutil.which('openssl'), 'openssl not here')
class TestOverTls(Base):
    def setUp(self):
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d)
        self.cert, key = make_cert(d, 'c')
        self.extra = {'tls_cert': self.cert, 'tls_key': key}
        super().setUp()

    def test_login_with_the_pin(self):
        c = NetClient(LOCAL, self.port, tls=True, pin=pin_of(self.cert))
        self.addCleanup(c.close)
        got = []
        c.login_async(CALL, PW, lambda *a: got.append(a))
        wait_for(self, c, lambda: got and c.state == 'connected', timeout=10)
        self.assertTrue(got[0][0], got)
        self.assertEqual(got[0][2]['fingerprint'], pin_of(self.cert))
        self.assertIsInstance(c.query('channels'), (list, tuple, dict))


if __name__ == '__main__':
    unittest.main()
