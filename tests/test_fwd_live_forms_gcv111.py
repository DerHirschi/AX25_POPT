import cli  # noqa: F401
"""
GCV-111/112 (KOORDINATION>CORE-307/308, live capture 42 h, forms pseudonymised): progress lines 'Local setup
(...)' and 'Downlink @ ALIAS:CALL' keep the short command window and never take an answer; Xnet's
'*** MD5ABC: [link] failure with X' ends the expectation; a cut 'Returned to Node ' names no hop; 'needs port
number' cut at a frame end ends it once the line is complete; a node alias in lower case; '*** Connected to '
without target; number targets 'C 1', 'C 0'.
"""
import unittest
from unittest import mock

from ax25.ax25_l3 import ax25Connection
from ax25.ax25_l3 import fwd_connect as f
from fwd_connect_matrix import Link, START, own_calls


class Forms(unittest.TestCase):
    def test_progress(self):
        for line in (b'MD5ALS:MD5NOD> Local setup (Interlink) ...', b'Downlink @ MD5ALS:MD5NOD',
                     b'Downlink @ stadt:MD5NOD', b'*** Link Setup to MD5ABC > Port 3'):
            with self.subTest(line=line):
                self.assertTrue(f.is_progress_line(line))
                self.assertIsNone(f.parse_answer(line))
                self.assertFalse(f.is_end_answer(line))

    def test_xnet_failure(self):
        for line in (b'*** MD5ABN: failure with MD5ACN', b'*** MD5ABN: link failure with MD5ACN-8'):
            with self.subTest(line=line):
                self.assertTrue(f.is_end_answer(line))

    def test_cut_returned_to_node(self):
        self.assertIsNone(f._BACK.match(b'Returned to Node '))
        self.assertIsNone(f.parse_answer(b'Returned to Node '))
        self.assertEqual(f._BACK.match(b'Returned to Node MD5ANN:MD5AON').group('dest'), b'MD5ANN:MD5AON')

    def test_connected_without_target(self):
        for line in (b'*** Connected to ', b'*** Connected to', b'Connected to '):
            with self.subTest(line=line):
                self.assertIsNone(f.parse_answer(line))
                self.assertIsNone(f.parse_bare_connect(line))

    def test_number_targets(self):
        for line in (b'C 1', b'C 0'):
            with self.subTest(line=line):
                self.assertIsNone(f.command_target(line))       # a port number alone: no destination


class OnLink(unittest.TestCase):
    def setUp(self):
        for p in (mock.patch.object(ax25Connection, 'LOG_BOOK'), own_calls()):
            p.start()
            self.addCleanup(p.stop)

    def test_local_setup_keeps_the_window(self):
        link = Link()
        link.send('C MD5NOD')
        link.rx(b'MD5ALS:MD5NOA> Local setup (Interlink) ...\rDownlink @ MD5ALS:MD5NOA\r')
        self.assertIsNotNone(link.fwd.expect)
        link.rx(b'*** connected to MD5NOD\r')
        self.assertEqual(link.call(), 'MD5NOD')

    def test_downlink_at_takes_nothing(self):
        link = Link()
        link.send('C STADT')
        link.rx(b'Downlink @ stadt:MD5NOD\r')
        self.assertEqual(link.call(), START)
        self.assertIsNone(link.fwd.answer_cand)

    def test_xnet_failure_ends_it(self):
        link = Link()
        link.send('C MD5ACN')
        link.rx(b'*** MD5ABN: link failure with MD5ACN\r')
        self.assertIsNone(link.fwd.expect)

    def test_needs_port_cut_at_frame_end(self):
        link = Link()
        link.send('C MD4USR')
        link.rx(b'MD5ALS:MD5NOD} Downlink connect nee')
        self.assertIsNotNone(link.fwd.expect)
        link.rx(b'ds port number - 1 2 3\r')
        self.assertIsNone(link.fwd.expect)

    def test_lower_case_alias(self):
        link = Link()
        link.hop('MD5NOD', 'STADT', 'C STADT')
        self.assertEqual(link.call(), 'MD5NOD')
        link.send('C MD4USR')
        link.rx(b'stadt:MD5NOD> Failure with MD4USR\r')
        self.assertIsNone(link.fwd.expect)
        link.send('B')
        link.rx(b'\r*** reconnected to stadt:MD5NOD\r')
        self.assertEqual(link.call(), 'MD5NOD')                     # no change, it is the current hop
        link.send('C MD4USR')
        link.rx(b'\r*** connected to MD4USR\r')
        link.rx(b'\r*** reconnected to stadt:MD5NOD\r')
        self.assertEqual(link.call(), 'MD5NOD')

    def test_connected_without_target_on_link(self):
        link = Link()
        link.send('C STADT')
        link.rx(b'*** Connected to ')
        link.rx(b'\r')
        self.assertEqual(link.call(), START)


if __name__ == '__main__':
    unittest.main()
