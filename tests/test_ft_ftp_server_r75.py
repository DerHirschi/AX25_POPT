"""PRIO 145 (doc/protokolle/ftp_ipoax25.md §2, §7): the FTP server with real sockets on 127.0.0.1 and the
standard library's ftplib as the client. The NET/ROM IP is not there: a false SecondListener binds on
127.0.0.1 (as kernel.ip), a false DataListener stands for DEV-Core's data ports, peer_allowed is patched."""
import ftplib
import io
import os
import shutil
import socket
import tempfile
import time
import unittest
from unittest import mock

from ax25.ax25_ft.ftp import ftp_auth, ftp_server
from core.routing.ip import ip_servers

SECRET = bytes(range(1, 21))
HOST = '127.0.0.1'


def free_port() -> int:
    s = socket.socket()
    s.bind((HOST, 0))
    port = s.getsockname()[1]
    s.close()
    return port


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
        self.port = free_port()
        self.pasv = [free_port(), free_port()]
        self.cfg = dict(share_enabled=True, share_upload_enabled=True, share_private_enabled=False,
                        ftp_anon_enabled=True, share_max_file_kb=1024, share_gets_per_hour=10, ftp_idle_s=300,
                        ftp_pasv_ports=self.pasv, ftp_call_kb_per_hour=256, ftp_anon_kb_per_hour=64,
                        ftp_total_kb_per_hour=512, share_upload_max_file_kb=64, share_upload_call_kb=128,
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
        self.auth = ftp_auth.CodeAuth(secret_of={'MD1ABC': SECRET}.get, refused=lambda c: False, clock=self.clock)
        self.clock.t += 120
        self.sec = FakeSecurity()
        FakeListener.port = self.port
        self.server = ftp_server.FtpServer(auth=self.auth, listener_cls=FakeListener,
                                           data_listener_cls=self.data_cls(), cfg_fn=lambda: dict(self.cfg),
                                           share_root=self.share, upload_root=self.upl,
                                           private_root=os.path.join(self.tmp, 'priv'), security=self.sec)
        self.server.start()
        self.addCleanup(self.server.stop)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def data_cls(self):
        return FakeData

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
        ftp.quit()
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
        self.assertIsNone(self.server.take_data(session, wait=1.5))
        self.assertIn('data_foreign', self.actions())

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
        self.assertEqual(ftp_server.data_ports({'ftp_pasv_ports': [10093, 10100, 10100, 0, 'x']}, 10093), [10100])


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


if __name__ == '__main__':
    unittest.main()
