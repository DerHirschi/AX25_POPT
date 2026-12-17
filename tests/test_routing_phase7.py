"""Phase 7: transit lock, NRR over a chosen first hop, routing traffic monitor."""
import time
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


class TestRouteCheck(RoutingSimBase):
    def setUp(self):
        super().setUp()
        from core.routing.config import getNew_check_cfg
        self.cfg = getNew_check_cfg()
        self.a.check.configure(self.cfg)
        self.advance(15)

    def configure(self, **values):
        self.cfg.update(values)
        self.a.check.configure(self.cfg)

    def test_single_failure_never_dead(self):
        chk = self.a.check
        chk.observe('CCC', 'BBB', False, 'l4')
        chk.observe('CCC', 'BBB', False, 'l4')
        chk.observe('CCC', 'BBB', False, 'l4')
        # passive failures alone are not enough
        self.assertEqual(chk.pairs[('CCC', 'BBB')].state, 'suspect')
        chk.observe('CCC', 'BBB', False, 'nrr', active=True)
        self.assertEqual(chk.pairs[('CCC', 'BBB')].state, 'dead')
        # default effect off: display only, the route still works
        _n, peer, quality = self.a.db.iscall('CCC')
        self.assertTrue(quality)

    def test_effect_blocks_and_restores(self):
        self.configure(effect=True, min_gap=30)
        chk = self.a.check
        pa = self.a.db.find_peer('BBB')
        before = pa.routes['CCC'].quality
        for _ in range(3):
            chk.observe('CCC', 'BBB', False, 'nrr', active=True)
        self.assertEqual(chk.pairs[('CCC', 'BBB')].state, 'dead')
        self.assertEqual(pa.routes['CCC'].quality, 0)
        # reports of BBB for CCC are ignored while locked
        self.a.db.update_route(pa, 'CCC', before)
        self.assertEqual(pa.routes['CCC'].quality, 0)
        # two successes (spaced by min_gap) reactivate, the last report is restored (INP)
        chk.observe('CCC', 'BBB', True, 'nrr', active=True)
        chk.pairs[('CCC', 'BBB')].last_ok_count -= 31
        chk.observe('CCC', 'BBB', True, 'nrr', active=True)
        self.assertEqual(chk.pairs[('CCC', 'BBB')].state, 'ok')
        self.assertEqual(pa.routes['CCC'].quality, before)

    def test_max_block(self):
        self.configure(effect=True)
        chk = self.a.check
        for _ in range(3):
            chk.observe('CCC', 'BBB', False, 'nrr', active=True)
        chk.pairs[('CCC', 'BBB')].since -= 121 * 60
        chk.tick()
        self.assertEqual(chk.pairs[('CCC', 'BBB')].state, 'ok')
        self.assertTrue(self.a.db.find_peer('BBB').routes['CCC'].quality)

    def test_manual_block(self):
        self.configure(blocked=[['CCC', 'BBB']])
        self.assertEqual(self.a.db.find_peer('BBB').routes['CCC'].quality, 0)
        self.configure(blocked=[])
        self.assertTrue(self.a.db.find_peer('BBB').routes['CCC'].quality)

    def test_nrr_result_feeds_state(self):
        self.a.route_trace('CCC')
        pump()
        state = self.a.check.pairs[('CCC', 'BBB')]
        self.assertEqual(state.events[-1][1], True)
        self.assertEqual(self.a.check.paths['CCC'], ['AAA', 'BBB', 'CCC', 'BBB', 'AAA'])
        self.assertEqual(self.a.check.sent['manual'], 1)

    def test_planner_off_by_default(self):
        self.a.check.tick()
        self.assertEqual(self.a.check.pause, 'off')
        self.assertFalse(self.a.nrr.pending)

    def test_cyclic_with_gap_and_per_dest(self):
        self.configure(cyclic=True)
        chk = self.a.check
        chk.tick()
        self.assertEqual(chk.sent['auto'], 1)
        pump()
        chk.tick()
        self.assertEqual(chk.pause, 'gap')
        chk.next_auto = 0
        for _ in range(5):
            chk.tick()
            pump()
            chk.next_auto = 0
        # every destination only once per interval (BBB and CCC)
        self.assertEqual(chk.sent['auto'], 2)
        self.assertEqual(chk.pause, 'idle')

    def test_budget(self):
        self.configure(cyclic=True, bytes_hour=500)
        chk = self.a.check
        chk.budget.append((time.time(), 480))
        chk.tick()
        self.assertEqual(chk.pause, 'budget')
        self.assertEqual(chk.sent['auto'], 0)

    def test_on_demand_after_suspicion(self):
        self.configure(on_demand=True)
        chk = self.a.check
        chk.observe('CCC', 'BBB', False, 'l4')
        chk.tick()
        self.assertEqual(chk.sent['auto'], 1)
        self.assertEqual(list(self.a.nrr.pending.values())[0]['dest'], 'CCC')

    def test_node_lost_is_no_signal(self):
        from types import SimpleNamespace
        cir = SimpleNamespace(l3node='CCC', end_cause='node_lost')
        self.a.check.l4_result(cir, 'failure')
        self.assertNotIn(('CCC', 'BBB'), self.a.check.pairs)
        cir.end_cause = ''
        self.a.check.l4_result(cir, 'failure')
        self.assertEqual(self.a.check.pairs[('CCC', 'BBB')].state, 'suspect')


class TestCheckView(RoutingSimBase):
    def test_show_check(self):
        from core.routing.cli_view import show_check
        from core.routing.config import getNew_check_cfg
        self.a.check.configure(getNew_check_cfg())
        self.advance(15)
        for _ in range(3):
            self.a.check.observe('CCC', 'BBB', False, 'nrr', active=True)
        text = show_check(self.a.check.snapshot())
        self.assertIn('effect off', text)
        self.assertIn('dead, ignored', text)
        self.assertIn('CCC', text)
