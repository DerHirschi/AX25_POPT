"""
POP3: rules decided after the first run against the server (KOORDINATION>TESTWACHE-69, findings L2-L4 of
DEV-Testwache/berichte/POP3_SERVERLAUF_b34e64072.md). Independent tests of DEV-Testwache on the spec harness
(tests/pop3_spec_fakes.py): Pop3Conn / Pop3Session without a socket on a fake clock, the real Pop3Server on
127.0.0.1 for the TLS handshake.

L2 (DEV-BBS builds): at most ONE scanner report per connection - decode_error bad_user / no_pass or
   tcp_connect no_login, whatever the client does (USER garbage, a valid USER, again garbage, no PASS, timeout).
L3 (DEV-BBS builds): a fixed overall deadline for AUTHORIZATION, counted from the connect, whatever the client
   sends (proposal 5 min): bbs.mail_server.pop3_conn.AUTH_MAX in seconds. At the deadline the session closes
   with one report (KOORDINATION>TESTWACHE-75, for every end: deadline, idle timeout, client gone): tcp_connect
   no_login if no USER came, decode_error no_pass if a USER came but no login succeeded (with or without PASS).
   L2 and L3 come together; until then (pop3_conn has no AUTH_MAX) both classes are skipped.
L4: the TLS handshake after STLS: a client that never starts it is closed (pop3_server TLS_HANDSHAKE_MAX), and
   the time after '+OK Begin TLS' is limited too (pop3_conn.TLS_WAIT_MAX; skipped until DEV-BBS names it).
"""
import contextlib
import importlib
import shutil
import socket
import tempfile
import time
import unittest
from unittest import mock

from tests import pop3_spec_fakes as F

SCANNER_REASONS = ('bad_user', 'no_pass', 'no_login')


def _conn_mod():
    return importlib.import_module(F.CONN_MOD) if F.SESSION_BUILT else None


def _auth_max():
    mod = _conn_mod()
    return getattr(mod, 'AUTH_MAX', None) if mod is not None else None


RULES_BUILT = F.SESSION_BUILT and F.module_built(F.CONN_MOD) and _auth_max() is not None
RULES_SKIP = 'POP3 rules L2/L3 not built yet (bbs.mail_server.pop3_conn.AUTH_MAX, KOORDINATION>TESTWACHE-69)'


class _ScannerCase(F.WorldCase):
    def scanner_reports(self) -> list:
        return [(r['kind'], r.get('reason')) for r in self.w.sec.reports
                if r.get('reason') in SCANNER_REASONS and r['kind'] in ('decode_error', 'tcp_connect')]


@unittest.skipUnless(RULES_BUILT, RULES_SKIP)
class OneReportPerConnectionTest(_ScannerCase):
    """ L2: at most one scanner report per connection """

    def test_garbage_then_valid_then_lost(self):
        h = self.w.session()
        h.cmd('USER MD1/XYZ')
        h.cmd('USER ' + F.USER)
        h.lost()
        self.assertEqual(self.scanner_reports(), [('decode_error', 'bad_user')])

    def test_alternating_user_lines(self):
        h = self.w.session()
        for _ in range(10):
            h.cmd('USER MD1/XYZ')
            h.cmd('USER ' + F.USER)
        h.lost()
        self.assertEqual(len(self.scanner_reports()), 1, self.scanner_reports())

    def test_valid_then_garbage_then_lost(self):
        h = self.w.session()
        h.cmd('USER ' + F.USER)
        h.cmd('USER MD1;XYZ')
        h.lost()
        self.assertEqual(len(self.scanner_reports()), 1, self.scanner_reports())

    def test_garbage_then_timeout(self):
        h = self.w.session()
        h.cmd('USER MD1/XYZ')
        h.tick(self.w.cfg['idle_auth'] + 5)
        self.assertTrue(h.closed)
        self.assertEqual(self.scanner_reports(), [('decode_error', 'bad_user')])

    def test_each_connection_counts(self):
        # counter-case: the limit is per connection, not per address
        for _ in range(3):
            h = self.w.session()
            h.cmd('USER MD1/XYZ')
            h.lost()
        self.assertEqual(self.scanner_reports(), [('decode_error', 'bad_user')] * 3)

    def test_login_fail_never_limited(self):
        # Security (a): the one-report limit is for scanner reports only - every wrong password is a login_fail
        h = self.w.session()
        h.cmd('USER MD1/XYZ')                               # a scanner report first
        for _ in range(2):
            h.cmd('USER ' + F.USER)
            h.cmd('PASS falsch-beispiel')
            h.tick(F.PASS_DELAY + 0.05)
        h.lost()
        self.assertEqual(len(self.w.sec.reports_of('login_fail', 'pop3')), 2, self.w.sec.reports)
        self.assertEqual(len(self.scanner_reports()), 1, self.scanner_reports())

    def test_login_is_no_scanner(self):
        self.mails(1)
        h = self.login()
        h.cmd('QUIT')
        self.assertEqual(self.scanner_reports(), [])


@unittest.skipUnless(RULES_BUILT, RULES_SKIP)
class AuthorizationDeadlineTest(_ScannerCase):
    """ L3: AUTHORIZATION ends AUTH_MAX seconds after the connect, also for a client that keeps sending """

    def setUp(self):
        super().setUp()
        self.auth_max = float(_auth_max())
        self.idle = float(self.w.cfg['idle_auth'])
        self.step = max(1.0, self.idle - 5.0)           # always inside the idle timeout

    def test_deadline_sane(self):
        self.assertGreaterEqual(self.auth_max, self.idle)
        self.assertLessEqual(self.auth_max, 600.0)

    def _busy(self, line, until):
        """ send line every step seconds until the session closes or `until` seconds passed; -> closing time """
        h = self.w.session()
        t = 0.0
        while not h.closed and t <= until:
            h.cmd(line)
            h.tick(self.step)
            t += self.step
        return h, t

    def test_user_every_minute_closed_at_deadline(self):
        # TESTWACHE-75: a USER came, no login - no_pass at the deadline too (as test_end_before_pass_reported)
        h, t = self._busy('USER ' + F.USER, self.auth_max + 3 * self.step)
        self.assertTrue(h.closed, 'still in AUTHORIZATION after AUTH_MAX')
        self.assertGreater(t, self.auth_max - self.step - 1)     # not much before the deadline either
        self.assertLessEqual(t, self.auth_max + self.step + 1)
        self.assertEqual(self.scanner_reports(), [('decode_error', 'no_pass')])

    def test_after_a_pass_deadline_is_no_pass(self):
        # ... and no_pass after a PASS (one wrong password, then the client keeps sending CAPA)
        h = self.w.session()
        h.cmd('USER ' + F.USER)
        h.cmd('PASS falsch-beispiel')
        h.tick(F.PASS_DELAY + 0.05)
        self.assertFalse(h.closed)
        t = F.PASS_DELAY
        while not h.closed and t <= self.auth_max + 3 * self.step:
            h.cmd('CAPA')
            h.tick(self.step)
            t += self.step
        self.assertTrue(h.closed)
        self.assertLessEqual(t, self.auth_max + self.step + 1)
        self.assertEqual(self.scanner_reports(), [('decode_error', 'no_pass')])

    def test_capa_every_minute_is_no_login(self):
        h, t = self._busy('CAPA', self.auth_max + 3 * self.step)
        self.assertTrue(h.closed)
        self.assertLessEqual(t, self.auth_max + self.step + 1)
        self.assertEqual(self.scanner_reports(), [('tcp_connect', 'no_login')])

    def test_stls_does_not_restart_deadline(self):
        # Security (b): the deadline runs from the connect; STLS + handshake late in it do not restart it
        files = F.make_tls_files(self.w.tmpdir()) if F.tls_tool_available() else None
        if files is None:
            self.skipTest('no test certificate')
        self.w.cfg['tls_cert'], self.w.cfg['tls_key'] = files
        h = self.w.session(ip=F.FOREIGN_IP)
        t = 0.0
        while t < self.auth_max - 2 * self.step:            # busy until shortly before the deadline
            h.cmd('CAPA')
            h.tick(self.step)
            t += self.step
        self.assertFalse(h.closed)
        self.assertTrue(h.cmd('STLS')[0].startswith(b'+OK'))
        h.tls_done()
        while not h.closed and t <= self.auth_max + 3 * self.step:
            h.cmd('CAPA')
            h.tick(self.step)
            t += self.step
        self.assertTrue(h.closed, 'STLS restarted the AUTHORIZATION deadline')
        self.assertLessEqual(t, self.auth_max + self.step + 1)
        self.assertEqual(self.scanner_reports(), [('tcp_connect', 'no_login')])     # (c) exactly one

    def test_transaction_not_cut(self):
        # counter-case: the deadline is for AUTHORIZATION only; a logged-in session lives on (idle_trans)
        self.mails(1)
        h = self.login()
        t = 0.0
        while t <= self.auth_max + 3 * self.step:
            h.cmd('NOOP')
            h.tick(self.step)
            t += self.step
        self.assertFalse(h.closed)
        self.assertEqual(self.scanner_reports(), [])


class _TlsCase(F.WorldCase):
    def setUp(self):
        super().setUp()
        if not F.tls_tool_available():
            self.skipTest('no openssl / cryptography for a test certificate')
        files = F.make_tls_files(self.w.tmpdir())
        if files is None:
            self.skipTest('test certificate could not be made')
        self.w.cfg['tls_cert'], self.w.cfg['tls_key'] = files


def _tls_wait_max():
    mod = _conn_mod()
    return getattr(mod, 'TLS_WAIT_MAX', None) if mod is not None else None


TLS_WAIT_BUILT = F.SESSION_BUILT and _tls_wait_max() is not None


# red on b026f7659 (Pop3Conn.tick returns before every limit while tls_wait, finding L4b): runs once DEV-BBS
# names the limit pop3_conn.TLS_WAIT_MAX (seconds after '+OK Begin TLS' until the handshake must be done)
@unittest.skipUnless(TLS_WAIT_BUILT, 'POP3 L4b not built yet (bbs.mail_server.pop3_conn.TLS_WAIT_MAX)')
class BeforeHandshakeTest(_TlsCase):
    """ L4: after '+OK Begin TLS' the connection waits for the handshake; it does not wait for ever """

    def _stls(self):
        h = self.w.session(ip=F.FOREIGN_IP)
        reply = h.cmd('STLS')
        self.assertTrue(reply and reply[0].startswith(b'+OK'), reply)
        self.assertEqual(h.tls_requests, 1)
        return h

    def test_limit_sane(self):
        self.assertLessEqual(float(_tls_wait_max()), float(getattr(_conn_mod(), 'SESSION_MAX', 7200.0)))

    def test_handshake_never_done(self):
        # TESTWACHE-76: only TLS_WAIT_MAX may end it - idle_auth and AUTH_MAX lie far beyond (before, idle_auth
        # 60 s closed the connection first and the test stayed green without TLS_WAIT_MAX)
        wait = float(_tls_wait_max())
        self.w.cfg['idle_auth'] = wait * 10 + 3600
        with mock.patch.object(_conn_mod(), 'AUTH_MAX', wait * 10 + 7200):
            h = self._stls()
            h.tick(wait - 1)
            self.assertFalse(h.closed, 'closed before TLS_WAIT_MAX')
            h.tick(2)                               # the handshake never ends (server never calls tls_ready)
            self.assertTrue(h.closed, 'a connection waiting for TLS outlives TLS_WAIT_MAX')

    def test_handshake_done_in_time(self):
        # counter-case: a handshake within the limit - AUTHORIZATION again, open
        h = self._stls()
        h.tick(min(1.0, float(_tls_wait_max()) / 2))
        h.tls_done()
        self.assertFalse(h.closed)
        self.assertEqual(h.state, 'AUTHORIZATION')


@unittest.skipUnless(F.SERVER_BUILT, F.SKIP_TEXT)
class HandshakeTimeoutTest(F.WorldCase):
    """ L4: the real server closes a connection whose TLS handshake does not come (TLS_HANDSHAKE_MAX) """
    world_kw = {'real_time': True}

    def setUp(self):
        super().setUp()
        if not F.tls_tool_available():
            self.skipTest('no openssl / cryptography for a test certificate')
        tmp = tempfile.mkdtemp(prefix='popt_pop3_tls_')
        self.addCleanup(shutil.rmtree, tmp, True)
        files = F.make_tls_files(tmp)
        if files is None:
            self.skipTest('test certificate could not be made')
        srv_mod = importlib.import_module(F.SERVER_MOD)
        patcher = mock.patch.object(srv_mod, 'TLS_HANDSHAKE_MAX', 1.0)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.srv, self.port = F.start_server_free(self.w, tls_cert=files[0], tls_key=files[1])
        self.addCleanup(lambda: F.server_stop(self.srv))

    def _sock(self):
        sock = socket.create_connection((F.LOCAL_IP, self.port), timeout=3)
        self.addCleanup(sock.close)
        return sock

    @staticmethod
    def _line(sock, timeout=3.0) -> bytes:
        sock.settimeout(timeout)
        data = b''
        with contextlib.suppress(socket.timeout):
            while not data.endswith(F.CRLF):
                chunk = sock.recv(256)
                if not chunk:
                    break
                data += chunk
        return data

    @staticmethod
    def _closed_within(sock, seconds) -> bool:
        sock.settimeout(seconds)
        try:
            return sock.recv(256) == b''
        except socket.timeout:
            return False
        except OSError:
            return True

    def test_no_client_hello_closed(self):
        sock = self._sock()
        self.assertTrue(self._line(sock).startswith(F.GREETING))
        sock.sendall(b'STLS\r\n')
        self.assertTrue(self._line(sock).startswith(b'+OK'))
        t0 = time.time()
        self.assertTrue(self._closed_within(sock, 6.0), 'no handshake: connection still open')
        self.assertGreaterEqual(time.time() - t0, 0.8)

    def test_half_client_hello_closed(self):
        sock = self._sock()
        self._line(sock)
        sock.sendall(b'STLS\r\n')
        self._line(sock)
        sock.sendall(b'\x16\x03\x01\x00\xc8\x01')          # the start of a ClientHello, then nothing
        self.assertTrue(self._closed_within(sock, 6.0), 'half handshake: connection still open')

    def test_normal_session_not_cut(self):
        # counter-case: without STLS the handshake limit does not apply (idle_auth 60 s)
        sock = self._sock()
        self._line(sock)
        time.sleep(1.6)
        sock.sendall(b'CAPA\r\n')
        self.assertTrue(self._line(sock).startswith(b'+OK'))


if __name__ == '__main__':
    unittest.main()
