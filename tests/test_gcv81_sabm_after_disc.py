"""
GCV-81 (TESTWACHE bisect, KOORDINATION): a station connects again right after its DISC - the ended link's object
still waited for its cleanup (state 1/0), the SABM was taken on it: UA, but the old CLI in its old state, no C text,
no prompt (test_cli_states_newuser_tw, second connect after the registration). Now the SABM builds a new connection
(AX25Port._ended_link_gone). Counter-check: connect again after a pause, as before. Forms mock and real of
tests/cli_states_harness.py (the mock-up sends the SABM at once after the UA of the DISC).
"""
import time
import unittest

from cli_states_harness import PairCase, form_classes, BOX_CALL, NODE_CALL


class _Again(PairCase):
    USERS = {'MD1TGA': {}, 'MD1TGB': {}, 'MD1TGC': {}, 'MD1TGD': {}, 'MD1TGE': {}, 'MD1TGF': {}}

    def _again(self, call, dest, pause=0.0, times=3):
        s = self.pair.connect(call, dest)
        s.cmd('OP')
        for _i in range(times):
            s.disc()
            time.sleep(pause)
            s = self.pair.connect(call, dest)       # its C text and the prompt, or AssertionError
            self.assertEqual(self.pair.srv_state(call, dest), 1)
            s.cmd('OP')
        s.disc()

    def test_box_at_once(self):
        self._again('MD1TGA', BOX_CALL)

    def test_node_at_once(self):
        self._again('MD1TGB', NODE_CALL)

    def _no_carry(self, call, dest, tail: bytes, first: bytes):
        """ KOORDINATION: a half line (or the CR of a CR LF) at the end of a session never reaches the next one -
            the new connection has its own CLI """
        s = self.pair.connect(call, dest)
        s.send(tail, eol=b'')
        time.sleep(0.3)
        s.disc()
        s = self.pair.connect(call, dest)
        s.send(first, eol=b'')
        ans = s.expect(r'P[^\r]*\r(?:.|\r)*?' + r'>')
        self.assertNotIn('No side stop', ans)          # 'O' + 'P' of the old session joined: the OP command
        s.disc()

    def test_half_line_stays_in_its_session(self):
        self._no_carry('MD1TGE', BOX_CALL, b'O', b'P\r')

    def test_half_line_node(self):
        self._no_carry('MD1TGF', NODE_CALL, b'O', b'P\r')

    def test_box_after_a_pause(self):
        """ counter-check: as before """
        self._again('MD1TGC', BOX_CALL, pause=2.0, times=1)

    def test_node_after_a_pause(self):
        self._again('MD1TGD', NODE_CALL, pause=2.0, times=1)


globals().update(form_classes(_Again, forms=('mock', 'real')))

if __name__ == '__main__':
    unittest.main()
