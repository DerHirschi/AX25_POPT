import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)

import hashlib
import random
import unittest

from cli.cli_main import login_pw as lp
from cli.cli_main.BaycomLogin import get_baycom_pw

# Invented test passwords only.
PW = 'k3x 9qZt7mWb2'


class TestBaycom(unittest.TestCase):
    def test_challenge_different_positions_never_blank(self):
        for seed in range(300):
            pos = lp.baycom_challenge(PW, rng=random.Random(seed))
            self.assertEqual(len(pos), 5)
            self.assertEqual(len(set(pos)), 5, pos)
            for p in pos:
                self.assertTrue(1 <= p <= len(PW))
                self.assertNotEqual(PW[p - 1], ' ')

    def test_short_password_repeats_instead_of_lockout(self):
        pos = lp.baycom_challenge('ab c', rng=random.Random(1))
        self.assertEqual(len(pos), 5)
        self.assertTrue(set(pos) <= {1, 2, 4})
        self.assertIsNone(lp.baycom_challenge(''))
        self.assertIsNone(lp.baycom_challenge('   '))

    def test_expected_and_check(self):
        pos = [1, 5, 7, 2, 13]
        self.assertEqual(lp.baycom_expected(PW, pos), 'k9Z32')
        self.assertTrue(lp.baycom_check(PW, pos, 'k9Z32'))
        self.assertTrue(lp.baycom_check(PW, pos, 'qqwk9Z32xyz'))           # hidden in random chars
        self.assertFalse(lp.baycom_check(PW, pos, 'k9Z3x2'))              # not in a row
        self.assertFalse(lp.baycom_check(PW, pos, 'x' * 76 + 'k9Z32'))    # after 80 characters (TNN)
        self.assertTrue(lp.baycom_check(PW, pos, 'x' * 75 + 'k9Z32'))
        self.assertFalse(lp.baycom_check(PW, [1, 2, 3, 4, 99], 'anything'))

    def test_same_result_as_old_client_function(self):
        self.assertEqual(lp.baycom_expected(PW, [3, 1, 8, 2, 5]), get_baycom_pw(PW, 'MD2BBS> 3 1 8 2 5\r'))


class TestMd5(unittest.TestCase):
    def test_challenge_ten_digits(self):
        for seed in range(50):
            ch = lp.md5_challenge(rng=random.Random(seed))
            self.assertEqual(len(ch), 10)
            self.assertTrue(ch.isdigit())

    def test_response_is_md5_of_challenge_plus_password(self):
        ch = '1234567890'
        self.assertEqual(lp.md5_response(ch, 'geheim'), hashlib.md5(b'1234567890geheim').hexdigest())
        self.assertEqual(len(lp.md5_response(ch, 'geheim')), 32)

    def test_check(self):
        ch = '0852415395'
        good = lp.md5_response(ch, PW)
        self.assertTrue(lp.md5_check(ch, PW, good))
        self.assertTrue(lp.md5_check(ch, PW, good.upper()))               # case does not matter
        self.assertTrue(lp.md5_check(ch, PW, ' ' + good + '\r'))
        self.assertFalse(lp.md5_check(ch, PW, lp.md5_response(ch, PW + 'x')))
        self.assertFalse(lp.md5_check('0852415396', PW, good))
        self.assertFalse(lp.md5_check(ch, '', good))
        self.assertFalse(lp.md5_check('123', PW, good))

    def test_latin1_password(self):
        self.assertEqual(lp.md5_response('1111111111', 'pässwort'),
                         hashlib.md5('1111111111pässwort'.encode('latin-1')).hexdigest())


class TestPrompt(unittest.TestCase):
    def test_openbcm_tnn_fbb_popt_prompts(self):
        cases = {
            'MD2BBS>   9 19 27 12 38\r': ([9, 19, 27, 12, 38], None),         # OpenBCM user login
            '\r 23 67 19 47 2\r': ([23, 67, 19, 47, 2], None),                 # TNN
            'MD2BBS>  12 53 45 28 92  [0852415395]\r': ([12, 53, 45, 28, 92], '0852415395'),   # FBB SYS
            'MD2BBS> [1234567890]\r': (None, '1234567890'),                    # OpenBCM MD5
            'Enter password chars> 2 5 1 4 3\r': ([2, 5, 1, 4, 3], None),       # PoPT SYS
        }
        for text, (bay, md5) in cases.items():
            self.assertEqual(lp.parse_login_prompt(text), {'baycom': bay, 'md5': md5}, text)

    def test_no_prompt(self):
        for text in ('', 'Hallo 1 2 3\r', 'MD2BBS> [12345]\r', 'Mail 1 2 3 4 5 gelesen. Ok\r',
                     '[1234567890] steht mitten drin\r'):
            self.assertEqual(lp.parse_login_prompt(text), {'baycom': None, 'md5': None}, text)

    def test_only_last_line_counts(self):
        self.assertEqual(lp.parse_login_prompt('MD2BBS> 1 2 3 4 5\rWillkommen\r')['baycom'], None)

    def test_login_answer(self):
        self.assertEqual(lp.login_answer('MD5', PW, 'MD2BBS> [1234567890]\r'), lp.md5_response('1234567890', PW))
        self.assertEqual(lp.login_answer('BAYCOM', PW, 'MD2BBS> 1 5 7 2 13\r'), 'k9Z32')
        self.assertEqual(lp.login_answer('', PW, 'MD2BBS> 1 5 7 2 13\r'), 'k9Z32')       # old entries: BayCom
        fbb = 'MD2BBS>  1 5 7 2 13  [0852415395]\r'
        self.assertEqual(lp.login_answer('MD5', PW, fbb), lp.md5_response('0852415395', PW))
        self.assertEqual(lp.login_answer('BAYCOM', PW, fbb), 'k9Z32')
        self.assertIsNone(lp.login_answer('MD5', PW, 'MD2BBS> 1 5 7 2 13\r'))
        self.assertIsNone(lp.login_answer('BAYCOM', PW, 'MD2BBS> [1234567890]\r'))
        self.assertIsNone(lp.login_answer('MD5', '', 'MD2BBS> [1234567890]\r'))

    def test_norm_pw_type(self):
        self.assertEqual(lp.norm_pw_type('md5'), 'MD5')
        self.assertEqual(lp.norm_pw_type(None), 'OFF')
        self.assertEqual(lp.norm_pw_type('xyz', 'BAYCOM'), 'BAYCOM')


class TestSysServerChallenge(unittest.TestCase):
    def test_sys_server_asks_different_positions(self):
        from types import SimpleNamespace
        from cli.cli_main.BaycomLoginServer import BaycomLoginServer
        srv = BaycomLoginServer.__new__(BaycomLoginServer)
        srv._password, srv._own_state_id = 'ab cdefg', 50
        srv._cliMain = SimpleNamespace(state_index=0, skip_prompt=False, change_cli_state=lambda i: None)
        for _ in range(100):
            out = srv.cmd_baycomSrv_login()
            pos = [int(n) for n in out.split('> ')[1].split()]
            self.assertEqual(len(set(pos)), 5)
            self.assertNotIn(3, pos)                                       # the blank
            self.assertEqual(srv._expected_res, lp.baycom_expected(srv._password, pos))


class TestClientLogin(unittest.TestCase):
    """ S5: PoPT answers the login prompt of the remote station (BaycomLogin, auto login state 6). """
    def test_md5_answer(self):
        from cli.cli_main.BaycomLogin import BaycomLogin
        login = BaycomLogin(sys_pw=PW, sys_pw_parm=[5, 80, 'SYS'], pw_type='MD5')
        self.assertEqual(login.step('Welcome to MD2BBS\r'), '')                       # not yet the prompt
        self.assertEqual(login.fail_counter, 1)
        self.assertEqual(login.step('MD2BBS> [1234567890]\r'), lp.md5_response('1234567890', PW) + '\r')
        self.assertEqual(login.attempt_count, login.attempts)                        # one answer only
        self.assertEqual(login.step('MD2BBS> [1234567891]\r'), '')

    def test_md5_on_fbb_sys_line(self):
        from cli.cli_main.BaycomLogin import BaycomLogin
        fbb = 'MD2BBS>  1 5 7 2 13  [0852415395]\r'
        md5 = BaycomLogin(sys_pw=PW, sys_pw_parm=[1, 0, 'SYS'], pw_type='MD5')
        self.assertEqual(md5.step(fbb), lp.md5_response('0852415395', PW) + '\r')
        bay = BaycomLogin(sys_pw=PW, sys_pw_parm=[1, 0, 'SYS'], pw_type='BAYCOM')
        self.assertEqual(bay.step(fbb), 'k9Z32\r')

    def test_baycom_unchanged_and_default(self):
        from cli.cli_main.BaycomLogin import BaycomLogin
        for pw_type in ('BAYCOM', '', None, 'OFF'):
            login = BaycomLogin(sys_pw=PW, sys_pw_parm=[1, 0, 'SYS'], pw_type=pw_type)
            self.assertEqual(login.pw_type, 'BAYCOM')
            self.assertEqual(login.step('MD2BBS> 1 5 7 2 13\r'), 'k9Z32\r')
        old = BaycomLogin(sys_pw=PW, sys_pw_parm=[1, 0, 'SYS'])                       # old callers
        self.assertEqual(old.step('MD2BBS> 1 5 7 2 13\r'), 'k9Z32\r')

    def test_auto_login_uses_sys_pw_type(self):
        from cli_fake import make_cli
        for pw_type, prompt, expected in (
                ('MD5', 'MD2BBS> [1234567890]\r', lp.md5_response('1234567890', PW) + '\r'),
                ('BAYCOM', 'MD2BBS> 1 5 7 2 13\r', 'k9Z32\r')):
            c, _ = make_cli('SYSOP')
            c._user_db_ent.sys_pw, c._user_db_ent.sys_pw_parm = PW, [1, 0, 'SYS']
            c._user_db_ent.sys_pw_autologin, c._user_db_ent.sys_pw_type = True, pw_type
            c._sys_login = None
            self.assertTrue(c._baycom_auto_login())
            self.assertEqual(c._sys_login.pw_type, pw_type)
            self.assertEqual(c._sys_login.step(prompt), expected)

    def test_old_entry_without_type_is_baycom(self):
        from cli_fake import make_cli
        c, _ = make_cli('SYSOP')
        c._user_db_ent.sys_pw, c._user_db_ent.sys_pw_parm = PW, [1, 0, 'SYS']
        c._user_db_ent.sys_pw_autologin = True
        c._sys_login = None
        self.assertTrue(c._baycom_auto_login())
        self.assertEqual(c._sys_login.pw_type, 'BAYCOM')


if __name__ == '__main__':
    unittest.main()
