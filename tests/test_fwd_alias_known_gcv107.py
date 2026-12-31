import cli  # noqa: F401
"""
GCV-107 (A2I-1, KOORDINATION>CORE-303/304, user 31.12.): XRouter and Xnet answer 'C <alias>' with the call only.
An alias can be a plain word (BOX, BBS) or look like a call (TNN5); in the CB net calls without a digit are valid, so
BOX can be either - no rule by the look of the word. Only the KNOWN assignment alias -> call counts (routing table:
NODES and neighbours, routing_db.find_alias; pairs learnt on this link from ALIAS:CALL answers). Known: an answer with
exactly that call fits at once. Unknown: an answer with another call than the typed word is a candidate; the prompt
naming that call (or its learnt prompt, 7e) confirms it (taken, unproven), else 'nicht eindeutig', no change.
GCV-73 stays (a typed number call fits only itself). CORE-306: 'C CELLE', a NET/ROM alias without a digit.
"""
import time
import unittest
from types import SimpleNamespace
from unittest import mock

from ax25.ax25_l3 import ax25Connection
from ax25.ax25_l3.fwd_connect import target_candidate, target_matches
from fwd_connect_matrix import Link, START, own_calls


def with_table(link, table):
    db = SimpleNamespace(find_alias=lambda a: SimpleNamespace(call=table[a]) if a in table else None)
    link.conn._popt_handler = SimpleNamespace(get_gui=lambda: None, get_routing_engine=lambda: SimpleNamespace(db=db))
    return link


class Base(unittest.TestCase):
    def setUp(self):
        for p in (mock.patch.object(ax25Connection, 'LOG_BOOK'), own_calls()):
            p.start()
            self.addCleanup(p.stop)


class Unknown(Base):
    """ the assignment is not known: candidate, confirmed by the call in a following line or prompt """

    def test_box_and_bbs_confirmed_by_the_prompt(self):
        for word in ('BOX', 'BBS', 'TNN5'):
            for answer in (b'*** connected to MD5ABC\r', b'Connected to MD5ABC\r'):
                with self.subTest(word=word, answer=answer):
                    link = Link()
                    link.send('C ' + word)
                    link.rx(answer)
                    self.assertEqual(link.call(), START)            # not yet
                    link.rx(b'MD5ABC de MD1ABC> ')
                    self.assertEqual((link.call(), link.stack()), ('MD5ABC', [START]))
                    self.assertTrue(link.conn.call_by_alias)        # unproven (GCV-73)
                    self.assertEqual(link.fwd.route_result, 'confirmed')

    def test_c_text_then_prompt(self):
        """ the prompt confirms (CORE-304): a C text that only mentions the call does not """
        link = Link()
        link.send('C BOX')
        link.rx(b'*** connected to MD5ABC\rWelcome to the mailbox of MD5ABC\r')
        self.assertEqual(link.call(), START)
        link.rx(b'[MD5ABC]> ')
        self.assertEqual(link.call(), 'MD5ABC')

    def test_greeting_line_of_a_node_without_prompt(self):
        """ LinBPQ (A2-I C_R4): no prompt after the connect, its greeting starts with the call """
        link = Link()
        link.send('C BOX')
        link.rx(b'*** connected to MD5ABC\rMD5ABC LinBPQ node - ? for commands \r')
        self.assertEqual(link.call(), 'MD5ABC')

    def test_greeting_as_alias_call(self):
        link = Link()
        link.send('C BOX')
        link.rx(b'*** connected to MD5ABC\rABC:MD5ABC LinBPQ node\r')
        self.assertEqual(link.call(), 'MD5ABC')

    def test_greeting_only_among_the_first_lines(self):
        """ CORE-309: a talk line 'MD5ABC de MD5XYZ' after 3 other lines confirms nothing """
        link = Link()
        link.send('C BOX')
        link.rx(b'*** connected to MD5ABC\rWelcome\rto the\rnode\rMD5ABC de MD5XYZ: hello\r')
        self.assertEqual(link.call(), START)

    def test_greeting_not_in_the_read_window(self):
        link = Link()
        link.send('C BOX')
        link.rx(b'*** connected to MD5ABC\r')
        link.fwd.read_until = 1e18                                  # as after a read command
        link.rx(b'MD5ABC LinBPQ node\r')
        self.assertEqual(link.call(), START)

    def test_celle_unknown(self):
        """ CORE-306: CELLE is no call only because it has no digit: the answer waits for the prompt """
        for answer in (b'*** connected to MD5CEL\r', b'Connected to MD5CEL\r'):
            with self.subTest(answer=answer):
                link = Link()
                link.send('C CELLE')
                link.rx(answer)
                self.assertIsNotNone(link.fwd.answer_cand)
                link.rx(b'MD5CEL:CELLE> ')
                self.assertEqual(link.call(), 'MD5CEL')

    def test_not_confirmed(self):
        for follow in (b'MD5XYZ> ', b'BOX> ', b''.join(b'line %d\r' % i for i in range(12))):
            with self.subTest(follow=follow):
                link = Link()
                link.send('C BBS')
                with self.assertLogs('', 'INFO') as log:
                    link.rx(b'*** connected to MD5ABC\r' + follow)
                self.assertEqual(link.call(), START)
                self.assertTrue(any('nicht eindeutig' in r for r in log.output), log.output)
                self.assertIsNone(link.fwd.answer_cand)
                link.rx(b'\rMD5ABC> ')                              # too late
                self.assertEqual(link.call(), START)

    def test_confirmed_once(self):
        """ a confirmed candidate is used up: a later answer without a command of ours takes nothing """
        link = Link()
        link.send('C BOX')
        link.rx(b'*** connected to MD5ABC\rMD5ABC> ')
        link.send('B')
        link.rx(b'\r*** reconnected to MD2NOA\r')
        link.rx(b'*** connected to MD5ABC\r')
        self.assertEqual(link.call(), START)

    def test_confirmed_pair_is_learnt(self):
        link = Link()
        link.send('C BOX')
        link.rx(b'*** connected to MD5ABC\rMD5ABC> ')
        self.assertEqual(link.fwd.aliases, {(START, 'BOX'): 'MD5ABC'})


class Known(Base):
    def test_known_assignment_fits_at_once(self):
        for word in ('BOX', 'BBS'):
            for answer in (b'*** connected to MD5ABC\r', b'Connected to MD5ABC\r'):
                with self.subTest(word=word, answer=answer):
                    link = with_table(Link(), {word: 'MD5ABC'})
                    link.send('C ' + word)
                    link.rx(answer)
                    self.assertEqual(link.call(), 'MD5ABC')
                    self.assertTrue(link.conn.call_by_alias)

    def test_known_assignment_to_another_call(self):
        """ counter-check: BOX is MD5ABC here, an answer naming MD5XYZ is foreign text - no candidate """
        link = with_table(Link(), {'BOX': 'MD5ABC'})
        link.send('C BOX')
        link.rx(b'*** connected to MD5XYZ\rMD5XYZ> ')
        self.assertEqual(link.call(), START)
        self.assertIsNone(link.fwd.answer_cand)

    def test_celle_known(self):
        for answer in (b'*** connected to MD5CEL\r', b'Connected to MD5CEL\r', b'*** connected to CELLE:MD5CEL\r'):
            with self.subTest(answer=answer):
                link = with_table(Link(), {'CELLE': 'MD5CEL'})
                link.send('C CELLE')
                link.rx(answer)
                self.assertEqual(link.call(), 'MD5CEL')

    def test_alias_prefix_fits_always(self):
        """ CORE-306: 'ALIAS:CALL' with the typed word as alias fits, known or not """
        for table in ({}, {'CELLE': 'MD5XYZ'}):
            with self.subTest(table=table):
                link = with_table(Link(), table)
                link.send('C CELLE')
                link.rx(b'*** connected to CELLE:MD5CEL\r')
                self.assertEqual(link.call(), 'MD5CEL')

    def test_pair_learnt_from_an_alias_call_answer(self):
        link = Link()
        link.send('C BOX')
        link.rx(b'*** connected to BOX:MD5ABC\r')
        self.assertEqual(link.call(), 'MD5ABC')
        link.send('B')
        link.rx(b'\r*** reconnected to MD2NOA\r')
        self.assertEqual(link.call(), START)
        link.send('C BOX')
        link.rx(b'*** connected to MD5ABC\r')                        # call only: the learnt pair fits
        self.assertEqual(link.call(), 'MD5ABC')

    def test_box_is_the_call_itself(self):
        link = Link()
        link.send('C BOX')
        link.rx(b'*** connected to BOX\r')
        self.assertEqual(link.call(), 'BOX')
        self.assertFalse(link.conn.call_by_alias)                   # the typed word itself

    def test_routing_table_unreadable(self):
        link = Link()
        link.conn._popt_handler = SimpleNamespace(get_gui=lambda: None, get_routing_engine=lambda: 1 / 0)
        link.send('C BOX')
        link.rx(b'*** connected to MD5ABC\r')
        self.assertIsNotNone(link.fwd.answer_cand)                  # unknown: candidate as without a table


class Rules(unittest.TestCase):
    def test_target_matches(self):
        cases = (('BOX', 'MD5BOX', '', None, False), ('BOX', 'MD5BOX', '', 'MD5BOX', True),
                 ('BOX', 'MD5BOX', '', 'MD5XYZ', False), ('BOX', 'MD5BOX', 'BOX', None, True),
                 ('BOX', 'BOX', '', None, True), ('TNN5', 'MD5TNN', '', None, False),
                 ('1234', '1234', '', None, True), ('1234', '1235', '', None, False))
        for typed, call, alias, known, want in cases:
            self.assertEqual(target_matches(typed, call, alias, known), want, (typed, call, alias, known))

    def test_target_candidate(self):
        self.assertTrue(target_candidate('BOX', 'MD5ABC', ''))
        self.assertTrue(target_candidate('MD5XYZ', 'MD5ABC', ''))   # the look of the word decides nothing
        self.assertFalse(target_candidate('1234', '1235', ''))      # GCV-73: a number is a call
        self.assertFalse(target_candidate('BOX', 'MD5ABC', 'OTHER'))
        self.assertFalse(target_candidate('BOX', 'MD5ABC', '', 'MD5XYZ'))
        self.assertFalse(target_candidate('BOX', 'BOX', ''))


if __name__ == '__main__':
    unittest.main()
