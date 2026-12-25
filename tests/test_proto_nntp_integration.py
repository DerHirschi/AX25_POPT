"""
NNTP server over a real socket on 127.0.0.1 (spec doc/protokolle/bbs_nntp.md section 11, items 24-26): the own
small client of nntp_spec_fakes (nntplib is gone in Python 3.13), on 3.8-3.12 nntplib besides; free ports from the
Testwache pool 10864-10895. Skipped until the NNTP server exists.
"""
import importlib.util
import time
import unittest

from tests import nntp_spec_fakes as F
from tests.nntp_spec_fakes import CODES, code

skip = unittest.skipUnless(F.SERVER_BUILT, F.SKIP_TEXT)
AMSAT = F.group_name('AMSAT')


class _ServerCase(F.WorldCase):
    world_kw = {'real_time': True}

    def setUp(self):
        super().setUp()
        self.rows = self.bulletins(3)
        self.srv, self.port = F.start_server_free(self.w)
        self.addCleanup(F.server_stop, self.srv)

    def client(self, **kw):
        c = F.Client(self.port, **kw)
        self.addCleanup(c.close)
        return c

    def wait_for(self, cond, timeout):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            if cond():
                return True
            time.sleep(0.05)
        return cond()


@skip
class ReaderFlowTest(_ServerCase):
    """ item 24 """

    def test_login_list_group_over_article_quit(self):
        c = self.client()
        self.assertEqual(code(c.greeting), F.GREETING)
        self.assertEqual(code(c.login()), CODES['pass_ok'])
        first, body = c.block('LIST ACTIVE')
        self.assertEqual(code(first), CODES['list'])
        self.assertIn(AMSAT, F.active_groups(body))
        reply = c.cmd('GROUP ' + AMSAT).split()
        self.assertEqual(reply[1], b'3')
        first, body = c.block('OVER 1-')
        self.assertEqual(code(first), CODES['over'])
        self.assertEqual(len(body), 3)
        first, body = c.block(f'ARTICLE {self.rows[0][1]}')
        self.assertEqual(code(first), CODES['article'])
        self.assertIn(b'Newsgroups: ' + AMSAT.encode(), body)
        self.assertEqual(code(c.cmd('QUIT')), CODES['quit'])

    @unittest.skipUnless(importlib.util.find_spec('nntplib'), 'nntplib not in this Python (3.13+)')
    def test_nntplib(self):
        import warnings
        with warnings.catch_warnings():
            warnings.simplefilter('ignore', DeprecationWarning)
            import nntplib
        n = nntplib.NNTP('127.0.0.1', self.port, user=F.USER, password=F.USER_PW, readermode=False, timeout=10)
        try:
            _resp, count, first, last, name = n.group(AMSAT)
            self.assertEqual((count, name), (3, AMSAT))
            _resp, overviews = n.over((first, last))
            self.assertEqual(len(overviews), 3)
            _resp, info = n.article(str(self.rows[0][1]))
            self.assertIn(b'Newsgroups: ' + AMSAT.encode(), info.lines)
        finally:
            n.quit()


@skip
class LimitsTest(_ServerCase):
    """ item 25 """

    def test_connections_per_ip(self):
        cs = [self.client() for _ in range(self.w.cfg['max_conn_ip'])]
        self.assertTrue(all(code(c.greeting) == F.GREETING for c in cs))
        extra = self.client()
        self.assertEqual(code(extra.greeting), CODES['too_many'])

    def test_idle_auth_clamped(self):
        # BBS>TESTWACHE-14: idle_auth below 180 s is clamped (spec 5/9, RFC 3977 3.1); the idle close itself is
        # tested on the fake clock (test_proto_nntp_session ScannerReportsTest.test_timeout_without_user)
        from cfg.mail_srv_cfg import normalize_nntp_cfg
        self.assertEqual(normalize_nntp_cfg(dict(self.w.cfg, idle_auth=0.3))['idle_auth'], 180)
        c = self.client()
        time.sleep(1.0)
        self.assertFalse(_closed(c), 'closed after 1 s although idle_auth is at least 180 s')

    def test_stop_says_400(self):
        c = self.client()
        self.assertEqual(code(c.login()), CODES['pass_ok'])
        F.server_stop(self.srv)
        self.assertEqual(code(c.line()), CODES['too_many'])     # 400 server shutting down

    def test_registered_as_service(self):
        regs = [s for s in self.w.sec.service_log if s[0] == 'register' and s[1] == 'nntp']
        self.assertEqual(len(regs), 1, self.w.sec.service_log)
        self.assertEqual(regs[0][3], ('127.0.0.1', self.port))
        F.server_stop(self.srv)
        self.assertIn(('unregister', 'nntp', -1, ()), self.w.sec.service_log)

    def test_off_at_runtime(self):
        self.w.cfg['on'] = False
        self.srv.apply()
        with self.assertRaises(OSError):
            F.Client(self.port, timeout=2).close()


@skip
class TlsTest(_ServerCase):
    """ item 26 """

    def setUp(self):
        if not F.tls_tool_available():
            self.skipTest('no openssl / cryptography for a test certificate')
        super().setUp()
        files = F.make_tls_files(self.w.tmpdir())
        if files is None:
            self.skipTest('test certificate could not be made')
        self.w.cfg['tls_cert'], self.w.cfg['tls_key'] = files
        self.srv.apply()

    def test_starttls_capabilities_authinfo(self):
        c = self.client()
        first, body = c.block('CAPABILITIES')
        self.assertIn('STARTTLS', F.capa_words(body))
        self.assertEqual(code(c.starttls()), CODES['tls_go'])
        first, body = c.block('CAPABILITIES')
        words = F.capa_words(body)
        self.assertNotIn('STARTTLS', words)
        self.assertIn('AUTHINFO USER', words)
        self.assertEqual(code(c.login()), CODES['pass_ok'])
        self.assertEqual(code(c.cmd('GROUP ' + AMSAT)), CODES['group'])


def _closed(c) -> bool:
    try:
        c.sock.settimeout(0.2)
        return c.sock.recv(4096) == b''
    except OSError as ex:
        return not isinstance(ex, TimeoutError) and 'timed out' not in str(ex)


if __name__ == '__main__':
    unittest.main()
