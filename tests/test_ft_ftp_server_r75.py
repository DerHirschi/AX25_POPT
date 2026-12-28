"""PRIO 145 (doc/protokolle/ftp_ipoax25.md §2, §7): the FTP server with real sockets on 127.0.0.1 and the
standard library's ftplib as the client. The NET/ROM IP is not there: a false SecondListener binds on
127.0.0.1 (as kernel.ip), a false DataListener stands for DEV-Core's data ports, peer_allowed is patched."""
import ftplib
import io
import logging
import os
import shutil
import socket
import tempfile
import time
import unittest
from unittest import mock

from ax25.ax25_ft.ftp import ftp_auth, ftp_server
from ax25.ax25_ft.ftp.ftp_limits import Budget
from core.routing.ip import ip_servers

SECRET = bytes(range(1, 21))
HOST = '127.0.0.1'


def free_port() -> int:
    s = socket.socket()
    s.bind((HOST, 0))
    port = s.getsockname()[1]
    s.close()
    return port


def free_ports(n: int) -> list:
    """ n distinct free ports: all are held at the same time, so the kernel cannot hand out
    one of them twice (single free_port() calls did, under load: the control port was one of
    the PASV ports and the "no listener" check met our own control listener) """
    socks = []
    try:
        for _ in range(n):
            s = socket.socket()
            socks.append(s)
            s.bind((HOST, 0))
        return [s.getsockname()[1] for s in socks]
    finally:
        for s in socks:
            s.close()


class FakeListener:
    """ the SecondListener of the helper: binds at once on HOST """
    port = 0

    def __init__(self, name, open_fn, close_fn):
        self.name, self._open, self._close, self.handle = name, open_fn, close_fn, None

    def start(self):
        self.handle = self._open(HOST, self.port)
        return 'listening'

    def stop(self, forget=False):
        if self.handle is not None:
            handle, self.handle = self.handle, None
            self._close(handle)

    def snapshot(self):
        return dict(name=self.name, state='listening' if self.handle else 'off', port=self.port)


class FakeData(FakeListener):
    def __init__(self, owner, port, open_fn, close_fn):
        super().__init__(owner, open_fn, close_fn)
        self.port = port


class FakeSecurity:
    def __init__(self):
        self.audits, self.notices, self.banned = [], [], set()

    def audit(self, service, action, **kw):
        self.audits.append((service, action, kw))

    def notice(self, service, kind, **kw):
        self.notices.append((service, kind))

    def is_banned(self, ip):
        return ip in self.banned

    def register_service(self, service, proto='', port_id=-1, local=None, state=''):
        self.services = getattr(self, 'services', {})
        self.services[(service, port_id)] = tuple(local or ())

    def unregister_service(self, service, port_id=-1):
        getattr(self, 'services', {}).pop((service, port_id), None)

    def report(self, service, ip, kind, **kw):
        self.reports = getattr(self, 'reports', [])
        self.reports.append((service, ip, kind, kw))


class Clock:
    def __init__(self):
        self.t = time.time()

    def __call__(self):
        return self.t


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix='popt_ftp_srv_')
        self.share = os.path.join(self.tmp, 'share')
        self.upl = os.path.join(self.tmp, 'upl')
        os.makedirs(os.path.join(self.share, 'docs'))
        self.data = os.urandom(20000)
        with open(os.path.join(self.share, 'big.bin'), 'wb') as fh:
            fh.write(self.data)
        self.port, *self.pasv = free_ports(3)
        self.cfg = dict(share_enabled=True, share_upload_enabled=True, share_private_enabled=False,
                        ftp_anon_enabled=True, share_max_file_kb=1024, share_gets_per_hour=10, ftp_idle_s=300,
                        ftp_pasv_ports=self.pasv, ftp_call_kb_per_hour=256, ftp_anon_kb_per_hour=64,
                        ftp_total_kb_per_hour=512, ftp_call_up_kb_per_hour=128, share_upload_max_file_kb=64, share_upload_call_kb=128,
                        share_upload_total_kb=1024, rx_min_free_mb=0)
        self.reports = []
        self.allowed = {HOST}
        patches = [mock.patch.object(ip_servers, 'peer_allowed', lambda ip: ip in self.allowed),
                   mock.patch.object(ip_servers, 'report', lambda *a, **k: self.reports.append((a, k))),
                   mock.patch('ax25.ax25_ft.share_upload.notify_waiting', lambda *a: None),
                   mock.patch('ax25.ax25_ft.ft_rx_guard.load_ft_cfg', lambda: dict(self.cfg))]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        self.clock = Clock()
        self.auth = ftp_auth.CodeAuth(secret_of={'MD1ABC': SECRET}.get, refused=lambda c: False, clock=self.clock,
                                      steps_file=os.path.join(self.tmp, 'steps.json'))
        self.clock.t += 120
        self.sec = FakeSecurity()
        FakeListener.port = self.port
        self.server = ftp_server.FtpServer(auth=self.auth, listener_cls=self.listener_cls(),
                                           data_listener_cls=self.data_cls(), cfg_fn=lambda: dict(self.cfg),
                                           share_root=self.share, upload_root=self.upl,
                                           private_root=os.path.join(self.tmp, 'priv'), security=self.sec)
        self.server.start()
        self.addCleanup(self.server.stop)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def data_cls(self):
        return FakeData

    def listener_cls(self):
        return FakeListener

    def client(self) -> ftplib.FTP:
        ftp = ftplib.FTP()
        ftp.connect(HOST, self.port, timeout=10)
        self.addCleanup(self._quit, ftp)
        return ftp

    @staticmethod
    def _quit(ftp):
        try:
            ftp.close()
        except OSError:
            pass

    def quit_and_wait(self, ftp, wait=5.0):
        """ QUIT, then wait until the session thread gave the sender's place in the gate back.
        The 221 reply goes out before the thread leaves the gate (one session per sender), so a
        second client right after QUIT may still get 421. """
        ftp.quit()
        gate = self.server._gate
        end = time.monotonic() + wait
        while gate is not None and gate._open.get(HOST) and time.monotonic() < end:
            time.sleep(0.02)
        self.assertFalse(gate is not None and gate._open.get(HOST), 'the session left the gate')

    def code(self):
        return ftp_auth.hotp(SECRET, ftp_auth.step_of(self.clock.t))

    def login(self, ftp):
        ftp.login('MD1ABC', self.code())

    def actions(self):
        return [a[1] for a in self.sec.audits]


class TestFlow(Base):
    def test_greeting(self):
        ftp = self.client()
        self.assertIn('one-time code', ftp.getwelcome())

    def test_login_list_retr(self):
        ftp = self.client()
        self.login(ftp)
        names = ftp.nlst()
        self.assertEqual(sorted(names), ['UPLOAD', 'big.bin', 'docs'])
        buf = io.BytesIO()
        ftp.retrbinary('RETR big.bin', buf.write)
        self.assertEqual(buf.getvalue(), self.data)
        self.assertIn('retr', self.actions())
        self.assertEqual(self.server.budget.used('MD1ABC'), len(self.data))

    def test_resume_with_rest(self):
        ftp = self.client()
        self.login(ftp)
        buf = io.BytesIO()
        ftp.retrbinary('RETR big.bin', buf.write, rest=15000)
        self.assertEqual(buf.getvalue(), self.data[15000:])

    def test_bigger_than_the_budget_in_two_hours(self):
        """ PLAN-PROTOKOLL S4: 426 at the budget, the next hour REST goes on; together the whole file """
        mono = Clock()
        self.server.budget = Budget(mono)
        self.server.auth = self.auth
        self.cfg['ftp_call_kb_per_hour'] = 10
        ftp = self.client()
        self.login(ftp)
        first = io.BytesIO()
        with self.assertRaises(ftplib.error_temp) as cm:
            ftp.retrbinary('RETR big.bin', first.write)
        self.assertIn('REST 10240', str(cm.exception))
        self.assertEqual(first.getvalue(), self.data[:10240])
        mono.t += 3601
        rest = io.BytesIO()
        ftp.retrbinary('RETR big.bin', rest.write, rest=10240)
        self.assertEqual(first.getvalue() + rest.getvalue(), self.data)

    def test_state_has_the_clock(self):
        """ M4: the status shows the server time in UTC and, where known, whether the clock is synchronised """
        st = self.server.state()
        self.assertTrue(st['utc'].endswith(' UTC'))
        self.assertIn(st['clock_synced'], (True, False, None))
        with mock.patch.object(ftp_server.os.path, 'exists', return_value=False), \
                mock.patch.object(ftp_server.subprocess, 'run', side_effect=OSError('none')):
            ftp_server._CLOCK['t'] = -1e9
            self.assertIsNone(ftp_server.clock_synced())
        ftp_server._CLOCK['t'] = -1e9

    def test_long_transfer_is_no_idle_time(self):
        """ PLAN-PROTOKOLL S5: a transfer longer than the idle time; the session answers afterwards """
        self.server._idle_s = lambda: 2
        slow = ftp_server._aborted

        def aborted(conn):
            time.sleep(0.6)             # 5 blocks: about 3 s, longer than the idle time
            return slow(conn)
        p = mock.patch.object(ftp_server, '_aborted', aborted)
        p.start()
        self.addCleanup(p.stop)
        ftp = self.client()
        self.login(ftp)
        buf = io.BytesIO()
        ftp.retrbinary('RETR big.bin', buf.write)
        self.assertEqual(len(buf.getvalue()), len(self.data))
        time.sleep(1.4)                 # a quiet control connection: the idle check runs (every second)
        self.assertTrue(ftp.voidcmd('NOOP').startswith('200'))

    def test_challenge_login_over_the_socket(self):
        """ F2: the PoPT client's way; no code is typed, nothing heard can be used again """
        ftp = self.client()
        line = ftp.sendcmd('USER MD1ABC')
        nonce = ftp_auth.h1_nonce_of(line)
        answer = ftp_auth.h1_answer(SECRET, nonce, 'MD1ABC', HOST)     # the address the client reached
        self.assertTrue(ftp.sendcmd('PASS ' + answer).startswith('230'))
        self.quit_and_wait(ftp)                     # the gate: one session per sender
        ftp2 = self.client()
        ftp2.sendcmd('USER MD1ABC')
        with self.assertRaises(ftplib.error_perm):
            ftp2.sendcmd('PASS ' + answer)          # a heard answer: the nonce is another one

    def test_pass_text_never_in_a_log(self):
        """ RECHTE>FILETRANSFER-2 (4): a PASS that is no code (a password typed by mistake) is never logged """
        records = []

        class Keep(logging.Handler):
            def emit(self, record):
                records.append(record.getMessage())
        keep = Keep(logging.DEBUG)
        loggers = [logging.getLogger(), logging.getLogger(ftp_server.logger.name)]
        for lg in loggers:
            lg.addHandler(keep)
            self.addCleanup(lg.removeHandler, keep)
        ftp = self.client()
        for secret in ('MeinGeheimesPasswort1', '987654321', 'H1:' + '9' * 32, ''):
            with self.assertRaises(ftplib.error_perm):
                ftp.login('MD1ABC', secret)
        time.sleep(0.2)
        text = repr(records) + repr(self.sec.audits) + repr(self.reports)
        self.assertNotIn('MeinGeheimesPasswort1', text)
        self.assertNotIn('987654321', text)
        self.assertNotIn('9' * 32, text)

    def test_mlsd(self):
        ftp = self.client()
        self.login(ftp)
        facts = dict(ftp.mlsd())
        self.assertEqual(facts['big.bin']['size'], str(len(self.data)))
        self.assertEqual(facts['docs']['type'], 'dir')

    def test_wrong_code(self):
        ftp = self.client()
        with self.assertRaises(ftplib.error_perm) as cm:
            ftp.login('MD1ABC', '000000' if self.code() != '000000' else '111111')
        self.assertTrue(str(cm.exception).startswith('530'))
        self.assertTrue(any(a[0][2] == 'login_fail' for a in self.reports))

    def test_used_code_refused_and_noticed(self):
        code = self.code()
        ftp = self.client()
        ftp.login('MD1ABC', code)
        self.quit_and_wait(ftp)
        ftp2 = self.client()
        with self.assertRaises(ftplib.error_perm):
            ftp2.login('MD1ABC', code)
        self.assertEqual(self.sec.notices, [('ftp', 'code_reuse')])

    def test_anonymous(self):
        ftp = self.client()
        ftp.login('anonymous', 'me@example.org')
        self.assertEqual(sorted(ftp.nlst()), ['big.bin', 'docs'])
        with self.assertRaises(ftplib.error_perm):
            ftp.storbinary('STOR /UPLOAD/x.bin', io.BytesIO(b'x'))
        self.assertNotIn('me@example.org', repr(self.sec.audits) + repr(self.reports))

    def test_upload_and_dele(self):
        ftp = self.client()
        self.login(ftp)
        payload = os.urandom(5000)
        reply = ftp.storbinary('STOR /UPLOAD/new.bin', io.BytesIO(payload))
        self.assertIn('/UPLOAD/', reply)
        stored = os.path.join(self.upl, 'MD1ABC', 'new.bin')
        with open(stored, 'rb') as fh:
            self.assertEqual(fh.read(), payload)
        self.assertEqual([n for n in os.listdir(os.path.dirname(stored)) if n.endswith('part')], [])
        self.assertIn('new.bin', ftp.nlst('/UPLOAD'))
        self.assertTrue(ftp.delete('/UPLOAD/new.bin').startswith('250'))
        self.assertFalse(os.path.exists(stored))

    def test_upload_over_the_limit_leaves_nothing(self):
        ftp = self.client()
        self.login(ftp)
        with self.assertRaises(ftplib.Error):
            ftp.storbinary('STOR /UPLOAD/huge.bin', io.BytesIO(os.urandom(80 * 1024)))
        folder = os.path.join(self.upl, 'MD1ABC')
        self.assertEqual(os.listdir(folder) if os.path.isdir(folder) else [], [])

    def test_port_refused(self):
        ftp = self.client()
        self.login(ftp)
        ftp.set_pasv(False)
        with self.assertRaises(ftplib.error_perm) as cm:
            ftp.nlst()
        self.assertTrue(str(cm.exception).startswith('502'))

    def test_bad_utf8_and_long_line(self):
        ftp = self.client()
        ftp.sock.sendall(b'NOOP \xff\xfe\r\n')
        self.assertTrue(ftp.getline().startswith('501'))
        ftp.sock.sendall(b'NOOP ' + b'x' * 600 + b'\r\n')
        self.assertTrue(ftp.getline().startswith('500'))
        self.assertTrue(ftp.voidcmd('NOOP').startswith('200'), 'the session goes on')


class TestAdmission(Base):
    def test_sender_out_of_the_nets_gets_no_byte(self):
        self.allowed = set()
        s = socket.create_connection((HOST, self.port), timeout=5)
        self.addCleanup(s.close)
        self.assertEqual(s.recv(100), b'')
        self.assertTrue(any(a[0][2] == 'not_whitelisted' for a in self.reports))

    def test_banned_gets_no_byte(self):
        self.sec.banned.add(HOST)
        s = socket.create_connection((HOST, self.port), timeout=5)
        self.addCleanup(s.close)
        self.assertEqual(s.recv(100), b'')

    def test_one_session_per_sender(self):
        self.client()
        s = socket.create_connection((HOST, self.port), timeout=5)
        self.addCleanup(s.close)
        self.assertTrue(s.recv(200).startswith(b'421'))

    def test_session_ends_with_the_listener(self):
        ftp = self.client()
        self.server.stop()
        with self.assertRaises((EOFError, OSError, ftplib.Error)):
            ftp.voidcmd('NOOP')
            ftp.voidcmd('NOOP')


@unittest.skipUnless(hasattr(ip_servers, 'DataListener'), 'ip_servers.DataListener of DEV-Core not here')
class TestRealDataListener(Base):
    """ SECURITY>FILETRANSFER-32 SOLL 1 with the real SecondListener and DataListener: without a waiting EPSV no
        data port is in data_ports_listening() - the router lets nothing through """
    def setUp(self):
        ip_servers._reset_for_tests()
        ip_servers.set_provider(lambda: (dict(my_ip='192.0.2.1', my_bits=24, allowed_nets=[],
                                              kernel=dict(enabled=True, dev='popt0', ip=HOST, bits=32),
                                              servers={'ftp': {'on': True, 'port': self.port}}),
                                         dict(exists=True, operstate='unknown')))
        self.addCleanup(ip_servers.set_provider, None)
        self.addCleanup(ip_servers._reset_for_tests)
        super().setUp()

    def listener_cls(self):
        return ip_servers.SecondListener

    def data_cls(self):
        return ip_servers.DataListener

    def test_router_sees_a_data_port_only_while_lent(self):
        class S:
            peer_ip = HOST
            who = 'MD1ABC'
        self.assertIn(self.port, ip_servers.listening_ports())
        self.assertEqual(ip_servers.data_ports_listening(), frozenset())
        ip_servers.tick_all()
        self.assertEqual(ip_servers.data_ports_listening(), frozenset(), 'the tick opens nothing either')
        session = S()
        port, _r = self.server.passive(session)
        self.assertEqual(ip_servers.data_ports_listening(), frozenset({port}))
        c = socket.create_connection((HOST, port), timeout=5)
        self.addCleanup(c.close)
        conn = self.server.take_data(session, wait=3)
        self.assertIsNotNone(conn)
        conn.close()
        self.assertEqual(ip_servers.data_ports_listening(), frozenset())
        ip_servers.tick_all()
        self.assertEqual(ip_servers.data_ports_listening(), frozenset(), 'forgotten: no tick opens it again')
        port, _r = self.server.passive(session)
        self.server.expire_data(time.monotonic() + ftp_server.DATA_WAIT_S + 1)
        self.assertEqual(ip_servers.data_ports_listening(), frozenset(), 'nobody came: closed')

    def test_retr_over_the_real_listeners(self):
        ftp = self.client()
        self.login(ftp)
        got = bytearray()
        ftp.retrbinary('RETR big.bin', got.extend)
        self.assertEqual(bytes(got), self.data)
        self.assertEqual(ip_servers.data_ports_listening(), frozenset())


class TestDataPorts(Base):
    def test_foreign_address_on_the_data_port_closed(self):
        class S:
            peer_ip = '192.0.2.7'
            who = 'MD1ABC'
        session = S()
        port, _r = self.server.passive(session)
        self.assertIn(port, self.pasv)
        c = socket.create_connection((HOST, port), timeout=5)
        self.addCleanup(c.close)
        t0 = time.monotonic()
        self.assertIsNone(self.server.take_data(session, wait=5))
        self.assertLess(time.monotonic() - t0, 2.0, 'M2: stopped at once, not waiting on')
        self.assertTrue(session.data_refused)
        self.assertIn('data_foreign', self.actions())
        self.assertIn(('ftp', 'data_foreign'), self.sec.notices)

    def _refused(self, port) -> bool:
        try:
            socket.create_connection((HOST, port), timeout=2).close()
        except OSError:
            return True
        return False

    def test_queued_connection_dies_with_the_port(self):
        """ a connection nobody took is closed with the port; the next EPSV gets a fresh socket """
        class S:
            peer_ip = HOST
            who = 'MD1ABC'
        first, second = S(), S()
        port, _r = self.server.passive(first)
        stale = socket.create_connection((HOST, port), timeout=5)    # nobody takes it
        self.addCleanup(stale.close)
        time.sleep(0.2)
        self.server._release(first)
        self.assertTrue(self._refused(port), 'closed with the release')
        self.assertEqual(self.server.passive(second)[0], port)
        self.assertIsNone(self.server.take_data(second, wait=0.5), 'the stale one is not the data connection')

    def test_data_port_listens_only_while_lent(self):
        """ SECURITY>FILETRANSFER-32 SOLL 1: no standing pool - only a waiting EPSV / PASV opens a port """
        class S:
            peer_ip = HOST
            who = 'MD1ABC'
        for port in self.pasv:
            self.assertTrue(self._refused(port), f'{port}: no EPSV, no listener')
        self.assertFalse([dp for dp in self.server._data.values() if dp.listener is not None])
        session = S()
        port, _r = self.server.passive(session)
        self.assertFalse(self._refused(port))
        self.assertEqual([p for p in self.pasv if p != port and not self._refused(p)], [], 'only that one')
        self.server.expire_data(time.monotonic() + ftp_server.DATA_WAIT_S + 1)
        self.assertTrue(self._refused(port), 'nobody came within DATA_WAIT_S: closed')
        self.assertIsNone(self.server.take_data(session, wait=0.2))
        port, _r = self.server.passive(session)
        c = socket.create_connection((HOST, port), timeout=5)
        self.addCleanup(c.close)
        conn = self.server.take_data(session, wait=3)
        self.assertIsNotNone(conn)
        conn.close()
        self.assertTrue(self._refused(port), 'one connection per EPSV: closed after it')

    def test_own_address_taken(self):
        class S:
            peer_ip = HOST
            who = 'MD1ABC'
        session = S()
        port, _r = self.server.passive(session)
        c = socket.create_connection((HOST, port), timeout=5)
        self.addCleanup(c.close)
        conn = self.server.take_data(session, wait=3)
        self.assertIsNotNone(conn)
        conn.close()

    def test_a_port_is_kept_for_one_session(self):
        a, b, c = object(), object(), object()
        pa, _ = self.server.passive(a)
        pb, _ = self.server.passive(b)
        self.assertNotEqual(pa, pb)
        self.assertEqual(self.server.passive(c), (0, 'busy'))

    def test_data_ports_from_cfg(self):
        self.assertEqual(ftp_server.data_ports({}, 10093), [10094, 10095])
        self.assertEqual(ftp_server.data_ports({'ftp_pasv_ports': [10093, 10100, 10100, 0, 21, 'x']}, 10093), [10100])


class TestWithoutDataListener(Base):
    """ ip_servers without DataListener (DEV-Core not there yet): no data port, EPSV 425 - fail closed """

    def setUp(self):
        p = mock.patch.object(ip_servers, 'DataListener', None, create=True)
        p.start()
        self.addCleanup(p.stop)
        super().setUp()

    def data_cls(self):
        return None

    def test_no_data_port_epsv_425(self):
        ftp = self.client()
        self.login(ftp)
        with self.assertRaises(ftplib.error_temp) as cm:
            ftp.nlst()
        self.assertTrue(str(cm.exception).startswith('425'))


class TestAbort(unittest.TestCase):
    def test_abor_on_the_control_connection(self):
        a, b = socket.socketpair()
        self.addCleanup(a.close)
        self.addCleanup(b.close)
        self.assertFalse(ftp_server._aborted(a))
        b.sendall(b'\xff\xf4\xff\xf2ABOR\r\n')
        self.assertTrue(ftp_server._aborted(a))

    def test_gone_control_connection_aborts(self):
        a, b = socket.socketpair()
        self.addCleanup(a.close)
        b.close()
        self.assertTrue(ftp_server._aborted(a))


class TestPlainAudit(Base):
    def test_plain_on_gives_audit_and_notice_once(self):
        self.cfg['ftp_plain_enabled'] = True
        self.server.cfg()
        self.server.cfg()
        self.assertEqual([a[1] for a in self.sec.audits].count('plain_on'), 1)
        self.assertIn(('ftp', 'plain_on'), self.sec.notices)
        self.cfg['ftp_plain_enabled'] = False
        self.server.cfg()
        self.assertIn('plain_off', [a[1] for a in self.sec.audits])

    def test_clock_check(self):
        with self.assertLogs(ftp_server.logger.name, 'WARNING'):
            self.assertFalse(ftp_server.clock_check(0))         # 1970
        self.assertTrue(ftp_server.clock_check())


class TestLan(Base):
    """ F5: the home network way - its own listener on ftp_lan_bind/port, private sources only, the same login """

    def setUp(self):
        super().setUp()
        self.lan_port = next(p for p in iter(free_port, None) if p not in self.pasv)   # the PASV ports are not held
        self.cfg.update(ftp_lan_enabled=True, ftp_lan_bind=HOST, ftp_lan_port=self.lan_port)
        self.lan = ftp_server.FtpServer(auth=self.auth, cfg_fn=lambda: dict(self.cfg), share_root=self.share,
                                        upload_root=self.upl, private_root=os.path.join(self.tmp, 'priv'),
                                        security=self.sec, way=ftp_server.WAY_LAN, budget=self.server.budget)
        self.lan.start()
        self.addCleanup(self.lan.stop)

    def test_login_and_get_over_the_lan(self):
        ftp = ftplib.FTP()
        ftp.connect(HOST, self.lan_port, timeout=10)
        self.addCleanup(self._quit, ftp)
        self.login(ftp)
        buf = io.BytesIO()
        ftp.retrbinary('RETR big.bin', buf.write)
        self.assertEqual(buf.getvalue(), self.data)
        self.assertGreater(self.server.budget.used('MD1ABC'), 0, 'one budget for both ways')

    def test_switch_follows_the_config(self):
        self.assertEqual(self.lan.state()['listener']['state'], 'listening')
        self.cfg['ftp_lan_enabled'] = False
        self.lan.tick()
        self.assertEqual(self.lan.state()['listener']['state'], 'off')
        with self.assertRaises(OSError):
            socket.create_connection((HOST, self.lan_port), timeout=2).close()
        self.cfg['ftp_lan_enabled'] = True
        self.lan.tick()
        self.assertEqual(self.lan.state()['listener']['state'], 'listening')

    def test_public_source_refused(self):
        with mock.patch.object(ftp_server.ftp_lan, 'peer_ok', return_value=False):
            c = socket.create_connection((HOST, self.lan_port), timeout=5)
            self.addCleanup(c.close)
            c.settimeout(3)
            self.assertEqual(c.recv(100), b'', 'closed before any byte')

    def test_peer_ok_private_only(self):
        from ax25.ax25_ft.ftp import ftp_lan
        self.assertTrue(ftp_lan.peer_ok('10.0.0.7'))
        self.assertTrue(ftp_lan.peer_ok('127.0.0.1'))
        self.assertFalse(ftp_lan.peer_ok('192.0.2.7'))
        self.assertFalse(ftp_lan.peer_ok('garbage'))

    def test_target_rules(self):
        from ax25.ax25_ft.ftp import ftp_lan
        good = dict(ftp_lan_enabled=True, ftp_lan_bind='10.0.0.5', ftp_lan_port=10093)
        self.assertEqual(ftp_lan.lan_target(good), (('10.0.0.5', 10093), ''))
        for bad, why in ((dict(good, ftp_lan_enabled=False), 'switch_off'), (dict(good, ftp_lan_port=0), 'no_port'),
                         (dict(good, ftp_lan_port=21), 'no_port'), (dict(good, ftp_lan_bind='::1'), 'bad_bind'),
                         (dict(good, ftp_lan_bind='x'), 'bad_bind')):
            self.assertEqual(ftp_lan.lan_target(bad), (None, why))

    def test_both_ways_registered_with_security(self):
        self.assertEqual(self.sec.services[('ftp', ftp_server.LAN_PORT_ID)], (HOST, self.lan_port))
        self.assertEqual(self.sec.services[('ftp', -1)], (HOST, self.port))
        self.lan.stop()
        self.assertNotIn(('ftp', ftp_server.LAN_PORT_ID), self.sec.services)

    def test_lan_reports_via_lan(self):
        self.lan.login_failed('10.0.0.7', 'MD1ABC', 'code')
        self.assertEqual(self.sec.reports[-1][:3], ('ftp', '10.0.0.7', 'login_fail'))
        self.assertEqual(self.sec.reports[-1][3]['via'], 'lan')


class TestServiceState(unittest.TestCase):
    def test_one_node_with_the_ways(self):
        ftp_server._reset_for_tests()
        st = ftp_server.service_state()
        self.assertEqual(set(st['ways']), {'radio', 'lan'})
        self.assertEqual(st['ways']['lan']['state'], 'off')
        self.assertNotIn('addr', repr(st))


if __name__ == '__main__':
    unittest.main()
