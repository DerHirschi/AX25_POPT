import cli  # noqa: F401
"""
GCV-109 (A2I-3, KOORDINATION>CORE-303): Xnet aborts our connect ('C TNN5', 'link setup (1)...', then 'C XRT5') and
says '*** reconnected to MD5XNT' - the node we are on, no hop on the stack. M-12 ended the expectation only when a
hop was taken off: it stayed open for FWD_CONNECT_WINDOW_S. Now a back line naming the current hop ends it, no
change. Capture C_R8 (tests/fixtures/fwd_a2i_island.json).
"""
import time
import unittest
from unittest import mock

from ax25.ax25_l3 import ax25Connection
from fwd_connect_matrix import Link, START, TARGET


class BackToNode(unittest.TestCase):
    def setUp(self):
        p = mock.patch.object(ax25Connection, 'LOG_BOOK')
        p.start()
        self.addCleanup(p.stop)

    def _link(self):
        link = Link()
        link.send('C ' + TARGET)
        link.rx(b'\rlink setup (1)...\r')
        return link

    def test_back_to_the_current_node_ends_it(self):
        for line in (b'*** reconnected to MD2NOA\r=>', b'*** reconnected to NOA:MD2NOA\r',
                     b'*** reconnected to MD2NOA-0\r'):
            with self.subTest(line=line):
                link = self._link()
                link.rx(b'\r' + line)
                self.assertEqual((link.call(), link.stack()), (START, []))
                self.assertIsNone(link.fwd.expecting(time.time()))
                link.rx(b'*** connected to %s\r' % TARGET.encode())       # late: foreign text now
                self.assertEqual(link.call(), START)

    def test_by_alias_of_the_current_node(self):
        link = self._link()
        link.conn._to_call_alias = 'NOA'
        link.rx(b'\r*** reconnected to NOA\r')
        self.assertIsNone(link.fwd.expecting(time.time()))

    def test_another_call_leaves_it(self):
        """ counter-check: a back line of a foreign call is no answer, the expectation stays """
        link = self._link()
        link.rx(b'\r*** reconnected to MD5XYZ\r')
        self.assertIsNotNone(link.fwd.expecting(time.time()))
        link.rx(b'*** connected to %s\r' % TARGET.encode())
        self.assertEqual(link.call(), TARGET)

    def test_with_a_hop_as_before(self):
        """ M-12 with a hop: back to the hop below, the expectation ends (unchanged) """
        link = Link()
        link.hop(TARGET)
        link.send('C MD3NOB')
        link.rx(b'*** reconnected to MD2NOA\r')
        self.assertEqual((link.call(), link.fwd.expect), (START, None))

    def test_without_expectation_nothing(self):
        link = Link()
        link.rx(b'*** reconnected to MD2NOA\r')
        self.assertEqual((link.call(), link.stack()), (START, []))


if __name__ == '__main__':
    unittest.main()
