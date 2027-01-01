import cli  # noqa: F401
"""
GCV-108 (A2I-2, KOORDINATION>CORE-303): LinBPQ ('LBQ5:MD5LBQ} Downlink connect needs port number - C P CALLSIGN')
and XRouter ('MD5XRT:XRT5} Port number required, syntax: C # CALLSIGN') refuse a connect without port number; the
expectation stayed open for FWD_CONNECT_WINDOW_S. Both are end answers now (2.2): the expectation ends, no change.
Captures: tests/fixtures/fwd_a2i_island.json (A_LBQ5, A_XRT5, B3_LBQ5).
"""
import time
import unittest
from unittest import mock

from ax25.ax25_l3 import ax25Connection
from ax25.ax25_l3.fwd_connect import is_end_answer
from fwd_connect_matrix import Link, START

LINES = (b'LBQ5:MD5LBQ} Downlink connect needs port number - C P CALLSIGN',
         b'\rMD5XRT:XRT5} Port number required, syntax: C # CALLSIGN',
         b'*** Port number required')


class PortNeeded(unittest.TestCase):
    def setUp(self):
        p = mock.patch.object(ax25Connection, 'LOG_BOOK')
        p.start()
        self.addCleanup(p.stop)

    def test_end_answers(self):
        for line in LINES:
            self.assertTrue(is_end_answer(line.lstrip(b'\r')), line)

    def test_expectation_ends(self):
        for line in LINES:
            with self.subTest(line=line):
                link = Link()
                link.send('C MD4USR')
                link.rx(line + b'\r')
                self.assertIsNone(link.fwd.expecting(time.time()))
                link.rx(b'*** connected to MD4USR\r')        # a late answer is foreign text now
                self.assertEqual(link.call(), START)

    def test_text_is_no_end_answer(self):
        """ counter-check: quoted, or in the middle of a line """
        for line in (b'> Port number required', b'the port number required is 2'):
            self.assertFalse(is_end_answer(line), line)

    def test_without_expectation_nothing(self):
        link = Link()
        link.rx(LINES[0] + b'\r')
        self.assertEqual((link.call(), link.fwd.expect), (START, None))


if __name__ == '__main__':
    unittest.main()
