"""
CORE-FWDCONN-R83 (KOORDINATION>CORE-282, user decision 31.12.): the onward connect detection against the expectation
table of the Testwache (tests/fixtures/fwd_connect_expect.json, 209 A2-E; the table is not changed here) and the new
rules of ax25/ax25_l3/fwd_connect.py 7a-7e:
  7a a bare 'Connected to X' is an answer only while our own C (or a script's expectation) waits;
  7b back / end lines count at a line start of the joined stream, never quoted, never in a read window;
  7c end ('Link to X lost', 'Disconnected fm X', '*** X disconnected') takes the CURRENT hop off;
  7d the call changes at once, the route (live edge) only after the next prompt or C text confirms it;
  7e prompts are learnt per link, as patterns, never ASCII art, bounded.
Entries with 'vorschlag' (no source, not confirmed) run only with POPT_FUNK_FWD_VORSCHLAG=1 (rule: tests to held back
fixes). Calls are inventions (MD<n>xxx).
"""
import cli  # noqa: F401  (import order: avoids circular imports)
import os
import time
import unittest
from types import SimpleNamespace
from unittest import mock

import fwd_connect_matrix as M
from ax25.ax25_l3 import ax25Connection
from ax25.ax25_l3.fwd_connect import (PROMPT_HOPS, PROMPT_LEN, PROMPTS_PER_HOP, ROUTE_CHECK_LINES, is_ascii_art,
                                      parse_answer, parse_bare_connect, parse_end_hop, prompt_shape)
from core.netgraph.live import LiveEdges

TABLE = M.table()
VORSCHLAG = os.environ.get('POPT_FUNK_FWD_VORSCHLAG') == '1'


def _entries(with_proposal: bool):
    for typ, entries in TABLE['typen'].items():
        for e in entries:
            if bool(e.get('vorschlag')) == with_proposal:
                yield typ, e


class TestTable(unittest.TestCase):
    """ every entry of 'typen', 'fehltreffer' and 'mehrstufig' with its expected class and effect """

    def test_types(self):
        n = 0
        for typ, e in _entries(False):
            with self.subTest(id=e['id'], typ=typ, text=e['text']):
                ok, got = M.effect(e)
                self.assertTrue(ok, f"{e['id']} {e['erwartet']} ({e['kontext']}): {got}")
                n += 1
        self.assertGreater(n, 120)

    def test_misses(self):
        for e in TABLE['fehltreffer']:
            with self.subTest(id=e['id'], text=e['text']):
                ok, got = M.effect(e, e.get('kontext'))
                self.assertTrue(ok, f"{e['id']} ({e['kontext']}): {got}")

    def test_stacks(self):
        for e in TABLE['mehrstufig']:
            if e['id'] in M.BY_HAND or (e.get('vorschlag') and not VORSCHLAG):
                continue
            with self.subTest(id=e['id'], line=e['zeile']):
                ok, got = M.mehrstufig(e)
                self.assertTrue(ok, f"{e['id']}: {got}")

    def test_route_column(self):
        """ RT / M-13, M-14: 'bestaetigt' only when the next prompt or C text names the expected call """
        for typ, e in _entries(False):
            if not e.get('route'):
                continue
            with self.subTest(id=e['id']):
                ok, got = M.effect(e)
                self.assertTrue(ok, got)
                self.assertEqual(got['route'] == 'confirmed', e['route'].startswith('bestaetigt'), got)
        for e in TABLE['mehrstufig']:
            if 'Route bestaetigt' in e['danach_aktuell'] or 'nicht eindeutig' in e['danach_aktuell']:
                with self.subTest(id=e['id']):
                    ok, got = M.mehrstufig(e)
                    self.assertEqual(got['route'] == 'confirmed', 'Route bestaetigt' in e['danach_aktuell'], got)

    @unittest.skipUnless(VORSCHLAG, 'proposals of the Testwache: only with POPT_FUNK_FWD_VORSCHLAG=1')
    def test_proposals(self):
        for typ, e in _entries(True):
            with self.subTest(id=e['id'], typ=typ, text=e['text']):
                ok, got = M.effect(e)
                self.assertTrue(ok, f"{e['id']} {e['erwartet']} ({e['kontext']}): {got}")


class _Link(unittest.TestCase):
    def setUp(self):
        for p in (mock.patch.object(ax25Connection, 'LOG_BOOK'), M.own_calls()):
            p.start()
            self.addCleanup(p.stop)
        self.link = M.Link()
        self.store = LiveEdges()
        self.link.conn._popt_handler = SimpleNamespace(get_gui=lambda: None, net_live=self.store)

    def frames(self, *frames):
        return [self.link.rx(f) for f in frames]

    def edges(self):
        return sorted((a, b) for (a, b, _port, _kind) in self.store._edges)


class TestByHand(_Link):
    """ the 'mehrstufig' cases written in words """

    def test_m10_new_onward_connect_after_a_silent_end(self):
        self.link.hop('MD4USR')
        self.link.hop('MD5USR')
        self.assertEqual((self.link.call(), self.link.stack()), ('MD5USR', ['MD2NOA', 'MD4USR']))

    def test_m11_short_command_back_and_again(self):
        with mock.patch.object(ax25Connection, 'hop_is_node', lambda conn: True):
            self.link.send('m')
            self.assertTrue(self.link.rx(b'*** Connected to BOX:MD6BBS\r'))
            self.assertTrue(self.link.rx(b'*** reconnected to MD2NOA\r'))
            self.link.conn.call_by_alias = False
            self.link.send('m')
            self.assertTrue(self.link.rx(b'*** Connected to BOX:MD6BBS\r'))
        self.assertEqual((self.link.call(), self.link.stack()), ('MD6BBS', ['MD2NOA']))

    def test_m12_back_ends_an_open_expectation(self):
        """ decided 31.12. (KOORDINATION, CORE-FWDCONN-R83) """
        self.link.hop('MD4USR')
        self.link.send('C MD5USR')
        self.assertTrue(self.link.rx(b'*** reconnected to MD2NOA\r'))
        self.assertIsNone(self.link.fwd.expect)
        self.assertFalse(self.link.rx(b'*** connected to MD5USR\r'))
        self.assertEqual((self.link.call(), self.link.stack()), ('MD2NOA', []))

    def test_m12_counter_check_without_back(self):
        self.link.hop('MD4USR')
        self.link.send('C MD5USR')
        self.assertTrue(self.link.rx(b'*** connected to MD5USR\r'))


class TestDecided(_Link):
    """ the proposals decided 31.12. (KOORDINATION, CORE-FWDCONN-R83): TNN-22, 'Link to X lost' as fail, V-18 """

    def test_tnn22_unknown_ends_the_expectation(self):
        self.link.send('C MD4USR')
        self.assertFalse(self.link.rx(b'Node / User unknown! Please specify port ... CONNECT MD4USR axip\r'))
        self.assertIsNone(self.link.fwd.expect)
        self.assertFalse(self.link.rx(b'*** connected to MD4USR\r'))
        self.assertEqual(self.link.call(), 'MD2NOA')

    def test_link_lost_ends_the_expectation(self):
        self.link.send('C MD4USR')
        self.assertFalse(self.link.rx(b'MD2NOB:XRA} Link to MD4USR lost\r'))
        self.assertIsNone(self.link.fwd.expect)
        self.assertFalse(self.link.rx(b'*** connected to MD4USR\r'))

    def test_v18_status_behind_progress(self):
        self.link.send('C MD4USR')
        self.assertTrue(self.link.rx(b'Link setup to MD4USR ...*** connected to MD4USR\r'))
        self.assertEqual((self.link.call(), self.link.stack()), ('MD4USR', ['MD2NOA']))

    def test_v18_with_node_prefix(self):
        self.link.send('C MD4USR')
        self.assertTrue(self.link.rx(b'Trying MD4USR NOA:MD2NOA} Connected to MD4USR\r'))

    def test_v18_only_with_the_expectation_and_its_target(self):
        self.assertFalse(self.link.rx(b'Link setup to MD4USR ...*** connected to MD4USR\r'))      # no C
        self.link.send('C MD4USR')
        self.assertFalse(self.link.rx(b'Link setup to MD9BAD ...*** connected to MD9BAD\r'))      # other target
        self.assertFalse(self.link.rx(b'Hallo ...*** connected to MD4USR\r'))                    # no progress
        self.assertEqual(self.link.call(), 'MD2NOA')
        self.assertIsNotNone(self.link.fwd.expect)

    def test_v18_no_back_line_behind_progress(self):
        self.link.hop('MD4USR')
        self.link.send('C MD5USR')
        self.assertFalse(self.link.rx(b'Link setup to MD5USR ...*** reconnected to MD2NOA\r'))
        self.assertEqual(self.link.call(), 'MD4USR')


class TestBare(_Link):
    """ 7a """

    def test_parse(self):
        self.assertEqual(parse_bare_connect(b'Connected to NOA:MD2NOA'), ('MD2NOA', 'NOA'))
        self.assertIsNone(parse_bare_connect(b'Connected to the box'))
        self.assertIsNone(parse_bare_connect(b'MD5AAA>MD5BBB: Connected to MD4USR'))
        self.assertIsNone(parse_answer(b'Connected to MD4USR'))         # parse_answer as before (R68)

    def test_only_while_our_c_waits(self):
        self.assertFalse(self.link.rx(b'Connected to MD4USR\r'))
        self.link.send('C MD4USR')
        self.assertTrue(self.link.rx(b'Connected to MD4USR\r'))
        self.assertFalse(self.link.rx(b'Connected to MD4USR\r'))        # used up
        self.assertEqual(self.link.stack(), ['MD2NOA'])

    def test_counter_check_star_form_unchanged(self):
        self.assertFalse(self.link.rx(b'*** connected to MD4USR\r'))
        self.link.send('C MD4USR')
        self.assertTrue(self.link.rx(b'*** connected to MD4USR\r'))


class TestStream(_Link):
    """ 7b: PacLen 60/80, the line start of the joined stream (V-15 to V-17, V-19, RS) """

    def test_v15_back_over_two_frames(self):
        self.link.hop('MD4USR', 'USR')
        got = self.frames(b'MD2NOA BBS-Knoten, Port 2 axip, Ziel wird gesucht ...\rNOA:MD', b'2NOA} Reconnected to '
                          b'NOA:MD2NOA\r')
        self.assertEqual((got, self.link.call()), ([False, True], 'MD2NOA'))

    def test_v16_answer_over_three_frames(self):
        self.link.send('C MD4USR')
        got = self.frames(b'NOA:MD2NOA} Link setup to MD4USR (axip) ...\r*** con', b'nected to ',
                          b'MD4USR\rRaspBerry PILIN-BPQ\r')
        self.assertEqual((got, self.link.call()), ([False, False, True], 'MD4USR'))

    def test_v17_v19_after_a_progress_line(self):
        self.link.send('C MD4USR')
        self.assertTrue(self.link.rx(b'NOA:MD2NOA} Link setup to MD4USR (axip) ...\r*** connected to MD4USR\r'
                                     b'Willkommen\r'))
        link = M.Link()
        link.hop(M.HOP2, M.HOP2_ALIAS)
        link.hop('MD4USR')
        self.assertTrue(link.rx(b'MD2NOB:XRA} Trying MD4USR...\rMD2NOB:XRA} Reconnected to MD2NOB\r'))
        self.assertEqual(link.call(), 'MD2NOB')

    def test_paclen_60_and_80(self):
        stream = (b'Nodes in der Naehe: MD5AAA MD5BBB MD5CCC\rNOA:MD2NOA} Link setup to MD4USR ...\r'
                  b'*** connected to MD4USR\rHallo, hier ist MD4USR, Box im Aufbau\rUSR:MD4USR> ')
        for paclen in (60, 80, 7):
            with self.subTest(paclen=paclen):
                self.setUp()
                self.link.send('C MD4USR')
                got = self.frames(*[stream[i:i + paclen] for i in range(0, len(stream), paclen)])
                self.assertEqual(sum(got), 1)
                self.assertEqual((self.link.call(), self.link.fwd.route_result), ('MD4USR', 'confirmed'))
                self.assertEqual(self.edges(), [('MD2NOA', 'MD4USR')])

    def test_quoted_and_read_window(self):
        self.link.hop('MD4USR')
        self.assertFalse(self.link.rx(b'> *** reconnected to MD2NOA\r(11) MD4USR BBS> '))   # GCV-114: box prompt seen
        self.link.send('R 12')
        self.assertFalse(self.link.rx(b'Msg 12 von MD5USR\r*** Reconnected to MD2NOA\r'))
        self.assertFalse(self.link.rx(b'Link to MD4USR lost\r'))                # M-18: no end either
        self.assertFalse(self.link.rx(b'73 de MD5USR\r(12) MD4USR BBS> '))      # the prompt ends the window
        self.assertTrue(self.link.rx(b'\r*** reconnected to MD2NOA\r'))

    def test_read_window_ends_with_our_next_line(self):
        self.link.hop('MD4USR')
        self.link.send('L')
        self.assertFalse(self.link.rx(b'*** reconnected to MD2NOA\r'))
        self.link.send('B')
        self.assertTrue(self.link.rx(b'*** reconnected to MD2NOA\r'))

    def test_counter_check_without_read_command(self):
        self.link.hop('MD4USR')
        self.link.send('Hallo')
        self.assertTrue(self.link.rx(b'Msg 12 von MD5USR\r*** Reconnected to MD2NOA\r'))


class TestEnd(_Link):
    """ 7c """

    def test_parse(self):
        for line, call in ((b'NOA:MD2NOA} Link to MD4USR lost', 'MD4USR'), (b'*** MD4USR disconnected', 'MD4USR'),
                           (b'*** Disconnected fm MD4USR (NOA:MD2NOA)', 'MD4USR'), (b'*** DISCONNECTED', None),
                           (b'Link to the box lost', None), (b'MD5AAA>MD5BBB: Link to MD4USR lost', None)):
            self.assertEqual(parse_end_hop(line), call, line)

    def test_current_hop_only(self):
        self.link.hop(M.HOP2, M.HOP2_ALIAS)
        self.link.hop('MD4USR')
        self.assertFalse(self.link.rx(b'MD2NOB:XRA} Link to MD2NOB lost\r'))   # deeper on the stack: none
        self.assertFalse(self.link.rx(b'Link to MD9BAD lost\r'))
        self.assertTrue(self.link.rx(b'MD2NOB:XRA} Link to MD4USR lost\r'))
        self.assertEqual((self.link.call(), self.link.stack()), ('MD2NOB', ['MD2NOA']))
        self.assertTrue(self.link.conn.call_by_reconnect)
        self.assertFalse(self.link.rx(b'MD2NOB:XRA} Reconnected to MD2NOB\r'))   # M-16: nothing twice

    def test_during_the_expectation_it_is_the_fail(self):
        self.link.hop('MD4USR')
        self.link.send('C MD5USR')
        self.assertFalse(self.link.rx(b'Link to MD4USR lost\r'))
        self.assertIsNone(self.link.fwd.expect)
        self.assertEqual(self.link.call(), 'MD4USR')


class TestRoute(_Link):
    """ 7d: the call at once, the edge after the confirmation """

    def test_confirmed_by_the_c_text(self):
        self.link.send('C MD4USR')
        self.assertTrue(self.link.rx(b'*** connected to MD4USR\r'))
        self.assertEqual((self.link.call(), self.edges()), ('MD4USR', []))      # the call at once, no edge yet
        self.link.rx(b'Hallo, hier ist MD4USR\r')
        self.assertEqual(self.edges(), [('MD2NOA', 'MD4USR')])

    def test_confirmed_in_the_same_frame(self):
        self.link.send('C MD4USR')
        self.assertTrue(self.link.rx(b'*** connected to MD4USR\rUSR:MD4USR} '))
        self.assertEqual(self.edges(), [('MD2NOA', 'MD4USR')])

    def test_not_clear(self):
        for follow in (b'Willkommen! Bitte Befehl eingeben\r' * ROUTE_CHECK_LINES, b'XRA:MD2NOB} ', b'Befehl> '):
            with self.subTest(follow=follow):
                self.setUp()
                self.link.send('C MD4USR')
                self.assertTrue(self.link.rx(b'*** connected to MD4USR\r'))
                with self.assertLogs('PoPT', 'INFO') as logs:
                    self.link.rx(follow)
                self.assertTrue(any('nicht eindeutig' in r for r in logs.output), logs.output)
                self.assertEqual((self.link.fwd.route_result, self.edges()), ('uncertain', []))
                self.assertEqual(self.link.call(), 'MD4USR')

    def test_a_late_name_after_the_decision_learns_nothing(self):
        self.link.send('C MD4USR')
        self.link.rx(b'*** connected to MD4USR\rBefehl> ')
        self.link.rx(b'\rHier MD4USR\r')
        self.assertEqual(self.edges(), [])

    def test_counter_check_the_change_line_itself_confirms_nothing(self):
        self.link.send('C MD4USR')
        self.link.rx(b'*** connected to MD4USR\r')
        self.assertIsNone(self.link.fwd.route_result)

    def test_back_learns_no_edge(self):
        self.link.hop('MD4USR')
        self.link.rx(b'Hier MD4USR\r')
        self.assertTrue(self.link.rx(b'*** reconnected to NOA:MD2NOA\rNOA:MD2NOA} '))
        self.assertEqual((self.link.fwd.route_result, self.edges()), ('confirmed', [('MD2NOA', 'MD4USR')]))


class TestPrompts(_Link):
    """ 7e """

    def test_pr01_learnt_twice_and_confirms(self):
        self.frames(b'Befehle: C B I L N P R U\rNOA:MD2NOA} ', b'Nodes: ...\rNOA:MD2NOA} ')
        self.assertEqual(self.link.fwd.prompts.learnt, {'MD2NOA': ['NOA:MD2NOA}']})
        self.link.rx(b'\r')
        self.link.hop('MD4USR')
        self.link.rx(b'Hier MD4USR\r')
        self.link.send('R 1')
        self.link.rx(b'NOA:MD2NOA} ')       # the learnt prompt of another hop: no prompt of MD4USR, window ends
        self.link.rx(b'\r')                 # GCV-113: once its line ended
        self.assertFalse(self.link.fwd.reading(time.time()))

    def test_pr02_variable_prompt_as_pattern(self):
        self.frames(b'...\rMD2NOA 12:03:44> ', b'...\rMD2NOA 12:04:10> ', b'...\r[17] MD2NOA> ', b'...\r[18] MD2NOA> ')
        learnt = self.link.fwd.prompts.learnt['MD2NOA']
        self.assertEqual(learnt, ['MD2NOA #:#:#>', '[#] MD2NOA>'])
        self.assertNotIn('MD2NOA 12:03:44>', learnt)           # never as a fixed string
        self.assertTrue(self.link.fwd.prompts.matches('MD2NOA', 'MD2NOA 23:59:01>'))

    def test_pr03_ascii_art(self):
        for text in (b'+-----------------+', b'|  ** MD2NOA **  |', b' (o_o) ', b'=====>', b'<<<>>>'):
            self.assertIsNone(prompt_shape(text), text)
        self.assertTrue(is_ascii_art('|  ** MD2NOA **  |'))
        for _ in range(3):
            self.frames(b'+-----------------+\r|  ** MD2NOA **  |\r+-----------------+\r', b' (o_o) ')
        self.assertEqual(self.link.fwd.prompts.learnt, {})
        self.assertIsNotNone(prompt_shape(b'NOA:MD2NOA} '))     # counter check

    def test_pr04_per_link(self):
        self.frames(b'NOA:MD2NOA} ', b'\rNOA:MD2NOA} ')
        self.assertIn('MD2NOA', self.link.fwd.prompts.learnt)
        self.assertEqual(M.Link().fwd.prompts.learnt, {})

    def test_bounded_x10(self):
        def fill(n):
            self.setUp()
            for i in range(n):
                hop = f'MD{i % 9}X{i % 26:02d}'
                self.link.conn.to_call_str = hop
                for j in (0, 0, 1, 2, 3):        # one prompt twice (learnt), three once (candidates)
                    self.frames(f'\rP{i}{"x" * (i % 7)}:{hop}{"y" * j}> '.encode(),
                                b'\r' + b'z' * (PROMPT_LEN + i) + b'>')
            book = self.link.fwd.prompts
            return len(book.learnt), sum(map(len, book.learnt.values())), len(book.seen), \
                sum(map(len, book.seen.values()))
        small, big = fill(40), fill(400)
        self.assertEqual(small, big)
        self.assertEqual(big[0], PROMPT_HOPS)
        self.assertLessEqual(big[1], PROMPT_HOPS * PROMPTS_PER_HOP)


if __name__ == '__main__':
    unittest.main()
