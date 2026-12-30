"""
K1 (interop R82, Linux netromd): link switch 'broadcast to NODES' (bcast_nodes) for N- and N neighbours. With it the
minute broadcast and the immediate answer to a first NODES UI go to 'NODES' instead of the neighbour's call
(netromd evaluates only frames to NODES); a KISS port sends one broadcast to NODES once a N- neighbour on it has
the switch. Factory False: everything as before (counter-check). Spec: doc/protokolle/netrom_popt_deviations.md 3.24.
"""
import unittest
from unittest import mock

from ax25.ax25_netrom import codec
from core.routing import config as rcfg
from core.routing.constants import THENET
from core.routing.routing_db import Peer
from tests.test_routing_sim import RoutingSimBase


class NormalizeLink(unittest.TestCase):
    def test_factory_off(self):
        self.assertIs(rcfg.getNew_link_cfg()['bcast_nodes'], False)
        self.assertIs(rcfg.normalize_link({'call': 'MD5KNL', 'typ': 'N-'})['bcast_nodes'], False)

    def test_kept_for_n_minus_and_n_only(self):
        for typ, want in (('N-', True), ('N', True), ('N+', False), ('I', False), ('L', False), ('F', False)):
            link = rcfg.normalize_link({'call': 'MD5KNL', 'typ': typ, 'bcast_nodes': True})
            self.assertIs(link['bcast_nodes'], want, typ)

    def test_peer_reads_it(self):
        self.assertTrue(Peer({'call': 'MD5KNL', 'typ': THENET, 'bcast_nodes': True}).bcast_nodes)
        self.assertFalse(Peer({'call': 'MD5KNL', 'typ': THENET}).bcast_nodes)

    def test_remote_and_admin_paths_know_the_key(self):
        from core.routing import routing_ui_port as rup
        self.assertIn('bcast_nodes', rup.LINK_KEYS)
        self.assertIn('bcast_nodes', rup.LINK_BOOLS)


class Targets(RoutingSimBase):
    """ A's neighbour BBB as N- (THENET); what A's broadcasts address """

    def setUp(self):
        super().setUp()
        self.peer = self.a.db.find_peer('BBB')
        self.peer._apply_type(THENET)
        self.peer.obscnt = 60
        self.sent = []
        patcher = mock.patch.object(self.a, 'send_nodes_ui',
                                    side_effect=lambda peer, frame, to_peer=False: self.sent.append(
                                        (peer.call, 'CALL' if to_peer else 'NODES')))
        patcher.start()
        self.addCleanup(patcher.stop)

    def bake(self, axip):
        with mock.patch.object(self.a.links, 'is_axip_port', return_value=axip):
            for _ in range(int(self.a.params['broadcast']) + 1):
                self.a.l3.broadcast_bake()
        return set(self.sent)

    def test_factory_to_the_call_on_kiss_and_axip(self):
        self.assertEqual(self.bake(axip=False), {('BBB', 'CALL')})
        self.sent.clear()
        self.assertEqual(self.bake(axip=True), {('BBB', 'CALL')})

    def test_switch_to_nodes_on_kiss_and_axip(self):
        self.peer.bcast_nodes = True
        self.assertEqual(self.bake(axip=False), {('BBB', 'NODES')})
        self.sent.clear()
        self.assertEqual(self.bake(axip=True), {('BBB', 'NODES')})

    def test_kiss_port_one_bake_to_nodes_when_one_neighbour_has_it(self):
        other = Peer({'call': 'MD5KNL', 'typ': THENET, 'port_id': self.peer.port_id, 'bcast_nodes': True})
        other._apply_type(THENET)
        self.a.db.peers.append(other)
        self.addCleanup(self.a.db.peers.remove, other)
        got = self.bake(axip=False)
        self.assertEqual({t for _c, t in got}, {'NODES'}, got)
        self.assertEqual(len({c for c, _t in got}), 1, 'one bake per port')

    def test_immediate_answer_follows_the_switch(self):
        frame = codec.encode_nodes_broadcast('KNL5', [])
        for switch, want in ((False, 'CALL'), (True, 'NODES')):
            self.sent.clear()
            self.peer.bcast_nodes, self.peer.obscnt = switch, 0
            self.a.l3.rx_ui_broadcast(self.peer, frame)
            self.assertIn(('BBB', want), self.sent, switch)


if __name__ == '__main__':
    unittest.main()
