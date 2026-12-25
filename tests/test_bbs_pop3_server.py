"""POP3 server over a real socket on 127.0.0.1:10093+n with Python's poplib (KOORDINATION>BBS-126, bbs_pop3.md
2, 5, 6.11, 10 nos. 45-49). Own tests of DEV-BBS. Invented calls; the TLS certificate is made in the test."""
import os
import poplib
import shutil
import socket
import ssl
import subprocess
import tempfile
import time
import unittest

from bbs.mail_server import pop3_server as srv_mod
from bbs.mail_server.pop3_server import Pop3Server
from pop3_fakes import FakeDB, FakeSec, context, row

PORTS = range(500, 540)
PW = 'geheim-beispiel'


def start(ctx, **cfg):
    """ the server and its sessions share one cfg dict (as the manager builds them) """
    ctx.cfg.update(cfg)
    for n in PORTS:
        ctx.cfg.update({'on': True, 'bind': '127.0.0.1', 'port': 10093 + n})
        server = Pop3Server(ctx.cfg, ctx)
        ok, reason = server.start()
        if ok:
            return server, 10093 + n
        assert reason == 'bind_failed', reason
    raise AssertionError('no free test port')


def make_cert(folder):
    cert, key = os.path.join(folder, 'c.pem'), os.path.join(folder, 'k.pem')
    subprocess.run(['openssl', 'req', '-x509', '-newkey', 'rsa:2048', '-nodes', '-days', '1', '-subj', '/CN=localhost',
                    '-keyout', key, '-out', cert], check=True, capture_output=True, timeout=60)
    os.chmod(key, 0o600)
    return cert, key


class Base(unittest.TestCase):
    def setUp(self):
        self.db = FakeDB([row(1, '4711_MD2BBS'), row(2, '4712_MD2BBS', msg=b'.\nzwei\n')])
        self.sec = FakeSec()
        self.ctx = context(db=self.db, sec=self.sec)

    def serve(self, **cfg):
        if 'tls_cert' in cfg:                       # the TLS context is the context's (built from its cfg)
            self.ctx = context(db=self.db, sec=self.sec, cfg=cfg)
        self.server, self.port = start(self.ctx, **cfg)
        self.addCleanup(self.server.stop)
        return self.server

    def client(self):
        pop = poplib.POP3('127.0.0.1', self.port, timeout=5)
        self.addCleanup(self._quiet_close, pop)
        return pop

    @staticmethod
    def _quiet_close(pop):
        try:
            pop.close()
        except OSError:
            pass    # already closed by the server

    def wait_for(self, check, timeout=3.0):
        end = time.time() + timeout
        while time.time() < end:
            if check():
                return True
            time.sleep(0.02)
        return check()


class TestPoplib(Base):
    def test_session(self):
        self.serve()
        self.assertEqual(self.sec.kinds('register'), [('register', ('127.0.0.1', self.port))])
        pop = self.client()
        self.assertEqual(pop.getwelcome(), b'+OK PoPT POP3 ready')
        self.assertIn('UIDL', pop.capa())
        pop.user('MD1XYZ')
        t0 = time.time()
        self.assertEqual(pop.pass_(PW), b'+OK 2 messages')
        self.assertGreaterEqual(time.time() - t0, 0.9)             # fixed 1 s delay
        count, size = pop.stat()
        self.assertEqual(count, 2)
        self.assertEqual(pop.uidl()[1], [b'1 4711_MD2BBS', b'2 4712_MD2BBS'])
        _resp, lines, octets = pop.retr(2)
        self.assertIn(b'.', lines)                                  # dot-stuffing undone by poplib
        self.assertEqual(self.db.new[2], 0)
        pop.dele(1)
        self.assertTrue(pop.quit().startswith(b'+OK 1 deleted'))
        self.assertEqual(self.db.flags[1], 'DL')
        self.assertEqual(self.db.flags[2], 'IN')
        self.assertTrue(self.wait_for(lambda: self.ctx.locks.calls() == []))

    def test_wrong_password(self):
        self.serve()
        pop = self.client()
        pop.user('MD1XYZ')
        with self.assertRaises(poplib.error_proto) as cm:
            pop.pass_('falsch-beispiel')
        self.assertIn(b'[AUTH] login failed', cm.exception.args[0])

    def test_lost_connection_no_update(self):
        self.serve()
        pop = self.client()
        pop.user('MD1XYZ')
        pop.pass_(PW)
        pop.dele(1)
        pop.sock.shutdown(socket.SHUT_RDWR)        # poplib's file keeps the socket open: shut it down
        pop.sock.close()
        self.assertTrue(self.wait_for(lambda: self.ctx.locks.calls() == []))
        self.assertEqual(self.db.updates, [])
        self.assertEqual(self.db.flags[1], 'IN')

    def test_long_lines(self):
        self.serve()
        sock = socket.create_connection(('127.0.0.1', self.port), timeout=3)
        self.addCleanup(sock.close)
        sock.recv(100)
        sock.sendall(b'X' * 300 + b'\r\n')
        self.assertIn(b'line too long', sock.recv(100))
        sock.sendall(b'X' * 300 + b'\r\n' + b'Y' * 300 + b'\r\n')
        data = b''
        while True:
            chunk = sock.recv(200)
            if not chunk:
                break
            data += chunk
        self.assertIn(b'line too long', data)       # third one in a row closes

    def test_connection_limits(self):
        self.serve(max_conn_ip=2)
        a, b = self.client(), self.client()
        self.assertTrue(a.getwelcome().startswith(b'+OK'))
        sock = socket.create_connection(('127.0.0.1', self.port), timeout=3)
        self.addCleanup(sock.close)
        self.assertEqual(sock.recv(100), b'-ERR [SYS/TEMP] too many connections\r\n')
        self.assertEqual(self.server.counts['busy'], 1)
        b.quit()

    def test_idle_timeout(self):
        self.serve(idle_auth=60)
        self.ctx.cfg['idle_auth'] = 0.3              # shortened for the test (the sessions read it live)
        pop = self.client()
        self.assertTrue(self.wait_for(lambda: self.server.status()['clients'] == 0, 3))
        self.assertEqual(self.sec.kinds('report')[-1][2:], ('tcp_connect', {'reason': 'no_login'}))
        del pop

    def test_admit_refused(self):
        self.sec.admit = lambda ip: False
        self.serve()
        sock = socket.create_connection(('127.0.0.1', self.port), timeout=3)
        self.addCleanup(sock.close)
        self.assertEqual(sock.recv(100), b'')        # closed before the greeting

    def test_foreign_first_line(self):
        self.sec.check_first = lambda ip, line: not line.startswith(b'GET ')
        self.serve()
        sock = socket.create_connection(('127.0.0.1', self.port), timeout=3)
        self.addCleanup(sock.close)
        sock.recv(100)
        sock.sendall(b'GET / HTTP/1.0\r\n')
        self.assertEqual(sock.recv(100), b'')

    def test_ban_during_session(self):
        self.serve()
        pop = self.client()
        self.sec.allowed_rx = lambda ip: False
        with self.assertRaises((poplib.error_proto, OSError, EOFError)):
            pop.noop()

    def test_shutdown_without_update(self):
        server = self.serve()
        pop = self.client()
        pop.user('MD1XYZ')
        pop.pass_(PW)
        pop.dele(1)
        server.stop()
        self.assertEqual(pop.file.readline(), b'-ERR [SYS/TEMP] server shutting down\r\n')
        self.assertEqual(self.db.updates, [])
        self.assertEqual(self.sec.kinds('unregister'), [('unregister',)])

    def test_revoke(self):
        server = self.serve()
        pop = self.client()
        pop.user('MD1XYZ')
        pop.pass_(PW)
        pop.dele(1)
        self.assertEqual(server.revoke('md1xyz-3'), 1)
        self.assertEqual(pop.file.readline(), b'-ERR [AUTH] access revoked\r\n')
        self.assertTrue(self.wait_for(lambda: self.ctx.locks.calls() == []))
        self.assertEqual(self.db.updates, [])

    def test_recheck_revokes(self):
        server = self.serve()
        pop = self.client()
        pop.user('MD1XYZ')
        pop.pass_(PW)
        self.ctx.auth.allowed = False
        for conn in list(server._conns):
            conn._checked = 0                        # the 30 s backstop is due now
        self.assertEqual(pop.file.readline(), b'-ERR [AUTH] access revoked\r\n')

    def test_drain_keeps_sessions(self):
        server = self.serve()
        pop = self.client()
        pop.user('MD1XYZ')
        pop.pass_(PW)
        self.assertTrue(server.drain())
        with self.assertRaises(OSError):
            socket.create_connection(('127.0.0.1', self.port), timeout=1).close()
        self.assertEqual(pop.stat()[0], 2)          # the running session goes on
        pop.quit()
        self.assertTrue(self.wait_for(lambda: not server.running))

    def test_not_started(self):
        self.assertEqual(Pop3Server({'on': False}, self.ctx).start(), (False, 'off'))
        self.assertEqual(Pop3Server({'on': True, 'port': 0}, self.ctx).start(), (False, 'no_port'))


@unittest.skipUnless(shutil.which('openssl'), 'openssl needed for the test certificate')
class TestStls(Base):
    def setUp(self):
        super().setUp()
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.cert, self.key = make_cert(self.tmp)

    def tls_client(self):
        pop = self.client()
        ctx = ssl.create_default_context()
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
        return pop, ctx

    def test_stls_login(self):
        self.serve(tls_cert=self.cert, tls_key=self.key)
        pop, ctx = self.tls_client()
        self.assertIn('STLS', pop.capa())
        pop.stls(ctx)
        self.assertNotIn('STLS', pop.capa())
        pop.user('MD1XYZ')
        self.assertEqual(pop.pass_(PW), b'+OK 2 messages')
        self.assertEqual(pop.stat()[0], 2)
        pop.quit()

    def test_injection_dropped(self):
        self.serve(tls_cert=self.cert, tls_key=self.key)
        sock = socket.create_connection(('127.0.0.1', self.port), timeout=3)
        self.addCleanup(sock.close)
        sock.recv(100)
        sock.sendall(b'STLS\r\nUSER MD1XYZ\r\n')         # USER pipelined behind STLS
        self.assertTrue(sock.recv(100).startswith(b'+OK'))
        ctx = ssl.create_default_context()
        ctx.check_hostname, ctx.verify_mode = False, ssl.CERT_NONE
        tls = ctx.wrap_socket(sock)
        tls.sendall(b'PASS ' + PW.encode() + b'\r\n')
        self.assertEqual(tls.recv(100), b'-ERR USER first\r\n')     # the USER before the handshake is gone

    def test_key_mode(self):
        os.chmod(self.key, 0o644)
        if os.name != 'posix':
            self.skipTest('file modes')
        self.assertEqual(srv_mod.tls_problem(self.cert, self.key), 'tls_key_mode')
        server = self.serve(tls_cert=self.cert, tls_key=self.key)
        self.assertFalse(server.status()['tls'])
        pop = self.client()
        self.assertNotIn('STLS', pop.capa())
        with self.assertRaises(poplib.error_proto):
            pop._shortcmd('STLS')


if __name__ == '__main__':
    unittest.main()
