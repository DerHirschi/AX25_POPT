"""
TB-NR-1 (KOORDINATION>PRP-79): a N- neighbour that never sends NODES broadcasts (Linux kernel NET/ROM without
netromd, link N-, ROUTES <call> QUAL=200) lost its route every minute while the L2 link stood (routing.log:
'clear: routes via MD9IPN dropped', 'node-' every 60 s; IP answers dropped as netrom_unreachable).
Two causes: the fixed quality came only with a first broadcast (q 0: never reachable), and OBSinitTimer
(obs_tick) dropped the route to the neighbour itself. With a fixed quality the neighbour stays reachable;
what it reported still ages out; without a fixed quality TNN behaviour is unchanged.
"""
import unittest

from ax25.ax25_netrom import codec
from core.routing.constants import THENET, DG, OBC_BRO, ROUTE_TIMEOUT
from tests.test_routing_sim import WIRE, ENGINES, FakeConn, make_engine, link, pump, run_seconds


class SilentThenetNeighbour(unittest.TestCase):
    quality = 200

    def setUp(self):
        WIRE.clear()
        ENGINES.clear()
        self.a = make_engine('MD1AAA', 'NODEA', [('MD9IPN', THENET)])
        self.b = make_engine('MD9IPN', 'NODEB', [('MD1AAA', THENET)])
        for eng in (self.a, self.b):
            ENGINES[eng.node_call] = eng
            eng._sim_t = 0
            eng.tic10 = (lambda e: (lambda: e._sim_t))(eng)
            for peer in eng.db.peers:
                peer.constatus = False      # permanent link, as in the test network
        self.peer = self.a.db.find_peer('MD9IPN')
        self.peer.cfg_quality = self.quality                    # ROUTES MD9IPN QUAL=200 (route_quality)
        self.b.send_nodes_ui = lambda *_a, **_k: None           # the kernel never broadcasts
        self.b.l3.broadcast_bake = lambda: None
        link(self.a, self.b)
        pump()

    def minutes(self, n):
        for _ in range(n):
            for _s in range(60):
                self.a._sim_t += 100
                self.b._sim_t += 100
                run_seconds((self.a, self.b), 1)
            self.a.l3.obs_tick()
            self.a.db.minute_tick(self.a.params['l3_max_lt'])
            self.a.db.drop_unreachable_nodes()
            yield self.a.db.iscall('MD9IPN', DG)

    def test_fixed_quality_from_the_link_up(self):
        list(self.minutes(1))
        self.assertEqual(self.peer.quality, 200)
        self.assertEqual(self.peer.obscnt, 0)                   # no broadcast came

    def test_neighbour_stays_reachable_minute_after_minute(self):
        changes = []
        self.a.db.log_change = lambda kind, text: changes.append((kind, text))
        for node, best, quality in self.minutes(65):        # beyond OBC_BRO and the route lifetime
            self.assertIsNotNone(node)
            self.assertIs(best, self.peer)
            self.assertTrue(quality)
        self.assertFalse([c for c in changes if c[0] == 'clear'])

    def test_reported_destinations_still_age_out(self):
        list(self.minutes(1))
        self.a.db.add_route(self.peer, 'MD9XYZ', 50)            # learned from an earlier broadcast
        self.assertIsNotNone(self.a.db.iscall('MD9XYZ', DG)[1])
        list(self.minutes(1))
        self.assertNotIn('MD9XYZ', self.peer.routes)
        self.assertIsNone(self.a.db.iscall('MD9XYZ', DG)[1])
        self.assertIn('MD9IPN', self.peer.routes)


class SilentThenetNeighbourOnDemand(SilentThenetNeighbour):
    """ TW-R77-1: the default N- link (constatus 1, on demand) gets no L3 measurement; after broadcasts that
    stopped, the route to the neighbour with QUAL stayed only until ROUTE_TIMEOUT (60 min) """

    def setUp(self):
        super().setUp()
        self.peer.constatus = True
        self.a.l3.rx_ui_broadcast(self.peer, codec.encode_nodes_header('NODEB'))   # it spoke once
        self.assertTrue(self.peer.on_demand)
        self.assertIn('MD9IPN', self.peer.routes)

    def test_fixed_quality_from_the_link_up(self):
        list(self.minutes(1))
        self.assertEqual(self.peer.quality, 200)

    def test_reported_destinations_still_age_out(self):
        self.peer.obscnt = 1                                    # its broadcast lifetime runs out now
        super().test_reported_destinations_still_age_out()

    def test_route_outlives_the_route_timeout(self):
        for _node, best, quality in self.minutes(ROUTE_TIMEOUT + OBC_BRO + 5):
            self.assertIs(best, self.peer)
            self.assertTrue(quality)


class KernelNeighbourAsInTheField(unittest.TestCase):
    """ Field test R77 (DEV-TestBBS): the kernel node connects in (link N-, QUAL 200, constatus as default),
    sends neither broadcasts nor answers to a measurement. On 63a4336dd: netrom_unreachable from the first
    second (L3SRTT ----, NODES empty) - the fixed quality waited for a measurement that never came """
    quality = 200

    def setUp(self):
        WIRE.clear()
        ENGINES.clear()
        self.a = make_engine('MD1AAA', 'NODEA', [('MD9IPN', THENET)])
        ENGINES['MD1AAA'] = self.a
        self.a._sim_t = 0
        self.a.tic10 = lambda: self.a._sim_t
        self.peer = self.a.db.find_peer('MD9IPN')
        self.peer.cfg_quality = self.quality
        self.assertTrue(self.peer.constatus)                    # the default: N- link on demand
        conn = FakeConn(self.a, 'MD1AAA', 'MD9IPN')
        conn.other = FakeConn(None, 'MD9IPN', 'MD1AAA')         # frames to the kernel: dropped below
        conn.is_incoming_conn = True                            # the kernel connected in
        self.a._handle(('link_up', conn))
        WIRE.clear()

    def minutes(self, n):
        for _ in range(n):
            for _s in range(60):
                self.a._sim_t += 100
                run_seconds((self.a,), 1)
                WIRE.clear()                                    # the kernel answers nothing
            self.a.l3.obs_tick()
            self.a.db.minute_tick(self.a.params['l3_max_lt'])
            self.a.db.drop_unreachable_nodes()
            yield self.a.db.iscall('MD9IPN', DG)

    def test_reachable_from_the_link_up(self):
        node, best, quality = self.a.db.iscall('MD9IPN', DG)
        self.assertIsNotNone(node)
        self.assertIs(best, self.peer)
        self.assertTrue(quality)
        self.assertEqual(self.peer.quality, 200)

    def test_stays_reachable_beyond_the_route_timeout(self):
        for _node, best, quality in self.minutes(ROUTE_TIMEOUT + OBC_BRO + 5):
            self.assertIs(best, self.peer)
            self.assertTrue(quality)
        self.assertEqual(self.peer.stats['rx_rtt'], 0)          # no measurement came in all that time
        self.assertEqual(self.peer.stats['rx_nodes'], 0)        # and no broadcast

    def test_without_fixed_quality_unreachable_as_in_tnn(self):
        self.a.db.clear_peer(self.peer)
        self.peer.quality, self.peer.cfg_quality = 0, 0
        self.a.l3.fixed_quality_up(self.peer)
        self.assertIsNone(self.a.db.iscall('MD9IPN', DG)[1])


class SilentThenetNeighbourWithoutFixedQuality(SilentThenetNeighbour):
    """ TNN as before: no ROUTES QUAL= -> quality only with a broadcast, the route goes every minute """
    quality = 0

    def test_fixed_quality_from_the_link_up(self):
        list(self.minutes(1))
        self.assertEqual(self.peer.quality, 0)

    def test_neighbour_stays_reachable_minute_after_minute(self):
        for _node, best, quality in self.minutes(2):
            self.assertFalse(best is not None and quality)

    def test_reported_destinations_still_age_out(self):
        list(self.minutes(1))
        self.a.db.add_route(self.peer, 'MD9XYZ', 50)
        list(self.minutes(1))
        self.assertNotIn('MD9XYZ', self.peer.routes)
        self.assertNotIn('MD9IPN', self.peer.routes)


if __name__ == '__main__':
    unittest.main()
