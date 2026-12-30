"""
K8 (interop R82, check with a silent Xnet, link type I): 'deferral ends: no L2 progress for 180 s, link reset' was
logged, but the DISC came 5:22 min later: L3 frames of the link still waited, and the reset only asked L2 for an
orderly end, which waits up to DISCO_FLUSH_S (300 s) without progress. All that time the neighbour stayed up with
its routes and nodes - routing over a dead link. Now a routing link reset (L3RTT timeout) takes the routes back at
once and ends the L2 link at once: the second conn_disco() (hard end) sends the DISC now and drops the waiting
frames; without waiting data the first call sends the DISC as before. A late L2 end of the old connection changes
nothing. Course of the capture with the calls of the simulation (A = PoPT, B = the silent neighbour, C behind it).
Spec: doc/protokolle/netrom_popt_deviations.md.
"""
import logging
import unittest

from cfg import log_helpers
from core.routing.constants import INP, L3_RTT_TIMEOUT
from tests.test_routing_sim import WIRE, RoutingSimBase


class _L2End:
    """ the L2 side of the link as far as the reset needs it: conn_disco() as in AX25Conn (the first call waits
    while data is left, the next one ends the link at once) """

    def __init__(self, conn, waiting: bool):
        self.conn, self.waiting, self.calls, self.hard = conn, waiting, 0, False
        conn._await_disco = False
        conn.conn_disco = self.conn_disco

    def conn_disco(self):
        self.calls += 1
        if self.conn._await_disco:
            self.hard = True                    # DISC now, the waiting frames dropped
            self.conn._await_disco = False
        elif self.waiting:
            self.conn._await_disco = True       # orderly end: waits up to DISCO_FLUSH_S for the data


class ResetTakesTheRoutesAtOnce(RoutingSimBase):
    typ_ab = INP

    def setUp(self):
        super().setUp()
        disabled = logging.root.manager.disable
        logging.disable(logging.NOTSET)
        self.addCleanup(logging.disable, disabled)
        log_helpers._THROTTLE.reset()
        self.advance_minutes(2)
        self.peer = self.a.db.find_peer('BBB')
        self.conn = self.peer.conn
        self.conn.vs = self.conn.vr = 0
        self.conn.rx_frame_count = 0
        self.conn.tx_buf_unACK = {}
        self.assertIs(self.a.db.find_best('CCC')[1], self.peer, 'the route to C runs over B')

    def silent_neighbour(self, waiting=True):
        """ B goes silent with our frames waiting: the measurement runs out, no L2 progress; the reset follows """
        l2 = _L2End(self.conn, waiting)
        self.a.l3.send_l3srtt_frame(self.peer)
        WIRE.clear()
        for _second in range(L3_RTT_TIMEOUT + 5):
            self.a._sim_t += 100
            self.a.l3.l3rtt_service()
            WIRE.clear()
            if self.peer.conn is None:
                break
        return l2

    def test_routes_and_link_gone_at_the_reset(self):
        """ before: the peer stayed up with its routes until L2 sent the DISC (5:22 min later in the capture) """
        l2 = self.silent_neighbour()
        self.assertIsNone(self.peer.conn)
        self.assertEqual(self.peer.link_state, 'down')
        self.assertIsNone(self.a.db.find_best('CCC')[1], 'no route over the dead link')
        self.assertEqual(l2.calls, 0, 'L2 is ended in the core thread')
        self.a.links.core_task()
        self.assertEqual((l2.calls, l2.hard), (2, True), 'data waited: the second call ends the link at once')

    def test_without_waiting_data_one_disc_as_before(self):
        l2 = self.silent_neighbour(waiting=False)
        self.a.links.core_task()
        self.assertEqual((l2.calls, l2.hard), (1, False))
        self.assertIsNone(self.a.db.find_best('CCC')[1])

    def test_down_line_says_why(self):
        self.silent_neighbour()
        downs = [text for text in (getattr(c, 'text', str(c)) for c in self.a.db.changes) if 'down' in text]
        self.assertTrue([t for t in downs if 'BBB' in t and 'L3RTT timeout' in t], downs)
        self.assertEqual(self.peer.stats['resets'], 1)

    def test_late_l2_end_of_the_old_link_changes_nothing(self):
        self.silent_neighbour()
        self.a.links.core_task()
        resets = self.peer.stats['resets']
        self.a._link_down(self.conn, '', 'DISC from neighbour')        # L2 reports the end later
        self.assertEqual(self.peer.stats['resets'], resets)
        self.assertEqual(self.peer.link_state, 'down')

    def test_other_disconnects_stay_orderly(self):
        """ sysop, config, idle N-: disconnect() as before - no hard end, routes until L2 reports the end """
        l2 = _L2End(self.conn, waiting=True)
        self.a.links.disconnect(self.peer, 'by sysop')
        self.a.links.core_task()
        self.assertEqual((l2.calls, l2.hard), (1, False))
        self.assertIs(self.peer.conn, self.conn)


if __name__ == '__main__':
    unittest.main()
