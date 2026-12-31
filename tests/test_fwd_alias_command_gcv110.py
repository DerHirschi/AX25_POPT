import cli  # noqa: F401
"""
GCV-110 (KOORDINATION>CORE-305, user 31.12.): a node with an alias command (ALIAS BOX = 'C MD2BBS') takes the bare
word 'BOX', no C. A line of ours of one word opens a WEAK expectation (target unknown, the short command window of
rule 6; the node's command list is unknown, so any word counts). It takes only answers with node prefix or '***'
(no bare 'Connected to', 7a), and the hop only when the prompt of the call (or its learnt prompt, 7e) confirms the
answer, else 'nicht eindeutig'. A confirmed pair word -> call is learnt per node: the next 'BOX' there is a known
assignment (as GCV-107). An error answer of the node ('Invalid command', '?') ends the weak expectation.
"""
import unittest
from unittest import mock

from ax25.ax25_l3 import ax25Connection
from fwd_connect_matrix import Link, START, own_calls


class Weak(unittest.TestCase):
    def setUp(self):
        for p in (mock.patch.object(ax25Connection, 'LOG_BOOK'), own_calls()):
            p.start()
            self.addCleanup(p.stop)

    def test_box_confirmed_and_learnt(self):
        link = Link()
        link.send('BOX')
        link.rx(b'*** connected to MD2BBB\r')
        self.assertEqual(link.call(), START)
        link.rx(b'[PoPT-2.1-H$]\rMD2BBB> ')
        self.assertEqual((link.call(), link.stack()), ('MD2BBB', [START]))
        self.assertTrue(link.conn.call_by_alias)                    # unproven
        self.assertEqual(link.fwd.aliases, {(START, 'BOX'): 'MD2BBB'})

    def test_node_prefix_form(self):
        link = Link()
        link.send('BOX')
        link.rx(b'MD2NOA:NOA} Connected to MD2BBB\rMD2BBB> ')
        self.assertEqual(link.call(), 'MD2BBB')

    def test_without_prompt(self):
        for follow in (b'MD2XYZ> ', b'NOA> ', b''.join(b'text %d\r' % i for i in range(12))):
            with self.subTest(follow=follow):
                link = Link()
                link.send('BOX')
                with self.assertLogs('', 'INFO') as log:
                    link.rx(b'*** connected to MD2BBB\r' + follow)
                self.assertEqual(link.call(), START)
                self.assertTrue(any('nicht eindeutig' in r for r in log.output), log.output)
                link.rx(b'\rMD2BBB> ')
                self.assertEqual(link.call(), START)

    def test_bare_connected_not_taken(self):
        link = Link()
        link.send('BOX')
        link.rx(b'Connected to MD2BBB\rMD2BBB> ')
        self.assertEqual(link.call(), START)
        self.assertIsNone(link.fwd.answer_cand)

    def test_error_answer_ends_it(self):
        for err in (b'Invalid command\r', b'?\r', b'MD2NOA:NOA} Invalid command\r', b'Unknown command\r'):
            with self.subTest(err=err):
                link = Link()
                link.send('BOX')
                link.rx(err)
                self.assertIsNone(link.fwd.typed_word)
                link.rx(b'*** connected to MD2BBB\rMD2BBB> ')
                self.assertEqual(link.call(), START)

    def test_chat_word_and_a_quote(self):
        """ 'HALLO' in a chat, then the partner quotes a node's answer: nothing is taken """
        link = Link()
        link.send('HALLO')
        link.rx(b'> you wrote:\r*** connected to MD2BBB\rnice, isn\'t it?\r')
        self.assertEqual(link.call(), START)
        link.rx(b'MD2NOA> ')
        self.assertEqual(link.call(), START)

    def test_second_box_after_learning(self):
        link = Link()
        link.send('BOX')
        link.rx(b'*** connected to MD2BBB\rMD2BBB> ')
        link.send('B')
        link.rx(b'\r*** reconnected to MD2NOA\r')
        self.assertEqual(link.call(), START)
        link.send('BOX')
        link.rx(b'*** connected to MD2BBB\r')                       # known now: no prompt needed
        self.assertEqual(link.call(), 'MD2BBB')

    def test_learnt_on_another_node_only(self):
        """ the pair is per node: BOX on MD2NOA says nothing about BOX on MD2NOB """
        link = Link()
        link.fwd.learn_alias('MD2NOB', 'BOX', 'MD2BBB')
        link.send('BOX')
        link.rx(b'*** connected to MD2BBB\r')
        self.assertEqual(link.call(), START)
        self.assertIsNotNone(link.fwd.answer_cand)

    def test_box_is_a_call(self):
        """ on this node BOX is a station call: the answer names BOX, the prompt BOX confirms it """
        link = Link()
        link.send('BOX')
        link.rx(b'*** connected to BOX\r')
        self.assertEqual(link.call(), START)
        link.rx(b'BOX> ')
        self.assertEqual(link.call(), 'BOX')
        self.assertEqual(link.fwd.aliases, {})                     # nothing to learn: the word is the call

    def test_known_other_call_ignored(self):
        link = Link()
        link.fwd.learn_alias(START, 'BOX', 'MD2BBB')
        link.send('BOX')
        link.rx(b'*** connected to MD2XYZ\rMD2XYZ> ')
        self.assertEqual(link.call(), START)

    def test_two_words_open_nothing(self):
        link = Link()
        link.send('BOX please')
        link.rx(b'*** connected to MD2BBB\rMD2BBB> ')
        self.assertEqual(link.call(), START)


if __name__ == '__main__':
    unittest.main()
