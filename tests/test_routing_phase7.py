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
        link = normalize_link(dict(call='TEST01', no_transit_with=['md7lnk', 'TEST01', 'MD7LNK-0', '']))
        self.assertEqual(link['no_transit_with'], ['MD7LNK'])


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
        # verify is on by default, but without suspicions or locks nothing is sent
        self.a.check.tick()
        self.assertEqual(self.a.check.pause, 'idle')
        self.assertFalse(self.a.nrr.pending)
        self.configure(verify=False)
        self.a.check.tick()
        self.assertEqual(self.a.check.pause, 'off')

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


class TestHistory(unittest.TestCase):
    def test_write_load_cleanup(self):
        import os
        import tempfile
        from core.routing.history import RoutingHistory, load_history, link_of
        self.assertEqual(link_of('route+', 'CCC via BBB'), 'BBB')
        self.assertEqual(link_of('link', 'TEST01 port 2 down (timeout)'), 'TEST01')
        self.assertEqual(link_of('rtt', 'TEST01: L3RTT timeout -> link reset'), 'TEST01')
        with tempfile.TemporaryDirectory() as path:
            # old file before the writer starts: it cleans up with its first item (race otherwise)
            old = os.path.join(path, 'events_2000-01.jsonl')
            with open(old, 'w') as file:
                file.write('{}\n')
            hist = RoutingHistory(path, keep_days=30)
            hist.start()
            hist.on_change('link', 'TEST01 port 2 down')
            hist.on_change('route-', 'CCC via TEST01')         # counted only
            hist.count('l4_fail', 'TEST01')
            hist.close_hour(time.time(), 12, 2, dict(ok=1, suspect=0, dead=0, manual=0),
                            dict(traffic={'2': {'inp': [10, 20]}}, ports={}), partial=True)
            hist.stop()
            data = load_history(path, time.time() - 7200)
            self.assertEqual([e['k'] for e in data['events']], ['link'])
            self.assertEqual(len(data['hours']), 1)
            record = data['hours'][0]
            self.assertEqual(record['counts'], {'link': 1, 'route-': 1, 'l4_fail': 1})
            self.assertEqual(record['links']['TEST01'], {'link': 1, 'route-': 1, 'l4_fail': 1})
            self.assertEqual(record['traffic']['2']['inp'], [10, 20])
            self.assertTrue(record['partial'])
            self.assertFalse(os.path.exists(old))            # older than keep_days


class TestHistoryStats(unittest.TestCase):
    def make(self):
        hours = []
        base = time.mktime((2026, 12, 1, 0, 0, 0, 0, 0, -1))
        for day in range(5):
            for hour in range(24):
                t = base + day * 86400 + hour * 3600
                link_down = 1 if hour == 3 else 0                      # every night at 03:00
                hours.append(dict(t=t, hour=time.strftime('%Y-%m-%d %H', time.localtime(t)), nodes=100 + hour,
                                  counts={'link': link_down, 'route+': 2}, links={'TEST01': {'link': link_down}},
                                  traffic={'2': {'inp': [100, 50], 'l4data': [10, 0]}},
                                  ports={'2': dict(load_max=5.0, rx=1, tx=1)}))
        return hours

    def test_profile_and_recurring(self):
        from core.routing import history_stats as hs
        hours = self.make()
        self.assertEqual(hs.recurring_hours(hours, 'link_events'), [3])
        self.assertEqual(hs.recurring_hours(hours, 'link_events', link='TEST01'), [3])
        profile = hs.hour_profile(hours, 'route_changes')
        self.assertEqual(profile[5]['mean'], 2.0)
        days, matrix = hs.heatmap(hours, 'link_events')
        self.assertEqual(len(days), 5)
        self.assertEqual(matrix[0][3], 1.0)
        self.assertEqual(hs.value(hours[0], 'overhead_bytes'), 150.0)
        self.assertEqual(hs.value(hours[0], 'payload_bytes'), 10.0)

    def test_merge_partial(self):
        from core.routing import history_stats as hs
        a = dict(t=1000.0, hour='2026-12-01 00', partial=True, nodes=5, nodes_min=4, counts={'link': 1},
                 links={'X': {'link': 1}}, traffic={'2': {'inp': [1, 2]}}, ports={'2': dict(load_max=3.0, rx=1, tx=1)})
        b = dict(t=1100.0, hour='2026-12-01 00', partial=True, nodes=7, nodes_min=6, counts={'link': 2},
                 links={'X': {'link': 2}}, traffic={'2': {'inp': [1, 1]}}, ports={'2': dict(load_max=9.0, rx=2, tx=2)})
        merged = hs.merge_hours([a, b])
        self.assertEqual(len(merged), 1)
        rec = merged[0]
        self.assertEqual(rec['counts']['link'], 3)
        self.assertEqual(rec['links']['X']['link'], 3)
        self.assertEqual(rec['traffic']['2']['inp'], [2, 3])
        self.assertEqual(rec['ports']['2']['load_max'], 9.0)
        self.assertEqual((rec['nodes'], rec['nodes_min']), (7, 4))


class TestCustomRights(unittest.TestCase):
    def test_merge_once_only_for_full_basic(self):
        import core.popt_core  # noqa: F401  (import order of the PoPT config)
        from UserDB.rights_manager import merge_routing_cmds
        from cli.cli_const import CLI_DEF_CMD_ALL, CLI_ROUTING_CMDS, CLI_IP_CMDS
        base = [c for c in CLI_DEF_CMD_ALL if c not in CLI_ROUTING_CMDS + CLI_IP_CMDS]
        full = dict(no_login=list(base), with_login=[])
        self.assertTrue(merge_routing_cmds(full))
        self.assertIn('NODES', full['no_login'])
        self.assertIn('IPROUTE', full['no_login'])
        full['no_login'].remove('NODES')                 # removed by the sysop later: stays removed
        self.assertFalse(merge_routing_cmds(full))
        self.assertNotIn('NODES', full['no_login'])
        small = dict(no_login=['QUIT', 'BYE'], with_login=[])
        merge_routing_cmds(small)
        self.assertEqual(small['no_login'], ['QUIT', 'BYE'])
        self.assertEqual(small['cli_rights'], 2)


class TestCliValidation(unittest.TestCase):
    def test_only_new_errors_refused(self):
        import core.popt_core  # noqa: F401
        from core.routing.admin import RoutingAdmin, AdminError
        from core.routing.config import getNew_routing_cfg
        before = getNew_routing_cfg()
        before['params']['min_quality'] = -5            # existing error: does not block
        after = getNew_routing_cfg()
        after['params']['min_quality'] = -5
        after['alias'] = 'NEU'
        RoutingAdmin.check_new_errors(before, after)
        after['check']['min_gap'] = 1                     # new error: refused with an English text
        with self.assertRaises(AdminError) as ctx:
            RoutingAdmin.check_new_errors(before, after)
        self.assertIn('min_gap', str(ctx.exception))


class TestRecurringAlwaysNonzero(unittest.TestCase):
    def test_only_outstanding_hours(self):
        from core.routing import history_stats as hs
        base = time.mktime((2026, 12, 1, 0, 0, 0, 0, 0, -1))
        hours = []
        for day in range(6):
            for hour in range(24):
                t = base + day * 86400 + hour * 3600
                flap = 10 if 18 <= hour <= 20 else 1             # always > 0, evening peak
                hours.append(dict(t=t, counts={'route+': flap}, links={}))
        self.assertEqual(hs.recurring_hours(hours, 'route_changes'), [18, 19, 20])


class TestTrafficSeriesPerPortAndLink(unittest.TestCase):
    def test_minute_split_by_port_and_link(self):
        from core.routing.traffic import TrafficMeter
        clock = [1000.0]
        meter = TrafficMeter(None, None, lambda: clock[0])
        meter.count('rx', 'TEST01', 1, b'', size=100, kind='nodes')
        meter.count('tx', 'TEST01', 1, b'', size=40, kind='l4data')
        meter.count('tx', 'TEST02', 2, b'', size=70, kind='inp')
        meter.count('rx', 'TEST02', 1, b'', size=5, kind='ip')
        clock[0] += 60
        meter.minute_tick()
        minute = meter.snapshot()['series'][0]
        self.assertEqual(minute['by_port'], {1: [100, 0, 5, 40], 2: [0, 70, 0, 0]})
        self.assertEqual(minute['by_peer'], {'TEST01': [100, 0, 0, 40], 'TEST02': [0, 70, 5, 0]})
        self.assertEqual((minute['over_rx'], minute['over_tx'], minute['pay_rx'], minute['pay_tx']),
                         (100, 70, 5, 40))


class TestTrafficFirstMinute(unittest.TestCase):
    def test_first_minute_has_port_bytes(self):
        from core.routing.traffic import TrafficMeter
        counters = {1: (0, 0, 0, 0)}
        clock = [1000.0]
        meter = TrafficMeter(lambda: counters, lambda _p: ('AXIP', 0), lambda: clock[0])
        meter.count('rx', 'TEST01', 1, b'', size=300, kind='nrr')
        counters[1] = (400, 100, 4, 1)
        clock[0] += 60
        meter.minute_tick()
        port = meter.snapshot()['ports'][0]
        self.assertEqual(port['ax25'], [400, 100])
        self.assertAlmostEqual(port['routing_share'], 60.0)

    def test_share_ignores_minutes_without_port_data(self):
        from core.routing.traffic import TrafficMeter
        clock = [1000.0]
        state = {'c': None}
        meter = TrafficMeter(lambda: state['c'] or {}, lambda _p: ('AXIP', 0), lambda: clock[0])
        meter.count('rx', 'TEST01', 1, b'', size=900, kind='inp')     # minute without port counters
        clock[0] += 60
        meter.minute_tick()
        state['c'] = {1: (0, 0, 0, 0)}
        clock[0] += 60
        meter.minute_tick()                                             # baseline for port 1
        meter.count('rx', 'TEST01', 1, b'', size=100, kind='inp')
        state['c'] = {1: (1000, 0, 5, 0)}
        clock[0] += 60
        meter.minute_tick()
        self.assertAlmostEqual(meter.snapshot()['ports'][0]['routing_share'], 10.0)


class TestHardNrrFailure(RoutingSimBase):
    """NRR answers with 'no route' are failures and lock the way at once; a '*<loop>' counts like a timeout
    (H48-NRR-3, decision KOORDINATION 23.12.)."""

    def setUp(self):
        super().setUp()
        from core.routing.config import getNew_check_cfg
        self.cfg = getNew_check_cfg()
        self.a.check.configure(self.cfg)
        self.advance(15)

    def configure(self, **values):
        self.cfg.update(values)
        self.a.check.configure(self.cfg)

    def test_answer_status(self):
        from ax25.ax25_netrom.nrr import answer_status
        self.assertEqual(answer_status([dict(call='A'), dict(call='B', echo=True, reason='')]), 'ok')
        self.assertEqual(answer_status([dict(call='B', echo=True, reason='no route')]), 'no_route')
        self.assertEqual(answer_status([dict(call='B', echo=True, reason='loop')]), 'loop')
        self.assertEqual(answer_status([dict(call='B', echo=True, reason='local')]), 'ok')
        self.assertEqual(answer_status([dict(call='B', echo=True, reason='flexgate')]), 'ok')

    def _break_b(self):
        """BBB forgets its way to CCC (not yet announced): it answers our NRR with 'no route'."""
        self.b.db.block_route(self.b.db.find_peer('CCC'), 'CCC')

    def test_no_route_answer_locks(self):
        # verify off: a manual 'no route' locks at once (behaviour before verification)
        self.configure(effect=True, passive=False, verify=False)
        self._break_b()
        self.a.route_trace('CCC')
        pump()
        result = self.a.get_route_traces()[-1]
        self.assertEqual(result['status'], 'no_route')
        self.assertIn('<no route>', result['text'])
        state = self.a.check.pairs[('CCC', 'BBB')]
        # manual, passive off: a definite answer counts anyway and locks at once
        self.assertEqual(state.state, 'dead')
        self.assertTrue(state.blocked)
        self.assertEqual(self.a.db.find_peer('BBB').routes['CCC'].quality, 0)
        self.assertNotIn('CCC', self.a.check.paths)

    def test_no_route_effect_off_display_only(self):
        self.configure(verify=False)
        self._break_b()
        self.a.route_trace('CCC')
        pump()
        state = self.a.check.pairs[('CCC', 'BBB')]
        self.assertEqual(state.state, 'dead')
        self.assertFalse(state.blocked)
        self.assertTrue(self.a.db.find_peer('BBB').routes['CCC'].quality)

    def test_loop_answer(self):
        chk = self.a.check
        self.configure(verify=False, effect=True, fail_count=3)
        for expected in ('suspect', 'suspect', 'dead'):          # like a timeout: dead after fail_count
            chk.nrr_result(dict(dest='CCC', via='BBB', status='loop', text='Route (DG): AAA BBB CCC BBB*<loop> AAA'))
            self.assertEqual(chk.pairs[('CCC', 'BBB')].state, expected)
        self.assertTrue(chk.pairs[('CCC', 'BBB')].blocked)

    def test_manual_timeout_counts_without_passive(self):
        # 'no answer' of a manual check counts (also with passive off): suspect; at fail_count no lock on manual
        # checks alone, one automatic NRR decides (NETROM-113); with verify off locked as before
        self.configure(passive=False, effect=True)
        chk = self.a.check
        for _ in range(3):
            chk.nrr_result(dict(dest='CCC', via='BBB', status='timeout', text='no answer'))
            state = chk.pairs[('CCC', 'BBB')]
            self.assertEqual(state.state, 'suspect')
        self.assertFalse(state.blocked)
        self.assertIn(('CCC', 'BBB'), chk._verify)
        self.configure(verify=False)
        chk.nrr_result(dict(dest='CCC', via='BBB', status='timeout', text='no answer'))
        self.assertEqual(state.state, 'dead')
        self.assertTrue(state.blocked)
        self.assertEqual(self.a.db.find_peer('BBB').routes['CCC'].quality, 0)

    def test_passive_off_still_ignores_l4(self):
        self.configure(passive=False)
        cir = type('Cir', (), dict(l3node='CCC', end_cause=''))()
        self.a.check.l4_result(cir, 'failure')
        self.assertNotIn(('CCC', 'BBB'), self.a.check.pairs)

    def test_suspect_rechecked_inside_window(self):
        self.configure(on_demand=True, per_dest=6, fail_window=30, fail_count=3, min_gap=60)
        chk = self.a.check
        self.assertEqual(chk.recheck_gap(), 600)
        chk.observe('CCC', 'BBB', False, 'l4')
        chk.tick()
        self.assertEqual(chk.sent['auto'], 1)
        chk.pending.clear()
        self.a.nrr.pending.clear()
        state = chk.pairs[('CCC', 'BBB')]
        state.last_check = time.time()
        chk.next_auto = 0
        chk.tick()
        self.assertEqual(chk.sent['auto'], 1)           # not before recheck_gap
        state.last_check -= 601
        chk.tick()
        self.assertEqual(chk.sent['auto'], 2)           # again, not only after per_dest (6 h)
        chk.pending.clear()
        self.a.nrr.pending.clear()
        # outside fail_window (counted from the last failure, NETROM-115): the suspicion expires, no more checks
        from core.routing.route_check import _Fail
        state.since -= 31 * 60
        state.fails = type(state.fails)(_Fail(f[0] - 31 * 60, f[1]) for f in state.fails)
        state.last_check -= 601
        chk.next_auto = 0
        chk.tick()
        self.assertEqual(chk.sent['auto'], 2)
        self.assertFalse(chk._demand)
        self.assertEqual(state.state, 'ok')


class TestVerifyProbation(RoutingSimBase):
    """Manual 'no route' / 'loop' -> suspect + verification; probe before a lock ends;
    probation with penalty factor; backoff of repeated locks."""

    def setUp(self):
        super().setUp()
        from core.routing.config import getNew_check_cfg
        self.cfg = getNew_check_cfg()
        self.cfg.update(effect=True)
        self.a.check.configure(self.cfg)
        self.advance(15)
        self.chk = self.a.check
        self.peer = self.a.db.find_peer('BBB')

    def configure(self, **values):
        self.cfg.update(values)
        self.chk.configure(self.cfg)

    def _break_b(self, broken=True):
        peer_c = self.b.db.find_peer('CCC')
        if broken:
            self.b.db.block_route(peer_c, 'CCC')
        else:
            self.b.db.unblock_route('CCC', 'CCC')

    def _send_due(self):
        self.chk.next_auto = 0
        self.chk.tick()
        pump()

    def test_manual_no_route_is_suspect_then_verified(self):
        self._break_b()
        self.a.route_trace('CCC')
        pump()
        state = self.chk.pairs[('CCC', 'BBB')]
        self.assertEqual(state.state, 'suspect')
        self.assertFalse(state.blocked)
        self.assertIn(('CCC', 'BBB'), self.chk._verify)
        self.assertTrue(self.peer.routes['CCC'].quality)        # still used while suspect
        self.chk.tick()
        self.assertEqual(self.chk.sent['auto'], 0)              # not before recheck_gap
        self.chk._verify[('CCC', 'BBB')] = 0
        self._send_due()
        self.assertEqual(self.chk.sent['auto'], 1)
        self.assertEqual(state.state, 'dead')                   # confirmed: locked
        self.assertTrue(state.blocked)
        self.assertEqual(self.peer.routes['CCC'].quality, 0)
        self.assertIn('verify: no route', self.a.db.changes[-1][2])

    def test_verification_ok_clears_suspicion(self):
        self._break_b()
        self.a.route_trace('CCC')
        pump()
        self._break_b(False)                                     # repaired in the meantime
        self.chk._verify[('CCC', 'BBB')] = 0
        self._send_due()
        self.assertEqual(self.chk.pairs[('CCC', 'BBB')].state, 'ok')
        self.assertFalse(self.chk._verify)

    def _lock(self):
        self.chk.observe('CCC', 'BBB', False, 'nrr', 'no route', active=True, hard='no_route')
        state = self.chk.pairs[('CCC', 'BBB')]
        self.assertEqual((state.state, state.blocked, state.lock), ('dead', True, 7200.0))
        return state

    def _near_end(self, state):
        state.since = time.time() - state.lock + self.chk.probe_lead() - 1

    def test_probe_before_lock_end_releases(self):
        reported = self.peer.routes['CCC'].quality
        state = self._lock()
        self.chk.tick()
        self.assertEqual(self.chk.sent['auto'], 0)              # long before the end: no probe
        self._near_end(state)
        self._send_due()                                         # probe over the locked neighbour
        self.assertEqual(self.chk.sent['auto'], 1)
        # no other way to CCC: released in full at once, no probation
        self.assertEqual(state.state, 'ok')
        self.assertEqual(self.peer.routes['CCC'].quality, reported)
        self.assertIn('probe: ok', self.a.db.changes[-1][2])

    def test_probe_failure_locks_again_with_backoff(self):
        self._break_b()
        state = self._lock()
        self._near_end(state)
        self._send_due()
        self.assertEqual(state.state, 'dead')
        self.assertEqual((state.level, state.lock), (1, 14400.0))   # doubled
        self.assertTrue(state.blocked)
        self.assertEqual(state.probes, 0)

    def test_probe_timeout_retried_once(self):
        state = self._lock()
        self._near_end(state)
        self.chk.next_auto = 0
        self.chk.tick()
        uid = next(iter(self.chk.pending))
        self.chk.nrr_result(dict(uid=uid, dest='CCC', via='BBB', status='timeout', text='no answer'))
        self.a.nrr.pending.clear()
        self.assertEqual((state.state, state.probes), ('dead', 1))
        self.chk.next_auto = 0
        self.chk.tick()
        uid = next(iter(self.chk.pending))
        self.chk.nrr_result(dict(uid=uid, dest='CCC', via='BBB', status='timeout', text='no answer'))
        self.assertEqual((state.state, state.level), ('dead', 1))
        self.assertIn('no answer, locked again', self.a.db.changes[-1][2])

    def test_lock_end_waits_for_running_probe(self):
        state = self._lock()
        self._near_end(state)
        self.chk.next_auto = 0
        self.chk.tick()                                          # probe sent, answer pending
        state.since -= 3600
        self.chk.tick()
        self.assertEqual(state.state, 'dead')

    def test_probation_with_alternative(self):
        from unittest import mock
        reported = self.peer.routes['CCC'].quality
        state = self._lock()
        with mock.patch.object(self.chk, 'has_alternative', return_value=True):
            self.chk._release(state, 'test')
        self.assertEqual((state.state, state.factor, state.blocked), ('probation', 4, False))
        self.assertEqual(self.peer.routes['CCC'].quality, reported * 4)
        # a new report of the neighbour keeps the penalty
        self.a.db.update_route(self.peer, 'CCC', reported + 10)
        self.assertEqual(self.peer.routes['CCC'].quality, (reported + 10) * 4)
        state.step_since -= 600
        self.chk.tick()
        self.assertEqual((state.state, state.factor), ('probation', 2))
        self.assertEqual(self.peer.routes['CCC'].quality, (reported + 10) * 2)
        state.step_since -= 600
        self.chk.tick()
        self.assertEqual((state.state, state.factor), ('ok', 0))
        self.assertEqual(self.peer.routes['CCC'].quality, reported + 10)
        self.assertFalse(self.a.db.route_penalty)

    def test_failure_in_probation_locks_with_backoff(self):
        from unittest import mock
        state = self._lock()
        with mock.patch.object(self.chk, 'has_alternative', return_value=True):
            self.chk._release(state, 'test')
        self.chk.observe('CCC', 'BBB', False, 'l4', 'failure')
        self.assertEqual((state.state, state.level, state.lock), ('dead', 1, 14400.0))
        self.assertEqual(self.peer.routes['CCC'].quality, 0)
        self.assertFalse(self.a.db.route_penalty)

    def test_lock_time_backoff_cap(self):
        self.assertEqual(self.chk.lock_time(0), 7200)
        self.assertEqual(self.chk.lock_time(3), 7200 * 8)
        self.assertEqual(self.chk.lock_time(10), 1440 * 60)     # backoff_max 24 h
        self.configure(backoff=False)
        self.assertEqual(self.chk.lock_time(3), 7200)

    def test_effect_off_ends_probation(self):
        from unittest import mock
        reported = self.peer.routes['CCC'].quality
        state = self._lock()
        with mock.patch.object(self.chk, 'has_alternative', return_value=True):
            self.chk._release(state, 'test')
        self.configure(effect=False)
        self.assertEqual(state.state, 'ok')
        self.assertEqual(self.peer.routes['CCC'].quality, reported)

    def test_has_alternative(self):
        self.assertFalse(self.chk.has_alternative('CCC', 'BBB'))
        self.assertTrue(self.b.check.has_alternative('AAA', 'XXX'))

    def test_fast_learn_keeps_reported_quality(self):
        # a frame over the locked neighbour (e.g. the NRR answer) fast-learns LEARN: that is no
        # report of the neighbour and must not replace the remembered quality
        from core.routing.constants import LEARN
        reported = self.peer.routes['CCC'].quality      # from the measured link: no fixed number
        self._lock()
        self.assertEqual(self.a.db.route_blocks[('CCC', 'BBB')], reported)
        self.a.db.add_route(self.peer, 'CCC', LEARN)
        self.assertEqual(self.a.db.route_blocks[('CCC', 'BBB')], reported)
        self.a.db.add_route(self.peer, 'CCC', 25)                  # a real report counts
        self.assertEqual(self.a.db.route_blocks[('CCC', 'BBB')], 25)
        self.assertEqual(self.peer.routes['CCC'].quality, 0)

    def test_cli_view(self):
        from core.routing import cli_view
        state = self._lock()
        text = cli_view.show_check(self.chk.snapshot())
        self.assertIn('verify on, backoff on', text)
        self.assertIn('dead, blocked', text)
        from unittest import mock
        with mock.patch.object(self.chk, 'has_alternative', return_value=True):
            self.chk._release(state, 'test')
        self.assertIn('probation x4', cli_view.show_check(self.chk.snapshot()))
