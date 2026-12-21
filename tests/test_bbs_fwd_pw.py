"""Password protected store & forward (bbs/bbs_fwd_pw.py), format as OpenBCM fwd.cpp putsid()."""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import hashlib
import random
import unittest
from types import SimpleNamespace

from bbs import bbs_fwd_pw as fp

PW = 'k3x9qZt7mWb2Lp'
SID_BCM = '[OpenBCM-1.08-AB1D1FHMRW$]'


class FakeUserDB:
    def __init__(self, entries):
        self.entries = entries

    def get_entry(self, call, add_new=True):
        assert add_new is False
        return self.entries.get(call)


class TestSplit(unittest.TestCase):
    def test_openbcm_lines(self):
        self.assertEqual(fp.split_sid_line(SID_BCM), (SID_BCM, ''))
        self.assertEqual(fp.split_sid_line(SID_BCM + '  7 23 49 87 34\r'), (SID_BCM, ' 7 23 49 87 34'))
        self.assertEqual(fp.split_sid_line(SID_BCM + ' [1234567890]'), (SID_BCM, '[1234567890]'))
        self.assertEqual(fp.split_sid_line('[DP-5.07-AB1D1FHMR$]   j823t5cl453by9h091n9lq'),
                         ('[DP-5.07-AB1D1FHMR$]', '  j823t5cl453by9h091n9lq'))

    def test_no_sid(self):
        for line in ('', 'MD1BBS>', '[PoPT-2.127-BFHM]', '[PoPT$]x', 'x[PoPT-2.127-BFHM$]', '[' + 'A' * 200 + '$]'):
            self.assertIsNone(fp.split_sid_line(line), line)


class TestCfg(unittest.TestCase):
    def test_cfg(self):
        db = FakeUserDB({'MD1BBS': SimpleNamespace(bbs_pw=PW, bbs_pw_type='OFF')})
        self.assertEqual(fp.sf_pw_cfg({}, db, 'MD1BBS'), ('OFF', ''))
        self.assertEqual(fp.sf_pw_cfg({'sf_pw_type': 'md5'}, db, 'MD1BBS-8'), ('MD5', PW))
        self.assertEqual(fp.sf_pw_cfg({'sf_pw_type': 'BAYCOM'}, db, 'MD1BBS'), ('BAYCOM', PW))
        self.assertEqual(fp.sf_pw_cfg({'sf_pw_type': 'MD5'}, db, 'MD2OTH'), ('MD5', fp.ERR_NO_PW))
        db.entries['MD1BBS'].bbs_pw = '     '
        self.assertEqual(fp.sf_pw_cfg({'sf_pw_type': 'BAYCOM'}, db, 'MD1BBS'), ('BAYCOM', fp.ERR_NO_PW))

    def test_unreadable_userdb_logs(self):
        """ B-0318 NIT: a DB error stays fail closed (ERR_NO_PW) and gives a log line. """
        db = SimpleNamespace(get_entry=lambda call, add_new=True: (_ for _ in ()).throw(OSError('db gone')))
        with self.assertLogs('PoPT', 'ERROR'):
            self.assertEqual(fp.sf_pw_cfg({'sf_pw_type': 'MD5'}, db, 'MD1BBS'), ('MD5', fp.ERR_NO_PW))


class TestRoundTrip(unittest.TestCase):
    def test_baycom(self):
        for seed in range(50):
            srv = fp.FwdPwCheck('BAYCOM', PW, rng=random.Random(seed))
            ch = srv.challenge()
            self.assertRegex(ch, r'^( \d{1,2}){5}$')                 # line: '[SID]  7 23 49 87 34'
            ans = fp.make_answer('BAYCOM', PW, ch, rng=random.Random(seed + 1000))
            self.assertRegex(ans, r'^ [A-Za-z0-9]{30}$')
            self.assertTrue(srv.check(ans))

    def test_md5_like_openbcm(self):
        srv = fp.FwdPwCheck('MD5', PW)
        ch = srv.challenge()
        self.assertRegex(ch, r'^\[\d{10}\]$')
        ans = fp.make_answer('MD5', PW, ch)
        self.assertEqual(ans, hashlib.md5((ch[1:-1] + PW).encode()).hexdigest())   # lower case hex
        self.assertTrue(srv.check(ans))

    def test_one_check_per_challenge(self):
        srv = fp.FwdPwCheck('MD5', PW)
        ch = srv.challenge()
        self.assertFalse(srv.check('0' * 32))
        self.assertFalse(srv.check(fp.make_answer('MD5', PW, ch)))   # no second guess

    def test_wrong_and_missing(self):
        for typ in ('BAYCOM', 'MD5'):
            srv = fp.FwdPwCheck(typ, PW)
            ch = srv.challenge()
            self.assertFalse(srv.check(fp.make_answer(typ, 'Other-Pw-123', ch) or 'x'), typ)
            srv = fp.FwdPwCheck(typ, PW)
            srv.challenge()
            self.assertFalse(srv.check(''), typ)

    def test_off_and_fail_closed(self):
        self.assertEqual(fp.FwdPwCheck('OFF', '').challenge(), '')
        self.assertTrue(fp.FwdPwCheck('OFF', '').check('anything'))
        srv = fp.FwdPwCheck('MD5', fp.ERR_NO_PW)
        srv.challenge()
        self.assertFalse(srv.check(''))


class TestAnswer(unittest.TestCase):
    def test_no_answer_cases(self):
        self.assertIsNone(fp.make_answer('OFF', PW, '[1234567890]'))
        self.assertIsNone(fp.make_answer('MD5', PW, ''))                        # partner asked nothing
        self.assertIsNone(fp.make_answer('MD5', PW, ' 1 2 3 4 5'))              # other method
        self.assertIsNone(fp.make_answer('BAYCOM', PW, '[1234567890]'))
        self.assertIsNone(fp.make_answer('BAYCOM', PW, ' 1 2 3 4 99'))          # outside the password
        self.assertIsNone(fp.make_answer('MD5', fp.ERR_NO_PW, '[1234567890]'))
        self.assertIsNone(fp.make_answer('MD5', PW, '[12345]'))

    def test_openbcm_challenge(self):
        ans = fp.make_answer('BAYCOM', PW, ' 1 3 5 7 9')
        self.assertIn(PW[0] + PW[2] + PW[4] + PW[6] + PW[8], ans)


if __name__ == '__main__':
    unittest.main()
