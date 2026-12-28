"""Gap audit R78 C5 (doc/protokolle/bbs_nntp.md 5, bbs_pop3.md 5): limits of the spec tables no test held yet -
the session length (2 h, however busy; POP3 closes without UPDATE), the output buffer per session (256 KiB: the
server reads no more commands) and NNTP 'too many connections' over a real socket on 127.0.0.1:10093+n.
Invented calls (spec fakes)."""
import socket
import unittest
from types import SimpleNamespace

import cli  # noqa: F401
from bbs.mail_server import pop3_conn, pop3_server
from tests import nntp_spec_fakes as N
from tests import pop3_spec_fakes as P

HOURS_2 = 2 * 3600.0


def busy_until_closed(h, line, step, limit):
    """ a command every step seconds until the session is closed -> seconds it lived """
    t = 0.0
    while not h.closed and t <= limit:
        h.cmd(line)
        h.tick(step)
        t += step
    return t


@unittest.skipUnless(N.SESSION_BUILT, N.SKIP_TEXT)
class NntpSessionLength(N.WorldCase):
    def test_busy_session_closed_after_2_h(self):
        """ bbs_nntp.md 5: max session length 2 h -> close with '400 session too long' (R78, BBS-192) """
        self.assertEqual(pop3_conn.SESSION_MAX, HOURS_2)
        h = self.login()
        step = float(self.w.cfg['idle_trans']) / 2
        lived = busy_until_closed(h, 'DATE', step, HOURS_2 + 2 * step)
        self.assertTrue(h.closed)
        self.assertGreater(lived, HOURS_2 - step)
        self.assertLessEqual(lived, HOURS_2 + step)
        self.assertTrue(bytes(h.raw).endswith(b'\r\n400 session too long\r\n'), bytes(h.raw)[-80:])

    def test_idle_still_timeout(self):
        h = self.login()
        h.tick(float(self.w.cfg['idle_trans']) + 5)
        self.assertTrue(h.closed)
        self.assertTrue(bytes(h.raw).endswith(b'\r\n400 timeout, closing connection\r\n'), bytes(h.raw)[-80:])


@unittest.skipUnless(P.SESSION_BUILT, P.SKIP_TEXT)
class Pop3SessionLength(P.WorldCase):
    def test_busy_session_closed_after_2_h_without_update(self):
        """ bbs_pop3.md 5: max session length 2 h -> close without UPDATE (a DELE does not happen) """
        bids = self.mails(1)
        h = self.login()
        h.cmd('DELE 1')
        step = float(self.w.cfg['idle_trans']) / 2
        lived = busy_until_closed(h, 'NOOP', step, HOURS_2 + 2 * step)
        self.assertTrue(h.closed)
        self.assertGreater(lived, HOURS_2 - step)
        self.assertLessEqual(lived, HOURS_2 + step)
        self.assertEqual(P.pn_row(self.w.db, bids[0])['flag'], 'IN')
        self.assertTrue(bytes(h.raw).endswith(b'\r\n' + pop3_conn.E_TIMEOUT), bytes(h.raw)[-80:])


class OutputBuffer(unittest.TestCase):
    """ both specs 5: output buffer per session 256 KiB - the server stops reading commands until the client takes
        the data (the NNTP server is the POP3 server's loop) """
    def client(self, out: int):
        return SimpleNamespace(closed=False, close_after=False, tls_after=False, handshake=False, pending=0,
                               backlog=0, outbuf=b'x' * out)

    def test_no_reading_with_256_kib_unsent(self):
        self.assertEqual(pop3_server.OUT_MAX, 256 * 1024)
        from bbs.mail_server.nntp_server import NntpServer
        for cls in (pop3_server.Pop3Server, NntpServer):
            with self.subTest(cls.__name__):
                srv = SimpleNamespace(INBUF_MAX=cls.INBUF_MAX)
                self.assertTrue(cls._may_read(srv, self.client(pop3_server.OUT_MAX - 1)))
                self.assertFalse(cls._may_read(srv, self.client(pop3_server.OUT_MAX)))


@unittest.skipUnless(N.SERVER_BUILT, N.SKIP_TEXT)
class NntpTooMany(N.WorldCase):
    def test_too_many_connections_400_and_close(self):
        """ bbs_nntp.md 5: connections over max_conn_ip -> '400 too many connections' and close """
        self.w.cfg['max_conn_ip'] = 1
        srv, port = N.start_server_free(self.w)
        self.addCleanup(N.server_stop, srv)
        first = socket.create_connection(('127.0.0.1', port), timeout=5)
        self.addCleanup(first.close)
        self.assertTrue(first.recv(200).startswith(b'20'))
        second = socket.create_connection(('127.0.0.1', port), timeout=5)
        self.addCleanup(second.close)
        self.assertEqual(second.recv(200), b'400 too many connections\r\n')
        self.assertEqual(second.recv(200), b'')                    # closed


if __name__ == '__main__':
    unittest.main()
