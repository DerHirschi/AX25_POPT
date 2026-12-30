"""
NETROM-106 (2) (KOORDINATION, operation 2.127.63): 'X: L3RTT timeout -> link reset' stood twice within one second.
The link ends in the core thread a moment after the request; the next second saw the same old measurement and
asked again. Now one reset per timeout, with its reason in the 'down' line (own DISC: L3RTT timeout). K8: the
reset is a 'reset' request and the peer is down at once.
Calls are free inventions.
"""
import unittest

import cli  # noqa: F401  (import order: avoids circular imports)
from core.routing.constants import L3_RTT_TIMEOUT
from tests import test_routing_sim as rsim


class TestL3rttResetOnce(rsim.RoutingSimBase):
    typ_ab = rsim.INP
    typ_bc = rsim.INP

    def _timeout(self):
        peer = self.a.db.find_peer('BBB')
        peer.rttstart = 1
        peer.rtt_l2_progress = 0
        self.a._sim_t = 1 + (L3_RTT_TIMEOUT + 1) * 100
        self.a.links._requests.clear()
        return peer

    def test_one_reset_per_timeout(self):
        peer = self._timeout()
        conn = peer.conn
        n0 = len([1 for _t, k, _x in self.a.db.changes if k == 'rtt'])
        for _ in range(3):
            self.a.l3.l3rtt_service()
            self.a._sim_t += 100
        resets = [x for _t, k, x in self.a.db.changes if k == 'rtt'][n0:]
        self.assertEqual(resets, ['BBB: L3RTT timeout -> link reset'])
        # K8: a routing reset (routes at once, hard L2 end in the core thread); the peer has no link any more
        self.assertEqual([a for a, _c in self.a.links._requests], ['reset'])
        self.assertIsNone(peer.conn)
        self.assertEqual(conn.l3_disco_why, 'L3RTT timeout')

    def test_counter_check_echo_in_time_no_reset(self):
        peer = self._timeout()
        self.a._sim_t = 1 + (L3_RTT_TIMEOUT - 5) * 100
        self.a.l3.l3rtt_service()
        self.assertEqual(self.a.links._requests, type(self.a.links._requests)())
        self.assertTrue(peer.rttstart)


if __name__ == '__main__':
    unittest.main()
