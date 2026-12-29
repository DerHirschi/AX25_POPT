"""SECURITY-753 (KOORDINATION>BBS-223): the answer to the BBS login question (BAYCOM positions or MD5) is a
password line - armed before the question, '***' in the QSO, and the login still sees the real answer.
Harness of tests/test_bbs_user_login (TestBoxLogin). Invented calls and passwords only."""
import cli  # noqa: F401  (import order)
import unittest
from unittest.mock import patch

from cli.cli_main import login_pw as lp
from core import qso_secret
from test_bbs_user_login import PW, TestBoxLogin, ent


class TestLoginLineMasked(unittest.TestCase):
    def setUp(self):
        TestBoxLogin.setUp(self)
        # the login logs throttled errors (cfg.log_helpers): reset after us, so later login tests see their lines
        from cfg import log_helpers
        self.addCleanup(log_helpers._THROTTLE.reset)

    box = TestBoxLogin.box
    feed = TestBoxLogin.feed
    out = TestBoxLogin.out

    def test_baycom_answer_masked_login_ok(self):
        c, sent = self.box()
        c._s0()
        self.assertTrue(qso_secret.armed(c._connection))
        pos = lp.parse_login_prompt(self.out(sent))['baycom']
        answer = ('ab' + lp.baycom_expected(PW, pos) + 'cd').encode()
        self.assertEqual(qso_secret.mask(c._connection, answer + b'\rLB\r'), b'***\rLB\r')   # what the QSO shows
        sent.clear()
        with patch.object(type(c), 'exec_cmd', return_value='CMD-OUT\r'):
            self.feed(c, answer.decode() + '\r')                                           # what the CLI reads
        self.assertIn('Welcome C-TEXT', self.out(sent))

    def test_md5_answer_masked(self):
        c, _sent = self.box(entries={'MD3USR': ent(typ='md5')})
        c._s0()
        self.assertTrue(qso_secret.armed(c._connection))

    def test_no_password_nothing_armed(self):
        c, _sent = self.box(entries={})
        c._s0()
        self.assertFalse(qso_secret.armed(c._connection))


if __name__ == '__main__':
    unittest.main()
