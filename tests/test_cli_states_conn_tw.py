"""
TESTWACHE-207 (standard test, every full run): CLI states 0 (C text), 1 (commands) and 4 (onward connect, C) seen
by the user at the other end of a real link - in the three forms of tests/cli_states_harness.py (mock-up = full
duplex without TXD/T2, real AXIP over localhost with the smallest timings, AXIP with delay). Help: data/help/de
connect.txt ("Eine Zeile während des Aufbaus bricht ihn ab und läuft als Befehl; eine Leerzeile bricht nur ab"),
quit.txt. Each test uses its own user call, so a session never carries over.
"""
import re
import socket
import unittest

from cli_states_harness import PairCase, form_classes, BOX_CALL, NODE_CALL, PROMPT

DEAD = 'MD9NIX'                     # a station at S whose AXIP address swallows every frame (a connect never ends)
SID_BOX = r'\[PoPTBOX-[^\]]+\]'
SID_NODE = r'\{PoPTNode-[^}]+\}'
UNKNOWN = 'XYZZY'


def _count(regex: str, text: str) -> int:
    return len(re.findall(regex, text))


class _Conn(PairCase):
    USERS = {'MD1TCA': {}, 'MD1TCB': {}, 'MD1TCC': {}, 'MD1TCD': {}, 'MD1TCE': {}, 'MD1TCF': {},
             'MD1TCG': {}, 'MD1TCH': {}, 'MD1TCI': {}}
    sink = None

    @classmethod
    def setUpClass(cls):
        if cls.FORM:
            cls.sink = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            cls.sink.bind(('127.0.0.1', 0))
            cls.S_AXIP = {DEAD: cls.sink.getsockname()[1]}
        super().setUpClass()

    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        if cls.sink is not None:
            cls.sink.close()

    # ---- state 0 / 1
    def test_box_ctext_order(self):
        """ SID, C text, exactly one prompt; a command then: its answer and one prompt, nothing twice """
        s = self.pair.connect('MD1TCA', BOX_CALL)
        self.assertRegex(s.ctext, r'^' + SID_BOX)
        self.assertEqual(_count(SID_BOX, s.ctext), 1, s.ctext)
        self.assertEqual(_count(PROMPT[BOX_CALL], s.ctext), 1, s.ctext)
        ans = s.cmd(UNKNOWN)
        self.assertEqual(_count(PROMPT[BOX_CALL], ans), 1, ans)
        self.assertNotRegex(ans, SID_BOX)
        self.assertEqual(self.pair.srv_state('MD1TCA', BOX_CALL), 1)
        s.cmd('Q', until=r'Connect duration[^\r]*\r')
        self.assertTrue(s.wait_gone(), 'box did not end the link after Q')
        self.assertTrue(self.pair.srv_gone('MD1TCA'))
        self.assertEqual(_count(PROMPT[BOX_CALL], s.all_text()), 2, s.all_text())

    def test_node_ctext_order(self):
        s = self.pair.connect('MD1TCB', NODE_CALL)
        self.assertRegex(s.ctext, r'^' + SID_NODE)
        self.assertEqual(_count(PROMPT[NODE_CALL], s.ctext), 1, s.ctext)
        ans = s.cmd('OP')
        self.assertIn('OP :', ans)
        self.assertEqual(_count(PROMPT[NODE_CALL], ans), 1, ans)
        s.send('Q')
        self.assertTrue(s.wait_gone(), 'node did not end the link after Q')
        self.assertTrue(self.pair.srv_gone('MD1TCB'))

    def test_type_before_ctext(self):
        """ the user types at once after the UA (hard case): C text first, then the answer, one prompt each """
        s = self.pair.open('MD1TCC', NODE_CALL)
        s.send('OP')
        text = s.expect(r'OP :[^\r]*\r[^>]*' + PROMPT[NODE_CALL])
        self.assertRegex(text, r'^' + SID_NODE)
        self.assertLess(text.index('}'), text.index('OP :'))
        s.send(UNKNOWN)
        s.expect(PROMPT[NODE_CALL])
        total = s.all_text()
        self.assertEqual(_count(SID_NODE, total), 1, total)
        self.assertEqual(_count(PROMPT[NODE_CALL], total), 3, total)
        s.disc()
        self.assertTrue(self.pair.srv_gone('MD1TCC'))

    def test_lines_in_one_frame(self):
        """ three command lines in one frame: three answers in order, one prompt each """
        s = self.pair.connect('MD1TCD', NODE_CALL)
        s.send(b'OP\rOP 7\rOP\r', eol=b'')
        text = s.expect(r'No side stop[^>]*>[^>]*7[^>]*>[^>]*No side stop[^\r]*\r[^>]*' + PROMPT[NODE_CALL])
        self.assertEqual(_count(PROMPT[NODE_CALL], text), 3, text)
        self.assertNotIn('OP :', s.cmd(UNKNOWN))
        s.disc()
        self.assertTrue(self.pair.srv_gone('MD1TCD'))

    def test_disc_during_output_then_clean(self):
        """ the user ends the link while a long answer still runs; the next link of the call starts fresh in 0/1 """
        s = self.pair.connect('MD1TCE', NODE_CALL)
        s.send('HELP ALL')
        s.expect(r'Help|HELP')
        s.disc()
        self.assertTrue(s.wait_gone())
        self.assertTrue(self.pair.srv_gone('MD1TCE'), self.pair.srv_clis())
        s2 = self.pair.connect('MD1TCE', NODE_CALL)
        self.assertRegex(s2.ctext, r'^' + SID_NODE)
        self.assertEqual(self.pair.srv_state('MD1TCE', NODE_CALL), 1)
        self.assertIn('OP :', s2.cmd('OP'))
        s2.disc()
        self.assertTrue(self.pair.srv_gone('MD1TCE'))

    def test_node_way_box_and_back(self):
        """ node way: C to the box, the box text, Q there: back at the node with its prompt """
        s = self.pair.via_node('MD1TCF')
        self.assertIn('*** Connected to ' + BOX_CALL, s.ctext)
        self.assertRegex(s.ctext, SID_BOX)
        self.assertEqual(_count(PROMPT[BOX_CALL], s.ctext), 1, s.ctext)
        self.assertEqual(self.pair.srv_state('MD1TCF', BOX_CALL), 1)
        s.cmd(UNKNOWN)
        s.send('Q')
        s.prompt_call = NODE_CALL
        back = s.expect(r'Reconnected to ' + NODE_CALL + r'[^>]*' + PROMPT[NODE_CALL])
        self.assertEqual(_count(PROMPT[NODE_CALL], back), 1, back)
        self.assertIn('OP :', s.cmd('OP'))
        self.assertEqual(self.pair.srv_state('MD1TCF', NODE_CALL), 1)
        s.disc()
        self.assertTrue(self.pair.srv_gone('MD1TCF'))

    # ---- state 4
    def _dead_connect(self, call):
        s = self.pair.connect(call, NODE_CALL)
        s.send('C %s 0' % DEAD)
        st = self.pair.wait_srv_state(call, 4, NODE_CALL)
        self.assertEqual(st, 4, '%s %r' % (self.pair.srv_clis(), s.rest()))
        return s

    def _dead_gone(self):
        end = [c for c in self.pair.srv_clis(dest=DEAD)]
        return not end

    def _wait_dead_gone(self):
        import time
        stop = time.monotonic() + 15
        while time.monotonic() < stop:
            if self._dead_gone():
                return True
            time.sleep(0.1)
        return False

    def test_c_empty_line_aborts(self):
        s = self._dead_connect('MD1TCG')
        s.send('')
        s.expect(PROMPT[NODE_CALL])
        self.assertEqual(self.pair.wait_srv_state('MD1TCG', 1, NODE_CALL), 1)
        self.assertTrue(self._wait_dead_gone(), self.pair.srv_clis())
        self.assertIn('OP :', s.cmd('OP'))
        s.disc()
        self.assertTrue(self.pair.srv_gone('MD1TCG'))

    def test_c_other_command_aborts_and_runs(self):
        s = self._dead_connect('MD1TCH')
        ans = s.cmd('OP', until=r'OP :[^\r]*\r[^>]*' + PROMPT[NODE_CALL])
        self.assertIn('No side stop', ans)
        self.assertEqual(self.pair.wait_srv_state('MD1TCH', 1, NODE_CALL), 1)
        self.assertTrue(self._wait_dead_gone(), self.pair.srv_clis())
        s.disc()
        self.assertTrue(self.pair.srv_gone('MD1TCH'))

    def test_c_user_disc_during_setup(self):
        s = self._dead_connect('MD1TCI')
        s.disc()
        self.assertTrue(s.wait_gone())
        self.assertTrue(self.pair.srv_gone('MD1TCI'), self.pair.srv_clis())
        self.assertTrue(self._wait_dead_gone(), self.pair.srv_clis())
        s2 = self.pair.connect('MD1TCI', NODE_CALL)
        self.assertEqual(self.pair.srv_state('MD1TCI', NODE_CALL), 1)
        s2.disc()


globals().update(form_classes(_Conn))

if __name__ == '__main__':
    unittest.main()
