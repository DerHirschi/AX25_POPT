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


class TestSfAnswerMasked(unittest.TestCase):
    """ the S&F password answer of an incoming forward partner (bbs_fwd_pw) is armed too; the session reads it """
    setUp = __import__('test_bbs_fwd_pw_flow').FlowEnv.setUp

    def called(self, typ):
        import test_bbs_fwd_pw_flow as flow
        from types import SimpleNamespace
        from bbs.bbs_fwd_connection import BBSConnection
        box, sent = flow.make_cli('BOX', call='MD7BOX')
        box._connection.is_incoming_conn = True
        box._user_db = flow.FakeUserDB({'MD7BOX': SimpleNamespace(bbs_pw=flow.PW, bbs_pw_type='OFF')})
        cfg = {'dest_call': 'MD7BOX', 'port_id': 0, 'sf_pw_type': typ}
        bbs = box._port_handler.get_bbs.return_value
        bbs.get_pms_cfg.return_value = {'user': 'MD1BBS', 'regio': 'TEST', 'fwd_bbs_cfg': {'MD7BOX': cfg}}
        bbs.features_flag = ['F', 'M', 'H']
        box._connection.circuit = None
        box._s0()
        conn = flow.ax25('MD7BOX', cli_=box)
        return box, b''.join(sent).decode().split('\r')[0], BBSConnection(flow.bbs_obj(cfg, box._user_db), conn,
                                                                           tx=False), conn

    def test_md5_and_baycom_armed_and_the_forward_goes_on(self):
        import test_bbs_fwd_pw_flow as flow
        from bbs import bbs_fwd_pw
        for typ in ('MD5', 'BAYCOM'):
            box, sid_line, fwd, conn = self.called(typ)
            self.assertTrue(qso_secret.armed(box._connection), typ)
            rest = bbs_fwd_pw.split_sid_line(sid_line)[1]
            answer = '[PoPT-2.127-BFHM$] ' + bbs_fwd_pw.make_answer(typ, flow.PW, rest)
            self.assertEqual(qso_secret.mask(box._connection, answer.encode() + b'\r'), b'***\r')
            out = flow.FlowEnv.answer_with(self, fwd, conn, answer)
            self.assertNotIn(b'pw failure', out, typ)

    def test_off_nothing_armed(self):
        box, _sid, _fwd, _conn = self.called('OFF')
        self.assertFalse(qso_secret.armed(box._connection))


if __name__ == '__main__':
    unittest.main()
