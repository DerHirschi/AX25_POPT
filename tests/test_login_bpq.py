import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""
BPQ node login (KOORDINATION>CLI-62/71). Forms confirmed by the BPQ32 4.09b capture of DEV-TestBBS
(TESTBBS>CLI-1: challenge with a trailing blank, positions up to 256, 'Ok', silence when wrong).

Behaviour of the BPQ node command PASSWORD (BPQ docs, described in own words):
  PASSWORD                      -> 'ALIAS:CALL} n n n n n'   (positions from 1, may have a leading 0)
  PASSWORD <the 5 characters>   -> 'ALIAS:CALL} Ok'          (wrong: no answer at all)
So PoPT answers ONCE with '<login command> <5 characters>', without fill and fake answers.
The prompt must still belong to the expected station and hold nothing but the challenge.
Invented values only: callsigns MD<n>xxx, made-up password.
"""
import unittest

from cli.cli_main import login_pw as lp
from cli.cli_main.BaycomLogin import BaycomLogin

PW = 'ABCDEFGHIJKLM'
CALL = 'MD2BBS'
PROMPT = 'MD2GW:MD2BBS} 04 02 05 06 03\r'
ANSWER = 'PASSWORD DBEFC\r'


def client(parm=(5, 80, 'PASSWORD'), login_cmd='PASSWORD'):
    return BaycomLogin(sys_pw=PW, sys_pw_parm=list(parm), login_cmd=login_cmd, expected_call=CALL)


class TestBpqPrompt(unittest.TestCase):
    def test_bpq_prompt_detected(self):
        self.assertTrue(lp.is_bpq_prompt(PROMPT, CALL))
        self.assertTrue(lp.is_bpq_prompt('MD2BBS-7} 1 2 3 4 5\r', CALL))
        self.assertFalse(lp.is_bpq_prompt('MD2GW:MD2BBS> 04 02 05 06 03\r', CALL))     # TNN: '>' as before
        self.assertFalse(lp.is_bpq_prompt('MD2GW:MD9EVL} 04 02 05 06 03\r', CALL))     # foreign station
        self.assertFalse(lp.is_bpq_prompt('MD2GW:MD2BBS} Ok\r', CALL))                 # no challenge

    def test_capture_form(self):
        # 4.09b: blank after the last number, positions up to 256
        text = 'MD4GW:MD2BBS} 64 20 46 19 77 \r'
        self.assertTrue(lp.is_bpq_prompt(text, CALL))
        self.assertEqual(lp.parse_login_prompt(text, CALL)['baycom'], [64, 20, 46, 19, 77])

    def test_capture_leading_zero_and_repeated_position(self):
        # TESTBBS>CLI-3: '08' and the same position twice in one challenge
        text = 'MD4GW:MD2BBS} 08 11 08 13 2\r'
        self.assertTrue(lp.is_bpq_prompt(text, CALL))
        self.assertEqual(lp.parse_login_prompt(text, CALL)['baycom'], [8, 11, 8, 13, 2])
        self.assertEqual(client().step(text), 'PASSWORD HKHMB\r')

    def test_positions_with_leading_zero(self):
        self.assertEqual(lp.parse_login_prompt(PROMPT, CALL)['baycom'], [4, 2, 5, 6, 3])


class TestBpqAnswer(unittest.TestCase):
    def test_answer_is_command_plus_characters_once(self):
        login = client()
        self.assertEqual(login.step(PROMPT), ANSWER)                    # no fill, no fake answers
        self.assertEqual(login.attempt_count, login.attempts)           # one answer only
        self.assertEqual(login.step(PROMPT), '')

    def test_no_fill_even_with_fill_settings(self):
        for parm in ((1, 0, 'PASSWORD'), (3, 20, 'PASSWORD'), (5, 80, 'PASSWORD')):
            self.assertEqual(client(parm).step(PROMPT), ANSWER, parm)

    def test_login_command_is_the_prefix(self):
        self.assertEqual(client(login_cmd='PASSWORD').step(PROMPT), ANSWER)
        # auto login (no login command set): BPQ needs the command word in front anyway
        self.assertEqual(client(login_cmd='').step(PROMPT), ANSWER)

    def test_prompt_rule_unchanged(self):
        for text in ('MD2GW:MD9EVL} 04 02 05 06 03\r',          # foreign station
                     'MD2GW:MD2BBS} 04 02 05 06 03 Mail\r',      # more than the challenge
                     'MD2GW:MD2BBS} 04 02 05 06\r',              # not 5 positions
                     'xx MD2GW:MD2BBS} 04 02 05 06 03\r'):       # prompt not at the line start
            self.assertEqual(client().step(text), '', text)

    def test_tnn_and_fbb_unchanged(self):
        # '>' prompts keep the old answer form (characters, fill as set)
        login = client(parm=(1, 0, 'SYS'), login_cmd='SYS')
        self.assertEqual(login.step('MD2GW:MD2BBS> 04 02 05 06 03\r'), 'DBEFC\r')

    def test_success_is_ok_of_the_station(self):
        self.assertTrue(lp.is_login_ok('MD2GW:MD2BBS} Ok\r', CALL))
        self.assertFalse(lp.is_login_ok('MD2GW:MD9EVL} Ok\r', CALL))
        self.assertFalse(lp.is_login_ok('Ok, das war es\r', CALL))


class TestBpqSysopStatus(unittest.TestCase):
    """ TESTBBS>CLI-2: BPQ is silent on a wrong answer, so PoPT must wait for 'Ok' (manual SYS). """
    def _cli(self, pw=PW):
        from cli_fake import make_cli
        c, sent = make_cli('SYSOP', call=CALL)
        c._user_db_ent.sys_pw, c._user_db_ent.sys_pw_parm = pw, [5, 80, 'PASSWORD']
        c._user_db_ent.sys_pw_type = 'BAYCOM'
        c._sys_login = None
        c.sysop_priv = False
        c.start_baycom_login()
        sent.clear()
        return c, sent

    def test_ok_gives_sysop_status(self):
        c, sent = self._cli()
        c.cli_exec(PROMPT.encode())
        self.assertIn(ANSWER.encode(), b''.join(sent))
        self.assertFalse(c.sysop_priv)                       # not before the 'Ok'
        c.cli_exec(b'MD2GW:MD2BBS} Ok\r')
        self.assertTrue(c.sysop_priv)
        self.assertIsNone(c._sys_login)

    def test_silence_or_other_text_no_status(self):
        c, sent = self._cli(pw='ZZZZZZZZZZZZZ')               # wrong password: BPQ stays silent
        c.cli_exec(PROMPT.encode())
        self.assertFalse(c.sysop_priv)
        c.cli_exec(b'MD2GW:MD2BBS} Nodes:\r')                # the next reply is no 'Ok'
        c.cli_exec(b'MD2GW:MD2BBS} Routes:\r')
        self.assertFalse(c.sysop_priv)
        self.assertIsNone(c._sys_login)                       # login given up
        sent.clear()
        c.cli_exec(PROMPT.encode())                           # no second answer
        self.assertNotIn(b'PASSWORD ', b''.join(sent))

    def test_foreign_ok_no_status(self):
        c, _ = self._cli()
        c.cli_exec(PROMPT.encode())
        c.cli_exec(b'MD2GW:MD9EVL} Ok\r')
        self.assertFalse(c.sysop_priv)


if __name__ == '__main__':
    unittest.main()
