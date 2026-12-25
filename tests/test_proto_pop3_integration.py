"""
POP3 server of the PoPT BBS (spec pop3_spec 621689c74), integration items 45-49: the real Pop3Server on 127.0.0.1
(own free ports of PORT_POOL, 10093+n, TESTWACHE-70), Python's poplib as the client, the real BBS DB in memory, FakeSecurity. TLS with a test
certificate made at run time (never in the repo). Skipped until DEV-BBS builds R57.
"""
import contextlib
import poplib
import shutil
import socket
import ssl
import tempfile
import time
import unittest
from unittest import mock

from tests import pop3_spec_fakes as F



def _read_line(sock, timeout=3.0) -> bytes:
    sock.settimeout(timeout)
    data = b''
    end = time.time() + timeout
    while not data.endswith(F.CRLF) and time.time() < end:
        try:
            chunk = sock.recv(1024)
        except socket.timeout:
            break
        if not chunk:
            break
        data += chunk
    return data


def _closed(sock, timeout=3.0) -> bool:
    sock.settimeout(timeout)
    end = time.time() + timeout
    while time.time() < end:
        try:
            chunk = sock.recv(1024)
        except socket.timeout:
            return False
        except OSError:
            return True
        if not chunk:
            return True
    return False


def _refused(port) -> bool:
    try:
        sock = socket.create_connection((F.LOCAL_IP, port), timeout=1.0)
    except OSError:
        return True
    try:
        return _closed(sock, 1.0) and True
    finally:
        sock.close()


class _ServerCase(F.WorldCase):
    world_kw = {'real_time': True}
    server_cfg = {}

    def setUp(self):
        super().setUp()
        self.srv, self.port = F.start_server_free(self.w, **dict(self.server_cfg))    # own free port (TESTWACHE-70)
        self.addCleanup(self._stop)
        self.clients = []

    def _stop(self):
        for c in self.clients:
            with contextlib.suppress(Exception):
                c.close()
        with contextlib.suppress(Exception):
            F.server_stop(self.srv)

    def pop(self, port=None):
        cl = poplib.POP3(F.LOCAL_IP, port or self.port, timeout=5)
        self.clients.append(cl)
        return cl

    def raw(self, port=None, source=None):
        sock = socket.create_connection((F.LOCAL_IP, port or self.port), timeout=3,
                                        source_address=(source, 0) if source else None)
        self.clients.append(sock)
        return sock


@unittest.skipUnless(F.SERVER_BUILT, F.SKIP_TEXT)
class PoplibTest(_ServerCase):
    def test_poplib_session(self):
        """ item 45: poplib login, stat, uidl, retr, dele, quit - then the DB state """
        bids = self.mails(3)
        cl = self.pop()
        self.assertTrue(cl.getwelcome().startswith(F.GREETING))
        cl.user(F.USER)
        t0 = time.time()
        self.assertTrue(cl.pass_(F.USER_PW).startswith(b'+OK 3 messages'))
        self.assertGreaterEqual(time.time() - t0, 0.9)          # 3.2: 1 s delay
        count, size = cl.stat()
        self.assertEqual(count, 3)
        _resp, uidls, _octets = cl.uidl()
        self.assertEqual([u.split()[1].decode() for u in uidls], bids)
        _resp, lines, octets = cl.retr(1)
        self.assertGreater(octets, 0)
        self.assertIn(b'X-BBS-BID: ' + bids[0].encode(), lines)
        self.assertEqual(F.pn_row(self.w.db, bids[0])['new'], 0)
        cl.dele(2)
        self.assertTrue(cl.quit().startswith(b'+OK 1 deleted'))
        self.assertEqual([F.pn_row(self.w.db, b)['flag'] for b in bids], ['IN', 'DL', 'IN'])

    def test_wrong_password(self):
        """ item 45: poplib sees the same error """
        cl = self.pop()
        cl.user(F.USER)
        with self.assertRaises(poplib.error_proto) as ctx:
            cl.pass_('falsch-falsch')
        self.assertIn(b'[AUTH] login failed', ctx.exception.args[0])

    def test_capa_via_poplib(self):
        """ item 45 / 1: poplib.capa() parses the list """
        caps = self.pop().capa()
        for key in ('USER', 'UIDL', 'TOP', 'PIPELINING', 'RESP-CODES'):
            self.assertIn(key, caps)
        self.assertNotIn('STLS', caps)


@unittest.skipUnless(F.SERVER_BUILT, F.SKIP_TEXT)
class BlockedPortTest(F.WorldCase):
    """ TESTWACHE-70 Gegenprobe: ports held by another slot - the server still starts on a free one """
    world_kw = {'real_time': True}

    def test_start_with_blocked_ports(self):
        blockers = []
        self.addCleanup(lambda: [b.close() for b in blockers])
        for port in F.PORT_POOL:
            if len(blockers) >= 4:
                break
            if F.port_free(port):
                b = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
                b.bind((F.LOCAL_IP, port))
                b.listen(1)
                blockers.append(b)
        held = {b.getsockname()[1] for b in blockers}
        with mock.patch.object(F, 'port_free', lambda port, ip='127.0.0.1': True):
            # the probe is fooled (another slot binds between probe and bind): bind_failed, the next port
            srv, port = F.start_server_free(self.w)
        self.addCleanup(lambda: F.server_stop(srv))
        self.assertNotIn(port, held)
        sock = socket.create_connection((F.LOCAL_IP, port), timeout=3)
        self.addCleanup(sock.close)
        self.assertTrue(_read_line(sock).startswith(F.GREETING))


@unittest.skipUnless(F.SERVER_BUILT, F.SKIP_TEXT)
class ConnLimitTest(_ServerCase):
    server_cfg = {'max_conn': 2, 'max_conn_ip': 1, 'idle_auth': 10}

    def test_per_ip(self):
        """ item 46, 5: connections per IP: above -> '-ERR [SYS/TEMP] too many connections' and close """
        first = self.raw()
        self.assertTrue(_read_line(first).startswith(F.GREETING))
        second = self.raw()
        self.assertTrue(_read_line(second).startswith(F.TOO_MANY))
        self.assertTrue(_closed(second))

    def test_total(self):
        """ item 46: connections total (sources 127.0.0.2/3 on the loopback) """
        socks = []
        try:
            for src in ('127.0.0.1', '127.0.0.2', '127.0.0.3'):
                socks.append(self.raw(source=src))
        except OSError as ex:
            self.skipTest(f'no second loopback source address: {ex!r}')
        self.assertTrue(_read_line(socks[0]).startswith(F.GREETING))
        self.assertTrue(_read_line(socks[1]).startswith(F.GREETING))
        self.assertTrue(_read_line(socks[2]).startswith(F.TOO_MANY))

    def test_limit_is_no_event(self):
        """ 6.5: limits of section 5 are no security event (no login_fail, no extra report kind) """
        self.raw()
        s2 = self.raw()
        _read_line(s2)
        kinds = {r['kind'] for r in self.w.sec.reports}
        self.assertLessEqual(kinds, {'tcp_connect'})

    def test_slot_free_after_close(self):
        """ item 46: a closed connection frees its slot """
        first = self.raw()
        _read_line(first)
        first.close()
        time.sleep(0.5)
        again = self.raw()
        self.assertTrue(_read_line(again).startswith(F.GREETING))

    def test_idle_timeout(self):
        """ item 46, 5: idle timeout AUTHORIZATION (shortened to 10 s, the lower bound of the range) """
        sock = self.raw()
        self.assertTrue(_read_line(sock).startswith(F.GREETING))
        t0 = time.time()
        self.assertTrue(_closed(sock, 15.0))
        self.assertGreaterEqual(time.time() - t0, 8.0)


@unittest.skipUnless(F.SERVER_BUILT, F.SKIP_TEXT)
class TlsTest(_ServerCase):

    def setUp(self):
        if not F.tls_tool_available():
            self.skipTest('no openssl / cryptography for a test certificate')
        tmp = tempfile.mkdtemp(prefix='popt_pop3_tls_')
        self.addCleanup(shutil.rmtree, tmp, True)
        files = F.make_tls_files(tmp)
        if files is None:
            self.skipTest('test certificate could not be made')
        self.cert, self.key = files
        self.server_cfg = {'tls_cert': self.cert, 'tls_key': self.key}
        super().setUp()

    def _ctx(self):
        ctx = ssl.create_default_context(cafile=self.cert)
        ctx.check_hostname = False
        return ctx

    def test_stls_with_poplib(self):
        """ item 47: poplib.POP3.stls() with the test certificate, then login and stat """
        self.mails(1)
        cl = self.pop()
        self.assertIn('STLS', cl.capa())
        cl.stls(context=self._ctx())
        self.assertIsInstance(cl.sock, ssl.SSLSocket)
        self.assertIn(cl.sock.version(), ('TLSv1.2', 'TLSv1.3'))
        self.assertNotIn('STLS', cl.capa())
        cl.user(F.USER)
        self.assertTrue(cl.pass_(F.USER_PW).startswith(b'+OK'))
        self.assertEqual(cl.stat()[0], 1)
        cl.quit()

    def test_old_tls_refused(self):
        """ 6.11: minimum TLS 1.2 """
        if not hasattr(ssl, 'TLSVersion'):
            self.skipTest('no ssl.TLSVersion')
        cl = self.pop()
        ctx = self._ctx()
        try:
            ctx.minimum_version = ssl.TLSVersion.TLSv1
            ctx.maximum_version = ssl.TLSVersion.TLSv1_1
        except (ValueError, ssl.SSLError):
            self.skipTest('this OpenSSL cannot offer TLS 1.1')
        with self.assertRaises((ssl.SSLError, OSError, poplib.error_proto)):
            cl.stls(context=ctx)
            cl.stat()


@unittest.skipUnless(F.SERVER_BUILT, F.SKIP_TEXT)
class ShutdownTest(_ServerCase):

    def test_shutdown_order(self):
        """ item 48, 5: running session gets '-ERR [SYS/TEMP] server shutting down', no UPDATE, listener closed """
        bids = self.mails(2)
        sock = self.raw()
        _read_line(sock)
        sock.sendall(b'USER ' + F.USER.encode() + b'\r\n')
        _read_line(sock)
        sock.sendall(b'PASS ' + F.USER_PW.encode() + b'\r\n')
        self.assertTrue(_read_line(sock, 4.0).startswith(b'+OK'))
        sock.sendall(b'DELE 1\r\n')
        self.assertTrue(_read_line(sock).startswith(b'+OK'))
        F.server_shutdown(self.srv)
        self.assertTrue(_read_line(sock).startswith(F.SHUTTING_DOWN))
        self.assertTrue(_closed(sock))
        self.assertEqual(F.pn_row(self.w.db, bids[0])['flag'], 'IN')
        self.assertTrue(_refused(self.port))
        self.assertNotIn(('pop3', -1), self.w.sec.services)
        self.assertFalse(any(e['via'] == 'POP3' for e in F.trash_log(self.w.db)))


@unittest.skipUnless(F.SERVER_BUILT, F.SKIP_TEXT)
class RuntimeConfigTest(_ServerCase):

    def test_port_change(self):
        """ item 49, 9: port change at runtime - new port listens, old not, a running session lives on """
        self.mails(1)
        cl = self.pop()
        cl.user(F.USER)
        cl.pass_(F.USER_PW)
        old, new = self.port, F.free_port()
        F.server_apply(self.srv, port=new)
        time.sleep(0.3)
        self.assertEqual(cl.stat()[0], 1)
        self.assertTrue(_refused(old))
        cl2 = self.pop(new)
        self.assertTrue(cl2.getwelcome().startswith(F.GREETING))
        cl.quit()

    def test_on_off(self):
        """ item 49, 9: on -> off ends all sessions with -ERR [SYS/TEMP], listener closed, no UPDATE """
        bids = self.mails(1)
        sock = self.raw()
        _read_line(sock)
        sock.sendall(b'USER ' + F.USER.encode() + b'\r\nPASS ' + F.USER_PW.encode() + b'\r\n')
        _read_line(sock)
        self.assertTrue(_read_line(sock, 4.0).startswith(b'+OK'))
        sock.sendall(b'DELE 1\r\n')
        _read_line(sock)
        F.server_apply(self.srv, on=False)
        self.assertTrue(_read_line(sock).startswith(F.SYS_TEMP))
        self.assertTrue(_closed(sock))
        self.assertTrue(_refused(self.port))
        self.assertEqual(F.pn_row(self.w.db, bids[0])['flag'], 'IN')


if __name__ == '__main__':
    unittest.main()
