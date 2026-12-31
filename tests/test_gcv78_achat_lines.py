"""
GCV-78 (TESTWACHE>CORE-19, KOORDINATION>CORE-293; rest of GCV-44/48): in the APRS chat (CLI state 10) the lines of
one frame are one input each - achat.txt 'Eingegebene Zeilen gehen als APRS-Nachricht hinaus', '//Q' ends the chat.
Before 'hallo' CR '//Q' CR was ONE message 'hallo //Q' and the user stayed in the chat. Rule of 6c7094bdb: a half
line waits for its end over the frame border, at most max_frame_lines per frame; the line that leaves the chat gives
the rest of the frame to the command state, line by line. Counter-checks: one line per frame as before, text only
stays in the chat. Forms mock and real of tests/cli_states_harness.py; calls MD<n>xxx.
"""
import unittest

from cli_states_harness import PairCase, form_classes, NODE_CALL, PROMPT

USERS = ('MD1TCA', 'MD1TCB', 'MD1TCC', 'MD1TCD', 'MD1TCE')


def grant(_cfg):
    """ setup hook of S: ACHAT sends on the air - the level 'basic' (not in 'guest') """
    from UserDB.rights_manager import set_rights_level
    for call in USERS:
        err = set_rights_level(call, 'basic')
        assert not err, (call, err)


class _Lines(PairCase):
    USERS = {c: {} for c in USERS}
    S_CFG = {'hook': 'test_gcv78_achat_lines:grant'}

    def _achat(self, call):
        s = self.pair.connect(call, NODE_CALL)
        s.send('ACHAT MD2XYZ')
        s.expect(r'//EXIT[^\r]*\r')
        self.assertEqual(self.pair.wait_srv_state(call, 10, NODE_CALL), 10)
        return s

    def test_text_and_quit_in_one_frame(self):
        s = self._achat('MD1TCA')
        s.send(b'hallo\r//Q\r', eol=b'')
        s.expect(PROMPT[NODE_CALL])
        self.assertEqual(self.pair.wait_srv_state('MD1TCA', 1, NODE_CALL), 1)
        s.disc()

    def test_half_line_waits(self):
        s = self._achat('MD1TCB')
        s.send(b'hal', eol=b'')
        s.send(b'lo\r//Q\r', eol=b'')
        s.expect(PROMPT[NODE_CALL])
        self.assertEqual(self.pair.wait_srv_state('MD1TCB', 1, NODE_CALL), 1)
        s.disc()

    def test_rest_runs_in_the_command_state(self):
        """ '//Q' and a command behind it in the same frame: the command runs after the chat """
        s = self._achat('MD1TCC')
        s.send(b'//Q\rOP\r', eol=b'')
        s.expect(r'OP :')
        self.assertEqual(self.pair.wait_srv_state('MD1TCC', 1, NODE_CALL), 1)
        s.disc()

    def test_one_line_per_frame(self):
        """ counter-check: as before """
        s = self._achat('MD1TCD')
        s.send('hallo')
        s.send('//Q')
        s.expect(PROMPT[NODE_CALL])
        self.assertEqual(self.pair.wait_srv_state('MD1TCD', 1, NODE_CALL), 1)
        s.disc()

    def test_text_lines_stay_in_the_chat(self):
        """ counter-check (mock): two text lines in one frame - still in the chat. In the real form the PoPT
            terminal of U joins them with the '//Q' after them into one frame: there a target too """
        s = self._achat('MD1TCE')
        s.send(b'eins\rzwei\r', eol=b'')
        self.assertEqual(self.pair.wait_srv_state('MD1TCE', 10, NODE_CALL), 10)
        s.send('//Q')
        s.expect(PROMPT[NODE_CALL])
        s.disc()


globals().update(form_classes(_Lines, forms=('mock', 'real')))

if __name__ == '__main__':
    unittest.main()
