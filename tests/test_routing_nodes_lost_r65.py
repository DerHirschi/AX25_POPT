"""
R65 hunt: a node that left the table told L4 (node_lost) and IP (node_removed) only in the minute service. Nodes
dropped by a link loss (clear_peer), a link reset (reset_peer) or new links (set_peers) kept their IP announcement
(stale automatic IP/ARP routes) and, with l4_node_gone 0, their circuits. Now one db hook for every loss.
Invented calls MD<n>xxx, RFC 5737 addresses.
"""
import unittest
from unittest import mock

import cli  # noqa: F401  (import order: avoids circular imports)
from ax25.ax25_netrom import codec
from tests import test_routing_sim as rsim

NBR, FAR = 'MD2NBR', 'MD5FAR'


class TestNodesLost(unittest.TestCase):
    def setUp(self):
        self.eng = rsim.make_engine('MD1NOD', 'NODEA', [(NBR, rsim.INP)])
        self.peer = self.eng.db.find_peer(NBR, 0)
        self.peer._apply_type(rsim.INP)
        self.peer.conn = rsim.FakeConn(self.eng, 'MD1NOD', NBR)
        self.peer.set_link_state('up')
        self.eng.l3.rx_inp_broadcast(self.peer, codec.encode_RIF([
            dict(call=NBR, hop_count=0, transport_time=1, alias='NBR'),
            dict(call=FAR, hop_count=1, transport_time=20, alias='FAR', ip='192.0.2.33/32')]))
        self.assertIn(FAR, self.eng.ip.inp.known)
        self.lost = []
        orig = self.eng.l4.node_lost
        patcher = mock.patch.object(self.eng.l4, 'node_lost', side_effect=lambda c: (self.lost.append(c), orig(c)))
        patcher.start()
        self.addCleanup(patcher.stop)

    def check_gone(self):
        self.assertNotIn(FAR, self.eng.db.nodes)
        self.assertNotIn(FAR, self.eng.ip.inp.known)        # IP announcement (and its automatic routes) gone
        self.assertIn(FAR, self.lost)

    def test_link_loss(self):
        self.eng._link_down(self.peer.conn, '', 'test')
        self.check_gone()

    def test_link_reset(self):
        for entry in self.peer.routes.values():
            entry.quality = 0
        self.eng.db.reset_peer(self.peer)
        self.check_gone()

    def test_new_links(self):
        self.eng.db.set_peers([])
        self.check_gone()

    def test_minute_service_once(self):
        self.peer.routes[FAR].quality = self.peer.routes[FAR].reported_quality = 0
        self.eng.db.drop_unreachable_nodes()
        self.check_gone()
        self.assertEqual(self.lost.count(FAR), 1)

    def test_a_failing_part_stops_not_the_other(self):
        with mock.patch.object(self.eng.ip, 'node_removed', side_effect=RuntimeError('x')):
            self.eng._link_down(self.peer.conn, '', 'test')
        self.assertIn(FAR, self.lost)


if __name__ == '__main__':
    unittest.main()
