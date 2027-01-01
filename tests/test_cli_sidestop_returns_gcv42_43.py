"""
GCV-42 / GCV-43 (TESTWACHE>KOORDINATION-470, KOORDINATION>CORE-283), measured against the help op.txt and the
handbook (OP: "Return zeigt die nächste Seite, O den Rest ohne Stopp, A bricht ab ... Jede andere Eingabe beendet
den Stopp (der Rest der Ausgabe entfällt) und läuft als Befehl"), spec doc/specs/cli_sidestop.md.

GCV-43: Returns only, several in one frame, at the stop: one page per Return - never the rest of the output
dropped. Counter-checks: one Return still one page; more Returns than pages end at the prompt without an extra
answer; Returns with a command behind them in the same frame still end the stop and run the command (NB12.01).
GCV-42: A at the prompt of the box over the node (local link, a NET/ROM L4 session): an answer, no AttributeError.
Counter-check: A in the stop over the node still aborts the output.
Forms mock, real and delay of tests/cli_states_harness.py (the real path: two PoPT instances over AXIP).
"""
import re
import unittest

from cli_states_harness import PairCase, form_classes, NODE_CALL, BOX_CALL, PROMPT, OP_PROMPT
from test_cli_states_paging_tw import ANY_OP, _plain

N = 5
TB = 'AttributeError'


class _Returns(PairCase):
    USERS = {'MD1TRA': {'op': 0}, 'MD1TRB': {'op': N}, 'MD1TRC': {'op': N}, 'MD1TRD': {'op': N},
             'MD1TRE': {'op': N}, 'MD1TRF': {'op': N}, 'MD1TRG': {'op': N}, 'MD1TRH': {'op': 0}}
    ref = None

    def _ref_help(self) -> str:
        if self.__class__.ref is None:
            s = self.pair.connect('MD1TRA', NODE_CALL)
            ans = s.cmd('HELP ALL', t=60)
            self.assertNotRegex(ans, ANY_OP)
            self.assertGreater(ans.count('\r'), 8 * N, 'HELP ALL too short')
            self.__class__.ref = _plain(ans)
            s.disc()
            self.pair.srv_gone('MD1TRA')
        return self.__class__.ref

    def _pages(self, s, text: str) -> str:
        for _i in range(200):
            if re.search(PROMPT[s.prompt_call] + r'$', text):
                return text
            s.send('')
            text += s.expect(ANY_OP + '|' + PROMPT[s.prompt_call])
        self.fail('no end of the pages')

    def _tb_count(self) -> int:
        """ AttributeErrors in the whole logs of both instances (logs() keeps only their tails) """
        return sum(a.log().count(TB) for a in (self.pair.u, self.pair.s) if a)

    def setUp(self):
        self._tb_before = self._tb_count()

    def _no_traceback(self):
        """ none in THIS test (the instances live for the class: an earlier test's error stays in the log) """
        self.assertEqual(self._tb_count(), self._tb_before, self.pair.logs())

    # ---- GCV-43
    def test_three_returns_in_one_frame_three_pages(self):
        ref = self._ref_help()
        s = self.pair.connect('MD1TRB', NODE_CALL)
        s.send('HELP ALL')
        first = s.expect(OP_PROMPT)
        s.send(b'\r\r\r', eol=b'')
        more = s.expect('(?:' + ANY_OP + '.*?){3}')
        self.assertEqual(len(re.findall(ANY_OP, more)), 3, more)
        self.assertEqual(self.pair.wait_srv_state('MD1TRB', 7, NODE_CALL), 7)
        self.assertEqual(_plain(self._pages(s, first + more)), ref)
        self._no_traceback()
        s.disc()

    def test_one_return_one_page(self):
        """ counter-check: one Return, one page (unchanged) """
        s = self.pair.connect('MD1TRC', NODE_CALL)
        s.send('HELP ALL')
        s.expect(OP_PROMPT)
        s.send('')
        page = s.expect(ANY_OP)
        self.assertEqual(page[:re.search(ANY_OP, page).start()].count('\r'), N, page)
        self.assertEqual(self.pair.wait_srv_state('MD1TRC', 7, NODE_CALL), 7)
        s.send('A')
        s.disc()

    def test_more_returns_than_pages(self):
        """ the rest comes, then the prompt once - the spare Returns are no empty commands behind it """
        ref = self._ref_help()
        s = self.pair.connect('MD1TRD', NODE_CALL)
        s.send('HELP ALL')
        first = s.expect(OP_PROMPT)
        pages = ref.count('\r') // N + 1
        self.assertLess(pages + 2, 50, 'one frame (PacLen) for all the Returns')
        s.send(b'\r' * (pages + 2), eol=b'')
        rest = s.expect(PROMPT[NODE_CALL] + r'$', t=60)
        self.assertEqual(_plain(first + rest), ref)
        self.assertEqual(self.pair.wait_srv_state('MD1TRD', 1, NODE_CALL), 1)
        self.assertIn('OP :', s.cmd('OP %d' % N))
        self._no_traceback()
        s.disc()

    def test_returns_and_command_in_one_frame(self):
        """ counter-check NB12.01: not Returns only - the stop ends, the rest is dropped, the command runs """
        s = self.pair.connect('MD1TRE', NODE_CALL)
        s.send('HELP ALL')
        s.expect(OP_PROMPT)
        ans = s.cmd(b'\r\rOP %d' % N)
        self.assertIn('OP :', ans)
        self.assertNotRegex(ans, ANY_OP)
        self.assertEqual(self.pair.srv_state('MD1TRE', NODE_CALL), 1)
        s.disc()

    # ---- GCV-42
    def test_box_via_node_a_at_prompt(self):
        s = self.pair.via_node('MD1TRF')
        s.cmd('A')
        self.assertRegex(s.cmd('OP'), 'OP :')
        self._no_traceback()
        s.disc()

    def test_box_via_node_a_in_stop_aborts(self):
        """ counter-check: A while output waits (over the node) still aborts it """
        s = self.pair.via_node('MD1TRG')
        s.send('HELP ALL')
        s.expect(OP_PROMPT)
        ans = s.cmd('A')
        self.assertNotRegex(ans, ANY_OP)
        self.assertLess(len(ans), 200, ans)
        self.assertEqual(self.pair.wait_srv_state('MD1TRG', 1, BOX_CALL), 1)
        self._no_traceback()
        s.disc()

    def test_node_a_at_prompt(self):
        """ counter-check: A at the prompt of the node itself (AX.25 connection) as before """
        s = self.pair.connect('MD1TRH', NODE_CALL)
        s.cmd('A')
        self.assertRegex(s.cmd('OP'), 'OP :')
        self._no_traceback()
        s.disc()


globals().update(form_classes(_Returns))

if __name__ == '__main__':
    unittest.main()
