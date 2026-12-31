"""
TESTWACHE-207 (standard test, every full run): CLI state 7, the side stop (paging), seen by the user at the other
end of a real link, in the three forms of tests/cli_states_harness.py. Help data/help/de/op.txt: "Return =
nächste Seite, O = Rest ohne Stopp, A = Abbruch. In Mail-Listen: Return = nächste Seite, R <nr> = lesen, A =
Abbruch. Ohne Zahl: Seitenstopp aus." Spec doc/specs/cli_sidestop.md; NB12.01: any other line ends the stop and
runs as a command. Pages: the lines of the output cut after OP lines (cliMain._send_out_sidestop), the pages
together are exactly the output without a stop (nothing lost, nothing twice).
"""
import re
import unittest

from cli_states_harness import PairCase, form_classes, BOX_CALL, NODE_CALL, PROMPT, OP_PROMPT, OP_PROMPT_MAIL

ANY_OP = r' # \(A\)=[^\r]*-->'
N = 5


def _plain(text: str) -> str:
    """ the pages without the stop prompts, prompt times blanked """
    return re.sub(r'\d\d:\d\d:\d\d', 'hh:mm:ss', re.sub(ANY_OP, '', text))


class _Paging(PairCase):
    USERS = {'MD1TPA': {'op': 0}, 'MD1TPB': {'op': N}, 'MD1TPC': {'op': N}, 'MD1TPD': {'op': N},
             'MD1TPE': {'op': N}, 'MD1TPF': {'op': N}, 'MD1TPG': {'op': 4}, 'MD1TPH': {'op': N},
             'MD1TPI': {'op': N}, 'MD1TPJ': {'op': N}, 'MD1TPK': {'op': N}, 'MD1TPL': {'op': N},
             'MD1TPM': {'op': 0}, 'MD1TPN': {'op': N}, 'MD1TPO': {'op': N}, 'MD1TPQ': {'op': 0},
             'MD1TPR': {'op': N}}
    ref = None

    def _ref_help(self) -> str:
        """ HELP ALL at the node without a stop (user with OP 0), the reference text """
        if self.__class__.ref is None:
            s = self.pair.connect('MD1TPA', NODE_CALL)
            ans = s.cmd('HELP ALL', t=60)
            self.assertNotRegex(ans, ANY_OP)
            self.assertGreater(ans.count('\r'), 4 * N, 'HELP ALL too short for paging')
            self.__class__.ref = _plain(ans)
            s.disc()
            self.pair.srv_gone('MD1TPA')
        return self.__class__.ref

    def _pages(self, s, first: str, key: str = '') -> str:
        """ Return (or key) after each stop up to the prompt; all text from the first page on """
        text = first
        for _i in range(200):
            if re.search(PROMPT[s.prompt_call] + r'$', text):
                return text
            s.send(key)
            text += s.expect(ANY_OP + '|' + PROMPT[s.prompt_call])
        self.fail('no end of the pages')

    def _first_page(self, s, cmd='HELP ALL', mail=False) -> str:
        s.send(cmd)
        return s.expect(OP_PROMPT_MAIL if mail else OP_PROMPT)

    def _page_lines(self, page: str) -> int:
        """ lines of one page: the CRs in front of the stop prompt (one per line, the prompt brings its own) """
        return page[:re.search(ANY_OP, page).start()].count('\r')

    # ---- page length, Return, nothing lost
    def test_return_pages_whole_text(self):
        ref = self._ref_help()
        s = self.pair.connect('MD1TPB', NODE_CALL)
        first = self._first_page(s)
        self.assertEqual(self.pair.srv_state('MD1TPB', NODE_CALL), 7)
        self.assertEqual(self._page_lines(first), N, first)
        text = self._pages(s, first)
        pages = re.split(ANY_OP, text)
        for p in pages[1:-1]:
            self.assertEqual(p.count('\r'), N, repr(p))
        self.assertEqual(_plain(text), ref)
        self.assertEqual(self.pair.srv_state('MD1TPB', NODE_CALL), 1)
        s.disc()

    def test_page_length_from_user_db(self):
        """ OP 4 stored in the user's entry at S: pages of 4 lines without typing OP """
        s = self.pair.connect('MD1TPG', NODE_CALL)
        first = self._first_page(s)
        self.assertEqual(self._page_lines(first), 4, first)
        s.send('A')
        s.expect(PROMPT[NODE_CALL])
        s.disc()

    def test_op_command_sets_length(self):
        s = self.pair.connect('MD1TPM', NODE_CALL)
        self.assertIn('7', s.cmd('OP 7'))
        first = self._first_page(s)
        self.assertEqual(self._page_lines(first), 7, first)
        s.send('A')
        s.expect(PROMPT[NODE_CALL])
        s.disc()

    # ---- A / O
    def test_a_aborts(self):
        s = self.pair.connect('MD1TPC', NODE_CALL)
        self._first_page(s)
        ans = s.cmd('A')
        self.assertNotRegex(ans, ANY_OP)
        self.assertLess(len(ans), 200, 'text of the help after A: %r' % ans)
        self.assertEqual(self.pair.srv_state('MD1TPC', NODE_CALL), 1)
        self.assertIn('OP :', s.cmd('OP %d' % N))
        s.disc()

    def test_o_rest_without_stop(self):
        ref = self._ref_help()
        s = self.pair.connect('MD1TPD', NODE_CALL)
        first = self._first_page(s)
        rest = s.cmd('O', t=60)
        self.assertNotRegex(rest, ANY_OP)
        self.assertEqual(_plain(first + rest), ref)
        self.assertEqual(self.pair.srv_state('MD1TPD', NODE_CALL), 1)
        s.disc()

    # ---- NB12.01: another command
    def test_other_command_ends_stop_and_runs(self):
        s = self.pair.connect('MD1TPE', NODE_CALL)
        self._first_page(s)
        ans = s.cmd('OP %d' % N)
        self.assertIn('OP :', ans)
        self.assertNotRegex(ans, ANY_OP)
        self.assertNotIn('HELP <cmd>', ans, 'rest of the help after another command')
        self.assertEqual(self.pair.srv_state('MD1TPE', NODE_CALL), 1)
        s.disc()

    # ---- off
    def test_op_off(self):
        ref = self._ref_help()
        s = self.pair.connect('MD1TPF', NODE_CALL)
        self.assertIn('No side stop', s.cmd('OP'))
        ans = s.cmd('HELP ALL', t=60)
        self.assertNotRegex(ans, ANY_OP)
        self.assertEqual(_plain(ans), ref)
        self.assertIn('OP :', s.cmd('OP 0'))
        ans = s.cmd('HELP ALL', t=60)
        self.assertNotRegex(ans, ANY_OP)
        s.disc()

    # ---- hard case: the user types while the page still comes
    def test_return_typed_at_once(self):
        """ HELP ALL and two Returns sent at once behind it (full duplex, no wait): pages 1-3, nothing lost """
        ref = self._ref_help()
        s = self.pair.connect('MD1TPH', NODE_CALL)
        s.send('HELP ALL')
        s.send('')
        s.send('')
        text = s.expect('(?:' + ANY_OP + '.*){3}')
        self.assertEqual(self.pair.wait_srv_state('MD1TPH', 7, NODE_CALL), 7)
        text = self._pages(s, text)
        self.assertEqual(_plain(text), ref)
        s.disc()

    def test_command_and_returns_in_one_frame(self):
        """ b'HELP ALL\\r\\r' in one frame: the second line is a Return at the stop (TNN: one line each) """
        ref = self._ref_help()
        s = self.pair.connect('MD1TPI', NODE_CALL)
        s.send(b'HELP ALL\r\r', eol=b'')
        text = s.expect('(?:' + ANY_OP + '.*){2}')
        text = self._pages(s, text)
        self.assertEqual(_plain(text), ref)
        s.disc()

    @unittest.expectedFailure   # KNOWN GCV-43 (B207-2): b'\\r\\r' at the stop drops the rest (_s7: raw_input in eol)
    def test_two_returns_in_one_frame(self):
        """ at the stop b'\\r\\r' in one frame (a terminal that joins two Returns, as PoPT itself does): two
        pages - op.txt 'Return = nächste Seite'; never the rest of the output thrown away """
        ref = self._ref_help()
        s = self.pair.connect('MD1TPO', NODE_CALL)
        first = self._first_page(s)
        s.send(b'\r\r', eol=b'')
        text = first + s.expect(ANY_OP + '|' + PROMPT[NODE_CALL])
        text = self._pages(s, text)
        self.assertEqual(_plain(text), ref)
        s.disc()

    def test_box_first_l_lists_new_mails(self):
        """ l.txt: L lists the own PN new since the last L; the first L after the start lists all """
        self._seed('MD1TPQ', 3, 1)
        s = self.pair.connect('MD1TPQ', BOX_CALL)
        lst = s.cmd('L', until=ANY_OP + '|' + PROMPT[BOX_CALL])
        self.assertEqual(len(set(re.findall(r'T207 page MD1TPQ (\d+)', lst))), 3, lst)
        self.assertNotRegex(s.cmd('L'), r'T207 page MD1TPQ')
        s.disc()

    @unittest.expectedFailure   # KNOWN GCV-42 (B207-3): LocalLinkSession has no is_prp_opt_id_in_tx_buff
    def test_box_via_node_a_at_prompt(self):
        """ box over the node (local link): A with nothing to stop - an answer (prompt), the CLI goes on """
        s = self.pair.via_node('MD1TPR')
        s.cmd('A')
        self.assertRegex(s.cmd('OP'), 'OP :')
        s.disc()

    # ---- disconnect in the stop
    def test_disc_in_stop_then_clean(self):
        s = self.pair.connect('MD1TPJ', NODE_CALL)
        self._first_page(s)
        s.disc()
        self.assertTrue(s.wait_gone())
        self.assertTrue(self.pair.srv_gone('MD1TPJ'), self.pair.srv_clis())
        s2 = self.pair.connect('MD1TPJ', NODE_CALL)
        self.assertNotRegex(s2.ctext, ANY_OP)
        self.assertEqual(self.pair.srv_state('MD1TPJ', NODE_CALL), 1)
        ans = s2.cmd('OP %d' % N)
        self.assertIn('OP :', ans)
        self.assertNotIn('HELP <cmd>', ans, 'old pages after the new connect')
        s2.disc()

    # ---- box: mail list (R) and reading a long mail
    def _seed(self, to, n, lines):
        return self.pair.mails(to, n, lines, subject='T207 page ' + to)

    def test_box_mail_list_pages(self):
        self._seed('MD1TPK', 12, 2)
        s = self.pair.connect('MD1TPK', BOX_CALL)
        first = self._first_page(s, 'LM', mail=True)
        self.assertEqual(self.pair.srv_state('MD1TPK', BOX_CALL), 7)
        text = self._pages(s, first)
        subjects = re.findall(r'T207 page MD1TPK (\d+)', text)
        self.assertEqual(sorted(int(x) for x in subjects), list(range(12)), text)
        self.assertEqual(self.pair.srv_state('MD1TPK', BOX_CALL), 1)
        # R <nr> at the stop of the list reads that mail
        first = self._first_page(s, 'LM', mail=True)
        nr = re.findall(r'^\s*(\d+)\s', first.replace('\r', '\n'), re.M)
        self.assertTrue(nr, first)
        ans = s.cmd('R %s' % nr[-1], until=r'From +: MD3TSE')
        self.assertNotIn('not found', ans)
        s.send('A')
        s.disc()

    def test_box_read_long_mail_pages(self):
        self._seed('MD1TPL', 1, 30)
        s = self.pair.connect('MD1TPL', BOX_CALL)
        lst = s.cmd('LM', until=OP_PROMPT_MAIL + '|' + PROMPT[BOX_CALL])
        if re.search(ANY_OP, lst):
            lst = self._pages(s, lst)
        nr = re.findall(r'^\s*(\d+)\s', lst.replace('\r', '\n'), re.M)
        self.assertTrue(nr, lst)
        first = self._first_page(s, 'R %s' % nr[0])
        text = self._pages(s, first)
        body = re.findall(r'mail 0 line (\d+)\r', text)
        self.assertEqual([int(x) for x in body], list(range(30)), text)
        s.disc()

    def test_box_via_node_list_pages(self):
        self._seed('MD1TPN', 12, 2)
        s = self.pair.via_node('MD1TPN')
        first = self._first_page(s, 'LM', mail=True)
        text = self._pages(s, first)
        self.assertEqual(len(set(re.findall(r'T207 page MD1TPN (\d+)', text))), 12, text)
        s.send('A')
        s.disc()
        self.assertTrue(self.pair.srv_gone('MD1TPN'))


globals().update(form_classes(_Paging, forms=('mock',)))   # real / delay: test_cli_states_paging_forms_tw

if __name__ == '__main__':
    unittest.main()
