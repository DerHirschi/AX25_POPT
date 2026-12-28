"""
Testwache R77, TB-NR-1 (blind, from the coordination's description of the PRP fix only):
  ROUTES <call> QUAL= of an N- (TheNet) link is a fixed quality. It holds from the measurement after the link set-up on;
  with QUAL, the route to the neighbour itself survives obs_tick (the N- neighbour fell silent), while the
  destinations it reported go on ageing; without QUAL, TNN behaviour is unchanged (obs_tick drops every route of the
  silent neighbour, the neighbour too).
Harness: the three engines of test_routing_sim (A -N-> B, B sees A as N- after A's UI broadcast). A minute here is
the core's minute service (core/routing/engine.py second % 60): broadcast_bake, obs_tick, minute_tick,
drop_unreachable_nodes. Calls of the sim (AAA/BBB/CCC, DDD made up), no addresses.
"""
import os
import unittest

import cli  # noqa: F401
from core.routing.constants import OBC_BRO, OBC_INI, THENET
from core.routing.link_manager import LinkManager
from test_routing_sim import TestTheNet

QUAL = 150          # a fixed quality well apart from Min-Quality


class _Base(TestTheNet):
    qual = 0

    def test_thenet_detection_bake_and_obs(self):       # the inherited test, not run twice
        pass

    def setUp(self):
        super().setUp()
        self.pb = self.b.db.find_peer('AAA')
        LinkManager.apply_route_quality([self.pb], {'AAA': self.qual} if self.qual else {})
        self.advance(25)
        self.advance_minutes(2)
        self.assertEqual(self.pb.typ, THENET, 'B treats A as N-')
        self.min_q = self.b.params['min_quality']

    def minute(self, silent=True):
        """ one minute of the core's minute service; silent: A sends no more broadcasts """
        if silent:
            self.a.l3.broadcast_bake = lambda: None
        self.advance(60)
        for eng in (self.a, self.b, self.c):
            eng.l3.broadcast_bake()
            eng.l3.obs_tick()
            eng.db.minute_tick(eng.params['l3_max_lt'])
            eng.db.drop_unreachable_nodes()
        self.pump_all()

    def pump_all(self):
        from test_routing_sim import pump
        pump()

    def report(self, dest='DDD', quality=100):
        """ a destination A reported to B (as rx_broadcast would put it) """
        node = self.b.db.add_route(self.pb, dest, quality)
        self.assertIsNotNone(node)
        return node

    def neighbour_way(self):
        return self.b.db.iscall('AAA')


class WithQual(_Base):
    qual = QUAL

    def test_fixed_quality_after_link_up(self):
        """ after the link set-up and its first measurement / broadcast the link counts QUAL, not Min-Quality """
        self.assertEqual(self.pb.quality, QUAL)
        self.minute(silent=False)
        self.assertEqual(self.pb.quality, QUAL, 'the fixed quality holds over the next minutes')

    def test_fixed_quality_set_before_the_link_holds(self):
        """ a link reset (measurement 0) and new broadcasts do not replace the fixed quality """
        self.b.db.reset_peer(self.pb)
        self.advance(25)
        self.advance_minutes(2)
        self.assertEqual(self.pb.quality, QUAL)

    def test_neighbour_route_survives_obs(self):
        """ A falls silent for longer than obcbro: the way to A itself stays, with the fixed quality """
        self.pb.obscnt = 1
        for _ in range(3):
            self.minute()
        node, peer, quality = self.neighbour_way()
        self.assertIs(peer, self.pb, 'the route to the N- neighbour with QUAL survives obs_tick')
        self.assertGreater(quality, 0)
        self.assertEqual(self.pb.quality, QUAL)

    def test_reported_destinations_still_age(self):
        """ what A reported goes on ageing: it is gone before the route lifetime ends, A itself is still there """
        self.report('DDD', 100)
        self.assertIs(self.b.db.iscall('DDD')[1], self.pb)
        self.pb.obscnt = 1
        gone = None
        for minute in range(1, OBC_INI):
            self.minute()
            if self.b.db.iscall('DDD')[1] is None:
                gone = minute
                break
        self.assertIsNotNone(gone, 'a reported destination of the silent neighbour aged out')
        self.assertIs(self.neighbour_way()[1], self.pb, f'the neighbour itself stays (minute {gone})')

    @unittest.skipUnless(os.environ.get('POPT_TW_TBNR1_OPEN'), 'TW-R77-1 open question: should the neighbour '
                         'route with QUAL outlive the route timeout? Set POPT_TW_TBNR1_OPEN=1 to run it')
    def test_neighbour_route_outlives_the_route_timeout(self):
        """ TW-R77-1: on 63a4336dd the way to the silent N- neighbour with QUAL survives obs_tick, but its own route
        entry runs out with ROUTE_TIMEOUT (minute 60): a link with a fixed quality is then unusable after an hour
        without broadcast. Expected here (fixed quality = static link): it stays """
        self.pb.obscnt = 1
        for _ in range(OBC_INI + 5):
            self.minute()
        self.assertIs(self.neighbour_way()[1], self.pb)


class WithoutQual(_Base):
    """ counter-check: TNN behaviour unchanged """
    qual = 0

    def test_min_quality_after_link_up(self):
        self.assertEqual(self.pb.quality, self.min_q)

    def test_obs_drops_every_route_of_the_silent_neighbour(self):
        self.report('DDD', 100)
        self.pb.obscnt = 1
        for _ in range(3):
            self.minute()
        self.assertFalse(self.pb.routes, 'TNN: obs_tick drops all routes of the silent N- neighbour')
        self.assertIsNone(self.neighbour_way()[1])
        self.assertIsNone(self.b.db.iscall('DDD')[1])
        self.assertGreater(self.pb.quality, 0, 'THENETMOD: the link quality itself stays')


if __name__ == '__main__':
    unittest.main()
