"""Phase 7: transit lock, NRR over a chosen first hop, routing traffic monitor."""
import unittest

from ax25.ax25_netrom import codec
from core.routing.config import normalize_link
from core.routing.traffic import TrafficMeter, classify
from tests.test_routing_sim import RoutingSimBase, pump


class TestTransitLock(RoutingSimBase):
    def lock_b(self):
        pb = self.b.db.find_peer('AAA')
        pb.no_transit_with = frozenset({'CCC'})

    def test_nrr_not_forwarded(self):
        self.advance(15)
        self.lock_b()
        uid, err = self.a.route_trace('CCC')
        self.assertTrue(uid)
        pump()
        self.assertEqual(self.b.counters.get('nrr_transit_blocked'), 1)
        self.assertFalse(self.c.counters.get('nrr_returned'))

    def test_symmetric_and_without_lock(self):
        self.advance(15)
        self.assertFalse(self.b.transit_blocked(self.b.db.find_peer('AAA'), self.b.db.find_peer('CCC')))
        self.b.db.find_peer('CCC').no_transit_with = frozenset({'AAA'})
        self.assertTrue(self.b.transit_blocked(self.b.db.find_peer('AAA'), self.b.db.find_peer('CCC')))
        self.assertTrue(self.b.transit_blocked(self.b.db.find_peer('CCC'), self.b.db.find_peer('AAA')))

    def test_l3_transit_dropped(self):
        self.advance(15)
        self.lock_b()
        frame = codec.encode_info('AAA', 'CCC', 10, 1, 1, 0, 0, b'test')
        before = self.c.counters.get('l3_dropped', 0)
        self.b.l3.rx_frame(self.b.db.find_peer('AAA'), frame)
        pump()
        self.assertEqual(self.b.counters.get('l3_transit_blocked'), 1)
        self.assertEqual(self.c.counters.get('l3_dropped', 0), before)

    def test_config_normalised(self):
        link = normalize_link(dict(call='TEST01', no_transit_with=['cb0saw', 'TEST01', 'CB0SAW-0', '']))
        self.assertEqual(link['no_transit_with'], ['CB0SAW'])


class TestFirstHop(RoutingSimBase):
    def test_forced_first_hop(self):
        self.advance(15)
        uid, err = self.a.route_trace('CCC', via='BBB')
        self.assertEqual(err, '')
        pump()
        result = self.a.get_route_traces()[-1]
        self.assertEqual(result['status'], 'ok')
        self.assertTrue(result['forced'])
        self.assertEqual(result['via'], 'BBB')

    def test_unknown_neighbour(self):
        self.advance(15)
        uid, err = self.a.route_trace('CCC', via='XXX')
        self.assertEqual(uid, 0)
        self.assertIn('no active link', err)

    def test_neighbour_must_report_dest(self):
        self.advance(15)
        self.a.db.find_peer('BBB').routes.pop('CCC', None)
        peer, err = self.a.nrr.first_hop('CCC', 'BBB')
        self.assertIsNone(peer)
        self.assertIn('not reported', err)


class TestTraffic(RoutingSimBase):
    def test_kinds_counted(self):
        self.advance(15)
        self.a.route_trace('CCC')
        pump()
        self.a.traffic.minute_tick()
        snap = self.a.traffic.snapshot()
        port = snap['ports'][0]
        self.assertIn('inp', port['kinds'])
        self.assertIn('l3rtt', port['kinds'])
        self.assertIn('nrr', port['kinds'])
        self.assertTrue(port['overhead'][0] > 0 and port['overhead'][1] > 0)
        self.assertEqual(port['payload'], [0, 0])
        self.assertEqual(snap['peers'][0]['call'], 'BBB')

    def test_classify(self):
        self.assertEqual(classify(codec.encode_broad_header('AAA')), 'l3rtt')
        self.assertEqual(classify(codec.encode_info('AAA', 'BBB', 10, 1, 1, 0, 0, b'x')), 'l4data')
        self.assertEqual(classify(codec.encode_disconnect('AAA', 'BBB', 10, 1, 1)), 'l4ctl')
        self.assertEqual(classify(codec.encode_nodes_broadcast('NODEA', [])), 'nodes')


class TestPortLoad(unittest.TestCase):
    def test_load_from_port_counters(self):
        now = [1000.0]
        counters = {1: (0, 0, 0, 0)}
        meter = TrafficMeter(lambda: counters, lambda pid: ('Funk', 1200), clock=lambda: now[0])
        meter.minute_tick()                     # first sample: no delta yet
        now[0] += 60
        counters = {1: (4500, 4500, 10, 10)}    # 9000 bytes in 60 s = 72000 bit / 72000 bit -> 100 %
        meter.count('TX', 'BBB', 1, b'', size=900, kind='nodes')
        meter.minute_tick()
        port = meter.snapshot()['ports'][0]
        self.assertAlmostEqual(port['load_last'], 100.0, places=1)
        self.assertAlmostEqual(port['routing_share'], 10.0, places=1)
        hour = meter.take_hour()
        self.assertEqual(hour['traffic']['1']['nodes'], [0, 900])
        self.assertAlmostEqual(hour['ports']['1']['load_max'], 100.0, places=1)
        self.assertEqual(meter.take_hour()['traffic'], {})


if __name__ == '__main__':
    unittest.main()
