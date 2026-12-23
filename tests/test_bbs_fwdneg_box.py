"""
PRIO 58e FWDNEG side B in cliBOX: 'FWDNEG 1' as first line of an incoming connection runs the negotiation
(own MD5 access, no BBS commands), a finished one hands the draft to the BBS, nothing is stored as partner.
Side A is the real NegA from bbs_fwdneg. Calls and passwords invented (MD<n>xxx).
"""
import time
import unittest
from unittest import mock

import cli  # noqa: F401  (import order)
from cli_fake import make_cli
from cli.cli_frontends.cliBOX import BoxCLI
from bbs import bbs_fwdneg as fn
from cli.cli_main.login_pw import md5_response
from tests.test_bbs_fwdneg import A, B, PW, env_b, offer_a


class TestBoxSideB(unittest.TestCase):

    def setUp(self):
        p = mock.patch.object(BoxCLI, '_is_outgoing', return_value=False)
        p.start()
        self.addCleanup(p.stop)

    def box(self, env=None, via=()):
        c, sent = make_cli('BOX', call=A + '-0')
        c._connection.via_calls = list(via)
        self.env = env or env_b()
        bbs = c._port_handler.get_bbs.return_value
        self.seen_via = []

        def fwdneg_env(via_digi=False):
            self.seen_via.append(via_digi)
            return dict(self.env, via_digi=via_digi)
        bbs.fwdneg_env = fwdneg_env
        self.drafts = []
        bbs.fwdneg_draft = self.drafts.append
        c.change_cli_state(1)
        sent.clear()
        return c, sent

    @staticmethod
    def lines(sent):
        text = b''.join(sent).decode('ASCII')
        sent.clear()
        return [x for x in text.split('\r') if x]

    def talk(self, c, sent, secret=('AUTH', PW)):
        a = fn.NegA(B, offer_a(), secret, now=time.time())
        to_b = a.greeting('[PoPTBOX-2.127.58-BFMH$]', time.time())
        wire = []
        while to_b:
            c.cli_exec(('\r'.join(to_b) + '\r').encode())
            wire += to_b
            to_b = []
            for line in self.lines(sent):
                wire.append(line)
                to_b += a.feed(line, time.time())
        return a, wire

    def test_accept_hands_draft_only(self):
        c, sent = self.box()
        a, wire = self.talk(c, sent)
        self.assertEqual(a.state, fn.S_DONE)
        self.assertEqual(c._fwdneg.state, fn.S_DONE)
        self.assertEqual(len(self.drafts), 1)
        self.assertEqual(self.drafts[0]['call'], A)
        self.assertEqual(self.drafts[0]['side'], 'B')
        self.assertEqual(c._crone_state_index, 100)
        self.assertEqual(self.seen_via, [False])
        # no BBS command ran, no prompt, no C-text in between
        self.assertFalse(any(not line.startswith('NEG ') and line != 'FWDNEG 1' for line in wire), wire)

    def test_digi_refused(self):
        c, sent = self.box(via=['MD8DIG'])
        c.cli_exec(b'FWDNEG 1\r')
        self.assertEqual(self.lines(sent), ['NEG NO digi'])
        self.assertEqual(self.drafts, [])
        self.assertEqual(c._crone_state_index, 100)

    def test_off(self):
        env = env_b()
        env['enabled'] = False
        c, sent = self.box(env=env)
        c.cli_exec(b'FWDNEG 1\r')
        self.assertEqual(self.lines(sent), ['NEG NO off'])

    def test_wrong_password(self):
        c, sent = self.box()
        a, wire = self.talk(c, sent, secret=('AUTH', 'falsch'))
        self.assertIn('NEG NO auth', wire)
        self.assertEqual(self.drafts, [])
        self.assertNotIn(PW, ' '.join(wire))

    def test_not_ascii_is_proto(self):
        c, sent = self.box()
        c.cli_exec(b'FWDNEG 1\r')
        hello = self.lines(sent)[0]
        self.assertTrue(hello.startswith('NEG HELLO 1 '))
        c.cli_exec(b'NEG AUTH \xe4\xf6\r')
        self.assertEqual(self.lines(sent), ['NEG NO proto'])

    def test_lines_in_pieces(self):
        c, sent = self.box()
        c.cli_exec(b'FWDNEG 1\r')
        challenge = self.lines(sent)[0].split()[3]
        answer = f'NEG AUTH {md5_response(challenge, PW)}\r'.encode()
        c.cli_exec(answer[:10])
        self.assertEqual(self.lines(sent), [])
        c.cli_exec(answer[10:])
        self.assertEqual(self.lines(sent), ['NEG AUTH OK'])

    def test_timeout_by_cron_and_cleanup_frees_call(self):
        c, sent = self.box()
        c.cli_exec(b'FWDNEG 1\r')
        self.lines(sent)
        self.assertEqual(self.env['busy'], {A})
        with mock.patch('cli.cli_frontends.cliBOX.time.time', return_value=time.time() + fn.STEP_S + 5):
            c.cli_cron()
        self.assertIn('NEG NO timeout', self.lines(sent))
        self.assertEqual(self.env['busy'], set())

    def test_cleanup_frees_call(self):
        c, sent = self.box()
        c.cli_exec(b'FWDNEG 1\r')
        c.cli_conn_cleanup()
        self.assertEqual(self.env['busy'], set())

    def test_first_contact_menu_takes_fwdneg(self):
        # TESTBBS>BBS-59 N3: an unknown box gets the language menu (state 9) and answers with FWDNEG
        c, sent = self.box()
        c._user_db_ent.bbs_newUser = False      # _s0 cleared it when it sent the menu
        c.change_cli_state(9)
        c._s9_state = 0
        a, wire = self.talk(c, sent)
        self.assertEqual(a.state, fn.S_DONE)
        self.assertEqual(len(self.drafts), 1)
        self.assertFalse(c._user_db_ent.bbs_newUser)    # TESTBBS>BBS-63: no 'first connection' PN per try
        self.assertEqual(c._s9_state, 0)

    def test_first_contact_menu_answer_untouched(self):
        c, sent = self.box()
        c.change_cli_state(9)
        c._s9_state = 0
        c._raw_input = b'1\r'
        c._s9()
        self.assertIsNone(c._fwdneg)
        self.assertNotEqual(c.state_index, c._FWDNEG_STATE)

    def test_n1_side_stop_of_the_entry_does_not_end_the_negotiation(self):
        # TESTBBS>BBS-65 N1: with a side stop in the UserDB entry the pager set the state back to 1 after the first
        # answer; the offer lines went to _s1 and the negotiation hung (only on the real box, entries have one)
        for lines in (1, 3, 20):
            with self.subTest(side_stop=lines):
                c, sent = self.box()
                c._user_db_ent.cli_sidestop = lines
                a, wire = self.talk(c, sent)
                self.assertEqual(a.state, fn.S_DONE, wire)
                self.assertEqual(len(self.drafts), 1)
                self.drafts.clear()
                self.env['busy'].clear()

    def test_n1_side_stop_from_the_first_contact_menu(self):
        c, sent = self.box()
        c._user_db_ent.cli_sidestop = 5
        c.change_cli_state(9)
        c._s9_state = 0
        a, wire = self.talk(c, sent)
        self.assertEqual(a.state, fn.S_DONE, wire)

    def test_normal_command_untouched(self):
        c, sent = self.box()
        c._raw_input = b'L\r'
        self.assertFalse(c._fwdneg_start())
        self.assertIsNone(c._fwdneg)


if __name__ == '__main__':
    unittest.main()
