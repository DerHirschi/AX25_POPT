"""R68 live report (user, anonymised): the channel call follows an onward connect, but not the way back. The node
reports the way back as 'Returned to Node ALIAS:CALL' (BPQ/TNN) or a bare 'Reconnected to CALL' (FlexNet and
others), without '***' or a node prefix; fwd_connect knew only the prefixed forms. Now these lines are reconnects
under the rules of WEITER_CONNECT.md 3.3: back to the STORED hop below on the stack (also two hops at once), never to
a call the link never had; an unknown return text changes nothing; the channel's live path event goes out with the
hop. 'Returned to Node' is the BPQ32 stay case: only after a connect with the stay flag ('C 1 MD3DIG S'); without
it BPQ ends the whole link when the far side leaves (WEITER_CONNECT 3.3). Calls and aliases made up (MD<n>xxx); the link starts at MD6NOD (test_ax25_fwd_connect_r42.outgoing_conn)."""
import cli  # noqa: F401  (import order: avoids circular imports)
import unittest

from ax25.ax25_l3.fwd_connect import parse_answer
from test_ax25_fwd_connect_r42 import _Base


class _Events:
    def __init__(self):
        self.got = []

    def publish(self, kind, **fields):
        self.got.append((kind, fields))
        return 1


class TestParse(unittest.TestCase):
    def test_return_forms(self):
        for line, want in ((b'Returned to Node NOD:MD6NOD\r', (True, 'MD6NOD', 'NOD')),
                           (b'returned to node md6nod\r', (True, 'MD6NOD', '')),
                           (b'RETURNED TO NODE NOD:MD6NOD.\r', (True, 'MD6NOD', 'NOD')),
                           (b'Returned to MD6NOD\r', (True, 'MD6NOD', '')),
                           (b'*** Returned to Node NOD:MD6NOD\r', (True, 'MD6NOD', 'NOD')),
                           (b'NOD:MD6NOD} Returned to Node MD6NOD\r', (True, 'MD6NOD', '')),
                           (b'Reconnected to MD6NOD\r', (True, 'MD6NOD', '')),
                           (b'  reconnected to NOD:MD6NOD\r', (True, 'MD6NOD', 'NOD')),
                           (b'*** reconnected to MD6NOD\r', (True, 'MD6NOD', ''))):
            with self.subTest(line=line):
                self.assertEqual(parse_answer(line), want)

    def test_no_return(self):
        for line in (b'Returned to the menu\r', b'Returned to Node\r', b'Returned to Node 12345678\r',
                     b'MD3DGI:MD3DIG} Bis bald\r', b'we returned to MD6NOD\r', b'Connected to MD3DIG\r',
                     b'fm MD5ABC to MD6NOD ctl I00 Returned to Node MD6NOD\r', b'12:00 Returned to Node MD6NOD\r'):
            with self.subTest(line=line):
                self.assertIsNone(parse_answer(line))

    def test_bare_connected_to_still_no_answer(self):
        """ only the way back may come without a prefix: a bare 'Connected to' stays none (text of a station) """
        self.assertIsNone(parse_answer(b'Connected to MD3DIG\r'))
        self.assertEqual(parse_answer(b'*** Connected to MD3DIG\r'), (False, 'MD3DIG', ''))


class TestWayBack(_Base):
    def setUp(self):
        super().setUp()
        self.events = _Events()
        self.conn._popt_handler.ui_events = self.events

    def onward(self, call: bytes):
        self.send(b'C ' + call + b'\r')
        self.assertTrue(self.rx(b'NOD:MD6NOD} Connected to ' + call + b'\r'))

    def nodes(self):
        return [f['node'] for k, f in self.events.got if k == 'livepath']

    def test_there_and_back(self):
        """ the live report: connected to MD3DIG with the BPQ stay flag, 'q', its good-bye, 'Returned to Node' """
        self.send(b'C 1 MD3DIG S\r')
        self.assertTrue(self.rx(b'NOD:MD6NOD} Connected to MD3DIG\r'))
        self.assertEqual(self.conn.to_call_str, 'MD3DIG')
        self.send(b'q\r')
        self.assertFalse(self.rx(b'MD3DGI:MD3DIG} Bis bald\r'))
        self.assertEqual(self.conn.to_call_str, 'MD3DIG')
        self.assertTrue(self.rx(b'Returned to Node NOD:MD6NOD\r'))
        self.assertEqual(self.conn.to_call_str, 'MD6NOD')
        self.assertIs(self.conn.call_by_reconnect, True)
        self.assertEqual(self.nodes(), ['MD3DIG', 'MD6NOD'])

    def test_two_deep_and_back_step_by_step(self):
        self.onward(b'MD3DIG')
        self.send(b'C MD4NOD\r')
        self.assertTrue(self.rx(b'MD3DIG} Connected to MD4NOD\r'))
        self.assertEqual(self.conn.to_call_str, 'MD4NOD')
        self.assertTrue(self.rx(b'Reconnected to MD3DIG\r'))
        self.assertEqual(self.conn.to_call_str, 'MD3DIG')
        self.assertTrue(self.rx(b'Returned to Node NOD:MD6NOD\r'))
        self.assertEqual(self.conn.to_call_str, 'MD6NOD')
        self.assertEqual(self.nodes(), ['MD3DIG', 'MD4NOD', 'MD3DIG', 'MD6NOD'])

    def test_two_deep_back_at_once(self):
        self.onward(b'MD3DIG')
        self.send(b'C MD4NOD\r')
        self.assertTrue(self.rx(b'MD3DIG} Connected to MD4NOD\r'))
        self.assertTrue(self.rx(b'returned to node md6nod\r'))
        self.assertEqual(self.conn.to_call_str, 'MD6NOD')
        self.assertFalse(self.rx(b'Reconnected to MD3DIG\r'))       # off the stack now
        self.assertEqual(self.conn.to_call_str, 'MD6NOD')

    def test_unknown_return_text_stays(self):
        self.onward(b'MD3DIG')
        for line in (b'Returned to Node MD9EVL\r', b'Returned to Node MD6NOD-1\r', b'Returned to the menu\r',
                     b'Reconnected to MD3DIG\r', b'Returned to Node OTHER\r'):
            with self.subTest(line=line):
                self.assertFalse(self.rx(line))
                self.assertEqual(self.conn.to_call_str, 'MD3DIG')
        self.assertEqual(self.nodes(), ['MD3DIG'])

    def test_stored_hop_not_the_line(self):
        """ WEITER_CONNECT 3.3: the stored alias and call, never those of the line """
        self.conn._to_call_alias = 'NOD'
        self.onward(b'MD3DIG')
        self.assertTrue(self.rx(b'Returned to Node MD6NOD\r'))
        self.assertEqual(self.conn.to_call_str, 'MD6NOD')

    def test_on_the_start_hop_nothing(self):
        self.assertFalse(self.rx(b'Returned to Node NOD:MD6NOD\r'))
        self.assertEqual(self.conn.to_call_str, 'MD6NOD')
        self.assertEqual(self.nodes(), [])


if __name__ == '__main__':
    unittest.main()
