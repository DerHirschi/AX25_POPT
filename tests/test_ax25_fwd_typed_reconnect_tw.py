"""
fwd_connect 6. after a reconnect (SECURITY>CORE-35, WEITER_CONNECT.md 3.6, KOORDINATION R65): independent tests of
DEV-Testwache. A node's short command ('m') is taken again after 'B' back to a hop we proved ourselves; a hop taken
from a node's line (alias, short command) or without its stored state never counts; a reconnect uses the window up
and stays unproven for SYS auto login and CLI rights. Calls and aliases invented (MD<n>xxx).
"""
import unittest

try:
    from test_ax25_fwd_typed_r65 import _Base, ANSWER
    from ax25.ax25_l3.fwd_connect import fwd_state
    HAVE = True
except ImportError:
    _Base, HAVE = unittest.TestCase, False

BOX = b'*** Connected to BOX:MD6BBS\r'
BACK = b'*** reconnected to MD6NOD\r'


@unittest.skipUnless(HAVE, 'fwd_connect 6. (typed connect, R65) not here')
class TestTypedAfterReconnect(_Base):
    def taken(self, frame):
        self.rx(frame)
        return self.conn.to_call_str

    def m_box(self):
        self.send(b'm\r')
        return self.taken(BOX)

    def test_m_b_m_at_the_same_node(self):
        self.assertEqual(self.m_box(), 'MD6BBS')
        self.send(b'B\r')
        self.assertEqual(self.taken(BACK), 'MD6NOD')
        self.assertIs(self.conn.call_by_reconnect, True)        # stays unproven for SYS auto login / CLI rights
        self.assertIs(self.conn.call_by_alias, False)
        self.assertEqual(self.m_box(), 'MD6BBS')                # second 'm' taken
        self.assertIs(self.conn.call_by_alias, True)
        self.assertIn('(unbestätigt)', self.log_book.info.call_args[0][0])

    def test_m_b_m_b_m_three_times(self):
        for _ in range(3):
            self.assertEqual(self.m_box(), 'MD6BBS')
            self.send(b'B\r')
            self.assertEqual(self.taken(BACK), 'MD6NOD')

    def test_reconnect_to_a_foreign_call_or_other_ssid_not_taken(self):
        self.m_box()
        for frame in (b'*** reconnected to MD9EVL\r', b'*** reconnected to MD6NOD-1\r',
                      b'*** reconnected to MD6BBS-1\r'):
            with self.subTest(frame=frame):
                self.send(b'B\r')
                self.assertEqual(self.taken(frame), 'MD6BBS')    # no hop below: ignored
        self.send(b'm\r')                                       # at the box (alias hop): still no short command
        self.assertEqual(self.taken(b'*** Connected to EVL:MD9EVL\r'), 'MD6BBS')

    def test_alias_hop_stays_locked(self):
        self.conn.call_by_alias = True                          # the start hop itself came from a node's line
        self.send(b'm\r')
        self.assertEqual(self.taken(BOX), 'MD6NOD')

    def test_box_reached_by_m_is_locked(self):
        self.m_box()
        self.send(b'm\r')
        self.assertEqual(self.taken(b'*** Connected to EVL:MD9EVL\r'), 'MD6BBS')

    def test_hop_without_stored_state_stays_locked(self):
        self.m_box()
        fwd = fwd_state(self.conn)
        fwd.hops = [h[:2] for h in fwd.hops]                     # an entry of an older version: no state
        self.send(b'B\r')
        self.assertEqual(self.taken(BACK), 'MD6NOD')
        self.assertIs(self.conn.call_by_alias, True)            # counts as unproven
        self.send(b'm\r')
        self.assertEqual(self.taken(BOX), 'MD6NOD')

    def test_hop_with_state_not_false_stays_locked(self):
        self.m_box()
        fwd = fwd_state(self.conn)
        fwd.hops = [(h[0], h[1], None) for h in fwd.hops]
        self.send(b'B\r')
        self.taken(BACK)
        self.send(b'm\r')
        self.assertEqual(self.taken(BOX), 'MD6NOD')

    def test_chain_over_two_nodes_and_back(self):
        """ MD6NOD -C-> MD7NOD (expected, proven) -m-> box; B back to MD7NOD, m again; reconnect down to MD6NOD,
            m again """
        self.send(b'C MD7NOD\r')
        self.assertEqual(self.taken(b'*** Connected to MD7NOD\r'), 'MD7NOD')
        self.assertIs(self.conn.call_by_alias, False)
        self.assertEqual(self.m_box(), 'MD6BBS')
        self.send(b'B\r')
        self.assertEqual(self.taken(b'*** reconnected to MD7NOD\r'), 'MD7NOD')
        self.assertEqual(self.m_box(), 'MD6BBS')
        self.send(b'B\r')
        self.assertEqual(self.taken(BACK), 'MD6NOD')            # two hops down at once
        self.assertEqual(self.m_box(), 'MD6BBS')

    def test_forged_reconnect_in_the_frame_of_the_answer(self):
        """ the box user writes 'reconnected to' into the same frame as the connect answer, then a connect line:
            the reconnect uses the window up, so the forged connect after it is never taken """
        self.send(b'm\r')
        self.rx(BOX + BACK + b'*** Connected to EVL:MD9EVL\r')
        self.assertNotEqual(self.conn.to_call_str, 'MD9EVL')
        if self.conn.to_call_str == 'MD6NOD':
            self.assertIs(self.conn.call_by_reconnect, True)    # never proven by a line
        self.rx(b'*** Connected to EVL:MD9EVL\r')               # and later, without a line of ours
        self.assertNotEqual(self.conn.to_call_str, 'MD9EVL')

    def test_reconnect_uses_the_window_of_our_leave_line(self):
        """ our 'B' is a line without connect command, so it opens the window; the reconnect answers it and uses it
            up - a connect line right after it (forged by the box user in the same frame) is not taken """
        self.m_box()
        self.send(b'B\r')
        self.rx(BACK + b'*** Connected to EVL:MD9EVL\r')
        self.assertEqual(self.conn.to_call_str, 'MD6NOD')
        self.rx(b'*** Connected to EVL:MD9EVL\r')
        self.assertEqual(self.conn.to_call_str, 'MD6NOD')

    def test_forged_reconnect_without_our_leave_line(self):
        """ no 'B' of ours: a 'reconnected to' of the box user may bring the call back (AX25-46), but unproven for
            SYS auto login; a connect line after it without a line of ours is not taken """
        self.m_box()
        self.rx(BACK)
        if self.conn.to_call_str == 'MD6NOD':
            self.assertIs(self.conn.call_by_reconnect, True)
        self.rx(BOX)
        self.assertEqual(self.conn.to_call_str, 'MD6NOD' if self.conn.call_by_reconnect else 'MD6BBS')


if __name__ == '__main__':
    unittest.main()
