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
        exp = 'MD2BBS'
        self.assertEqual(lp.login_answer('MD5', PW, 'MD2BBS> [1234567890]\r', exp), lp.md5_response('1234567890', PW))
        self.assertEqual(lp.login_answer('BAYCOM', PW, 'MD2BBS> 1 5 7 2 13\r', exp), 'k9Z32')
        self.assertEqual(lp.login_answer('', PW, 'MD2BBS> 1 5 7 2 13\r', exp), 'k9Z32')  # old entries: BayCom
        fbb = 'MD2BBS>  1 5 7 2 13  [0852415395]\r'
        self.assertEqual(lp.login_answer('MD5', PW, fbb, exp), lp.md5_response('0852415395', PW))
        self.assertEqual(lp.login_answer('BAYCOM', PW, fbb, exp), 'k9Z32')
        self.assertIsNone(lp.login_answer('MD5', PW, 'MD2BBS> 1 5 7 2 13\r', exp))
        self.assertIsNone(lp.login_answer('BAYCOM', PW, 'MD2BBS> [1234567890]\r', exp))
        self.assertIsNone(lp.login_answer('MD5', '', 'MD2BBS> [1234567890]\r', exp))

    def test_anchored_prompt_of_expected_station(self):
        """ Review R17b M3: only the prompt line of the station we connected to, nothing else in it. """
        good = {
            'MD2BBS> [1234567890]\r': (None, '1234567890'),
            'md2bbs-3>  1 5 7 2 13  [0852415395]\r': ([1, 5, 7, 2, 13], '0852415395'),   # FBB SYS, SSID
            'MD2NOD:MD2BBS-1> 23 67 19 47 2\r': ([23, 67, 19, 47, 2], None),             # TNN ALIAS:CALL>
            'MD2BBS:MD2NOD> 1 2 3 4 5\r': ([1, 2, 3, 4, 5], None),                       # CALL:ALIAS>
            'Enter password chars> 2 5 1 4 3\r': ([2, 5, 1, 4, 3], None),               # old PoPT SYS
            # TNN alias with '-' (live bug 2.127.39)
            'MD2-GW:MD2BBS>  65 45 60 76 42\r': ([65, 45, 60, 76, 42], None),           # ALIAS-X:CALL>
            'MD2-GW:MD2BBS-7> 1 2 3 4 5\r': ([1, 2, 3, 4, 5], None),                    # with SSID
            'MD2BBS:MD2-GW> 1 2 3 4 5\r': ([1, 2, 3, 4, 5], None),                      # CALL:ALIAS-X>
            'MD2BBS-7:MD2-GW> 1 2 3 4 5\r': ([1, 2, 3, 4, 5], None),
            'de MD2BBS (12:34)\rMD2-GW:MD2BBS> 1 2 3 4 5\r': ([1, 2, 3, 4, 5], None),  # TNN, line before
            'MD2GW:MD2BBS} 1 2 3 4 5\r': ([1, 2, 3, 4, 5], None),                      # BPQ ALIAS:CALL}
            'MD2-GW:MD2BBS-7}  65 45 60 76 42\r': ([65, 45, 60, 76, 42], None),
            'MD2BBS} [1234567890]\r': (None, '1234567890'),
        }
        for text, (bay, md5) in good.items():
            self.assertEqual(lp.parse_login_prompt(text, 'MD2BBS'), {'baycom': bay, 'md5': md5}, text)
        none = ('Gruss aus dem Rundspruch [1234567890]\r',      # no prompt
                'MD9EVL> [1234567890]\r',                        # prompt of another station
                'MD2BBSX> [1234567890]\r',
                'MD2BBS> Mail 1 2 3 4 5\r',                       # more than the challenge
                'MD2BBS> 1 2 3 4\r',                              # not 5 positions
                'MD2BBS> [1234567890] bitte\r',
                'xx MD2BBS> [1234567890]\r',
                'Enter password chars> [1234567890]\r',          # old PoPT prompt: BayCom only
                'Mail 1 2 3 4 5\r',
                'MD2-GW:MD9EVL> 1 2 3 4 5\r',                   # alias with '-', foreign call
                'MD9EVL:MD2-GW> 1 2 3 4 5\r',
                'MD9EVL-1:MD2-GW> 1 2 3 4 5\r',
                'MD2-GW:MD2BBS-GW> 1 2 3 4 5\r',                # '-' only in the alias, not the SSID
                'MD2-GW:MD2BBS> 1 2 3 4 5 Mail\r',
                'TOO-LONG-AL:MD2BBS> 1 2 3 4 5\r',
                'MD2GW:MD9EVL} 1 2 3 4 5\r',                     # BPQ, foreign call
                'MD2GW:MD2BBS} Ok\r',                            # BPQ, no challenge
                'MD2GW:MD2BBS} 1 2 3 4 5 Mail\r',
                'MD2GW:MD2BBS) 1 2 3 4 5\r')
        for text in none:
            self.assertEqual(lp.parse_login_prompt(text, 'MD2BBS'), {'baycom': None, 'md5': None}, text)
        self.assertEqual(lp.parse_login_prompt('MD2BBS> [1234567890]\r', ''), {'baycom': None, 'md5': None})

    def test_md5_check_one_guess(self):
        ch = '0852415395'
        good = lp.md5_response(ch, PW)
        self.assertFalse(lp.md5_check(ch, PW, 'f' * 32 + ' ' + good))       # only the first token counts

    def test_norm_pw_type(self):
        self.assertEqual(lp.norm_pw_type('md5'), 'MD5')
        self.assertEqual(lp.norm_pw_type(None), 'OFF')
        self.assertEqual(lp.norm_pw_type('xyz', 'BAYCOM'), 'BAYCOM')


class TestSysServerChallenge(unittest.TestCase):
    def test_sys_server_asks_different_positions(self):
        from types import SimpleNamespace
        from cli.cli_main.BaycomLoginServer import BaycomLoginServer
        srv = BaycomLoginServer.__new__(BaycomLoginServer)
        srv._password, srv._own_state_id, srv._fails = 'ab cdefg', 50, 0
        srv._my_call_str, srv._to_call_str = 'MD1NOD', 'MD2XYZ'
        srv._cliMain = SimpleNamespace(state_index=0, skip_prompt=False, change_cli_state=lambda i: None,
                                       rights_manager=SimpleNamespace(get_auth_password=lambda c: 'ab cdefg'))
        for _ in range(100):
            out = srv.cmd_baycomSrv_login()
            pos = [int(n) for n in out.split('> ')[1].split()]
            self.assertEqual(len(set(pos)), 5)
            self.assertNotIn(3, pos)                                       # the blank
            self.assertEqual(srv._positions, pos)
            srv._fails = 0

    def test_sys_server_80_chars_and_limit(self):
        """ Review R17b S3: only the first 80 characters count; 5 misses per connection, then no SYS. """
        from types import SimpleNamespace
        from unittest.mock import patch
        from cli.cli_main import BaycomLoginServer as mod
        srv = mod.BaycomLoginServer.__new__(mod.BaycomLoginServer)
        srv._password, srv._own_state_id, srv._fails, srv._attempt_count = PW, 50, 0, 0
        srv._is_auth, srv._connection, srv._my_call_str, srv._to_call_str = False, None, 'MD1NOD', 'MD2XYZ'
        srv._cliMain = SimpleNamespace(state_index=0, skip_prompt=False, change_cli_state=lambda i: None,
                                       rights_manager=SimpleNamespace(get_auth_password=lambda c: PW))
        with patch.object(mod, 'report_conn'):
            srv.cmd_baycomSrv_login()
            srv._text_input = 'x' * 80 + lp.baycom_expected(PW, srv._positions)
            srv._check_response()
            self.assertFalse(srv.is_auth)
            for _ in range(4):
                srv.cmd_baycomSrv_login()
                srv._text_input = 'wrong'
                srv._check_response()
            self.assertIn('not allowed', srv.cmd_baycomSrv_login())
            srv._fails = 0
            mod._FAIL_SERIES.clear()        # a new connection after the SYS brake (R40 MUSS-1) is over
            srv.cmd_baycomSrv_login()
            srv._text_input = 'x' * 70 + lp.baycom_expected(PW, srv._positions)
            srv._check_response()
            self.assertTrue(srv.is_auth)


class TestClientLogin(unittest.TestCase):
    """ S5: PoPT answers the login prompt of the remote station (BaycomLogin, auto login state 6). """
    def test_md5_answer(self):
        from cli.cli_main.BaycomLogin import BaycomLogin
        login = BaycomLogin(sys_pw=PW, sys_pw_parm=[5, 80, 'SYS'], pw_type='MD5', expected_call='MD2BBS')
        self.assertEqual(login.step('Welcome to MD2BBS\r'), '')                       # not yet the prompt
        self.assertEqual(login.fail_counter, 1)
        self.assertEqual(login.step('MD2BBS> [1234567890]\r'), lp.md5_response('1234567890', PW) + '\r')
        self.assertEqual(login.attempt_count, login.attempts)                        # one answer only
        self.assertEqual(login.step('MD2BBS> [1234567891]\r'), '')

    def test_md5_on_fbb_sys_line(self):
        from cli.cli_main.BaycomLogin import BaycomLogin
        fbb = 'MD2BBS>  1 5 7 2 13  [0852415395]\r'
        md5 = BaycomLogin(sys_pw=PW, sys_pw_parm=[1, 0, 'SYS'], pw_type='MD5', expected_call='MD2BBS')
        self.assertEqual(md5.step(fbb), lp.md5_response('0852415395', PW) + '\r')
        bay = BaycomLogin(sys_pw=PW, sys_pw_parm=[1, 0, 'SYS'], pw_type='BAYCOM', expected_call='MD2BBS')
        self.assertEqual(bay.step(fbb), 'k9Z32\r')

    def test_baycom_unchanged_and_default(self):
        from cli.cli_main.BaycomLogin import BaycomLogin
        for pw_type in ('BAYCOM', '', None, 'OFF'):
            login = BaycomLogin(sys_pw=PW, sys_pw_parm=[1, 0, 'SYS'], pw_type=pw_type)
            self.assertEqual(login.pw_type, 'BAYCOM')
            self.assertEqual(login.step('MD2BBS> 1 5 7 2 13\r'), 'k9Z32\r')
        old = BaycomLogin(sys_pw=PW, sys_pw_parm=[1, 0, 'SYS'])                       # old callers
        self.assertEqual(old.step('MD2BBS> 1 5 7 2 13\r'), 'k9Z32\r')

    def test_no_oracle(self):
        """ Review R17b M3: no answer to text that is not the prompt of the expected station. """
        from cli.cli_main.BaycomLogin import BaycomLogin
        for pw_type in ('MD5', 'BAYCOM'):
            login = BaycomLogin(sys_pw=PW, sys_pw_parm=[1, 0, 'SYS'], pw_type=pw_type, expected_call='MD2BBS')
            for text in ('Gruss aus dem Rundspruch [1234567890]\r', 'Mail 1 2 3 4 5\r',
                         'MD9EVL> [1234567890]\r', 'MD9EVL> 1 2 3 4 5\r'):
                self.assertEqual(login.step(text), '', (pw_type, text))
        no_call = BaycomLogin(sys_pw=PW, sys_pw_parm=[1, 0, 'SYS'], pw_type='MD5')      # MD5 needs the call
        self.assertEqual(no_call.step('MD2BBS> [1234567890]\r'), '')

    def test_old_popt_prompt_only_manual(self):
        """ Review R18 S-b: 'Enter password chars>' has no call: only the manual SYS login answers it. """
        from cli.cli_main.BaycomLogin import BaycomLogin
        old = 'Enter password chars> 1 5 7 2 13\r'
        auto = BaycomLogin(sys_pw=PW, sys_pw_parm=[1, 0, 'SYS'], expected_call='MD2BBS')
        self.assertEqual(auto.step(old), '')
        manual = BaycomLogin(sys_pw=PW, sys_pw_parm=[1, 0, 'SYS'], expected_call='MD2BBS', legacy_prompt=True)
        self.assertEqual(manual.step(old), 'k9Z32\r')
        self.assertEqual(lp.parse_login_prompt(old, 'MD2BBS', legacy_ok=False), {'baycom': None, 'md5': None})

    def test_auto_login_only_outgoing(self):
        from cli_fake import make_cli
        c, sent = make_cli('SYSOP', call='MD2BBS')
        c._user_db_ent.sys_pw, c._user_db_ent.sys_pw_parm = PW, [1, 0, 'SYS']
        c._user_db_ent.sys_pw_autologin, c._user_db_ent.sys_pw_type = True, 'MD5'
        c._sys_login = None
        c._connection.is_incoming_conn = True
        self.assertFalse(c._baycom_auto_login())                         # incoming: never
        self.assertIsNone(c._sys_login)
        c._connection.is_incoming_conn = False
        self.assertTrue(c._baycom_auto_login())

    def test_auto_login_short_window(self):
        from cli_fake import make_cli
        from cli.cli_main.BaycomLogin import BaycomLogin
        c, sent = make_cli('SYSOP', call='MD2BBS')
        c._user_db_ent.sys_pw, c._user_db_ent.sys_pw_parm = PW, [1, 0, 'SYS']
        c._user_db_ent.sys_pw_autologin, c._user_db_ent.sys_pw_type = True, 'MD5'
        c._sys_login = None
        c._connection.is_incoming_conn = False
        self.assertTrue(c._baycom_auto_login())
        for _ in range(BaycomLogin.MAX_WAIT_BLOCKS):
            c.cli_exec(b'Willkommen\r')
        self.assertIsNone(c._sys_login)                                   # window closed
        sent.clear()
        c.cli_exec(b'MD2BBS> [1234567890]\r')
        self.assertFalse(any(lp.md5_response('1234567890', PW).encode() in d for d in sent))

    def test_auto_login_uses_sys_pw_type(self):
        from cli_fake import make_cli
        for pw_type, prompt, expected in (
                ('MD5', 'MD2BBS> [1234567890]\r', lp.md5_response('1234567890', PW) + '\r'),
                ('BAYCOM', 'MD2BBS> 1 5 7 2 13\r', 'k9Z32\r')):
            c, _ = make_cli('SYSOP', call='MD2BBS')
            c._connection.is_incoming_conn = False
            c._user_db_ent.sys_pw, c._user_db_ent.sys_pw_parm = PW, [1, 0, 'SYS']
            c._user_db_ent.sys_pw_autologin, c._user_db_ent.sys_pw_type = True, pw_type
            c._sys_login = None
            self.assertTrue(c._baycom_auto_login())
            self.assertEqual(c._sys_login.pw_type, pw_type)
            self.assertEqual(c._sys_login.step(prompt), expected)

    def test_old_entry_without_type_is_baycom(self):
        from cli_fake import make_cli
        c, _ = make_cli('SYSOP')
        c._connection.is_incoming_conn = False
        c._user_db_ent.sys_pw, c._user_db_ent.sys_pw_parm = PW, [1, 0, 'SYS']
        c._user_db_ent.sys_pw_autologin = True
        c._sys_login = None
        self.assertTrue(c._baycom_auto_login())
        self.assertEqual(c._sys_login.pw_type, 'BAYCOM')


if __name__ == '__main__':
    unittest.main()
