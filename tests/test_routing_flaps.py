"""R2: flapping nodes, link availability and RTT per hour in the routing history
(data/routing/hours_*.jsonl), their analysis for the statistics and CLI ROUTING FLAP."""
import time
import unittest

from core.routing import history_stats as hs
from core.routing.constants import NETROM
from core.routing.cli_view import show_flaps
from core.routing.history import FLAP_TOP, FLAP_WINDOW, HourStats, RoutingHistory
from tests.test_routing_sim import make_engine

CHECK = dict(ok=0, suspect=0, dead=0, manual=0)
TRAFFIC = dict(traffic={}, ports={})


class TestHourFields(unittest.TestCase):
    def hist(self):
        return RoutingHistory('/nonexistent', enabled=False)

    def test_flap_only_within_window(self):
        hist = self.hist()
        now = 1000000.0
        hist._node_change('node-', 'MD1AAA', now)
        hist._node_change('node+', 'MD1AAA', now + FLAP_WINDOW - 1)      # back in time: flap
        hist._node_change('node-', 'MD2BBB', now)
        hist._node_change('node+', 'MD2BBB', now + FLAP_WINDOW + 1)      # too late: no flap
        hist._node_change('node+', 'MD3CCC', now)                        # new node: no flap
        self.assertEqual(hist.hour.flaps, {'MD1AAA': 1})
        self.assertEqual(hist.hour.counts.get('flap'), 1)

    def test_on_change_uses_the_change_log_text(self):
        hist = self.hist()
        hist.on_change('node-', 'MD1AAA')
        hist.on_change('node+', 'MD1AAA')
        self.assertEqual(hist.hour.flaps, {'MD1AAA': 1})

    def test_top_list_and_rest(self):
        stats = HourStats(0)
        for i in range(FLAP_TOP + 5):
            for _ in range(i + 1):
                stats.flap(f'MD{i}X')
        top, rest = stats.top_flaps()
        self.assertEqual(len(top), FLAP_TOP)
        self.assertEqual(top[f'MD{FLAP_TOP + 4}X'], FLAP_TOP + 5)
        self.assertNotIn('MD0X', top)
        self.assertEqual(rest, 1 + 2 + 3 + 4 + 5)

    def test_record_fields(self):
        hist = self.hist()
        hist._node_change('node-', 'MD1AAA', time.time())
        hist._node_change('node+', 'MD1AAA', time.time())
        hist.hour.link_minute('TEST01', True)
        hist.hour.link_minute('TEST01', False)
        hist.rtt('TEST01', 30)
        hist.rtt('TEST01', 10)
        hist.close_hour(time.time(), 5, 1, CHECK, TRAFFIC, via=lambda node: 'TEST01')
        rec = hist.recent[-1]
        self.assertEqual(rec['flaps'], {'MD1AAA': 1})
        self.assertEqual(rec['flaps_rest'], 0)
        self.assertEqual(rec['flaps_via'], {'MD1AAA': 'TEST01'})
        self.assertEqual(rec['links']['TEST01']['flap'], 1)
        self.assertEqual(rec['counts']['flap'], 1)
        self.assertEqual(rec['link_min'], {'TEST01': [1, 2]})
        self.assertEqual(rec['rtt'], {'TEST01': [40, 2, 30, 10]})     # R3: min as 4th element
        self.assertEqual(hist.hour.flaps, {})                           # new hour starts empty

    def test_recent_flaps_over_hours(self):
        hist = self.hist()
        for _ in range(3):
            hist.hour.flap('MD1AAA')
            hist.close_hour(time.time(), 1, 1, CHECK, TRAFFIC, via=lambda node: 'TEST02')
        hist.hour.flap('MD1AAA')
        flaps, via, rest = hist.recent_flaps(1)
        self.assertEqual(flaps, {'MD1AAA': 1})
        flaps, via, rest = hist.recent_flaps(3)
        self.assertEqual((flaps, via, rest), ({'MD1AAA': 3}, {'MD1AAA': 'TEST02'}, 0))
        self.assertEqual(hist.recent_flaps(99)[0], {'MD1AAA': 4})


class TestAnalysis(unittest.TestCase):
    def hours(self):
        t = time.mktime((2026, 12, 1, 10, 0, 0, 0, 0, -1))
        return [
            dict(t=t, hour='2026-12-01 10', counts={'flap': 3}, links={'TEST01': {'flap': 3}},
                 flaps={'MD1AAA': 2, 'MD2BBB': 1}, flaps_rest=4, flaps_via={'MD1AAA': 'TEST01', 'MD2BBB': ''},
                 link_min={'TEST01': [60, 60], 'TEST02': [30, 60]}, rtt={'TEST01': [100, 4, 40]}),
            # PoPT restarted in the same hour: merged
            dict(t=t + 1800, hour='2026-12-01 10', counts={'flap': 1}, links={}, flaps={'MD1AAA': 1},
                 flaps_rest=0, flaps_via={'MD1AAA': 'TEST02'},
                 link_min={'TEST02': [0, 10]}, rtt={'TEST01': [50, 1, 50]}),
            dict(t=t + 3600, hour='2026-12-01 11', counts={}, links={}, flaps={'MD2BBB': 5},
                 flaps_rest=0, flaps_via={}, link_min={'TEST01': [30, 60]}, rtt={}),
        ]

    def test_merge_hours(self):
        merged = hs.merge_hours(self.hours())
        self.assertEqual(len(merged), 2)
        first = merged[0]
        self.assertEqual(first['flaps'], {'MD1AAA': 3, 'MD2BBB': 1})
        self.assertEqual(first['flaps_rest'], 4)
        self.assertEqual(first['flaps_via']['MD1AAA'], 'TEST02')
        self.assertEqual(first['link_min'], {'TEST01': [60, 60], 'TEST02': [30, 70]})
        self.assertEqual(first['rtt'], {'TEST01': [150, 5, 50]})

    def test_metric_values(self):
        first = hs.merge_hours(self.hours())[0]
        self.assertEqual(hs.value(first, 'flaps'), 4.0)
        self.assertEqual(hs.value(first, 'flaps', 'TEST01'), 3.0)
        self.assertAlmostEqual(hs.value(first, 'link_up_pct', 'TEST02'), 100 * 30 / 70)
        self.assertAlmostEqual(hs.value(first, 'link_up_pct'), 100 * 90 / 130)
        self.assertEqual(hs.value(first, 'rtt_mean', 'TEST01'), 300.0)      # 150/5 * 10 ms
        self.assertEqual(hs.value(first, 'rtt_max', 'TEST01'), 500.0)
        self.assertIsNone(hs.value(first, 'rtt_mean', 'TEST02'))
        # GUI metric list unchanged until DEV-GUI adds the rt_metric_* strings
        for metric in hs.R2_METRICS:
            self.assertNotIn(metric, hs.METRICS)
            self.assertIn(metric, hs.ALL_METRICS)

    def test_top_flapping(self):
        rows = hs.top_flapping(hs.merge_hours(self.hours()))
        self.assertEqual(rows[0], dict(node='MD2BBB', flaps=6, hours=2, link=''))
        self.assertEqual(rows[1], dict(node='MD1AAA', flaps=3, hours=1, link='TEST02'))
        self.assertEqual(hs.rest_flaps(self.hours()), 4)

    def test_link_availability(self):
        rows = {r['link']: r for r in hs.link_availability(self.hours())}
        self.assertEqual(rows['TEST01']['up_min'], 90)
        self.assertEqual(rows['TEST01']['seen_min'], 120)
        self.assertEqual(rows['TEST01']['pct'], 75.0)
        self.assertEqual(rows['TEST01']['rtt_mean'], 300.0)
        self.assertEqual(rows['TEST01']['rtt_max'], 500.0)
        self.assertIsNone(rows['TEST02']['rtt_mean'])
        self.assertIn('TEST02', hs.links_in(self.hours()))


class TestEngine(unittest.TestCase):
    def test_node_flap_through_the_routing_db(self):
        eng = make_engine('MD1NOD', 'NOD', [('TEST01', NETROM)])
        eng.db.add_node('MD5XYZ')
        self.assertIn('MD5XYZ', eng.db.drop_unreachable_nodes())       # no route: node-
        eng.db.add_node('MD5XYZ')                                       # node+ again
        rows, rest = eng.flap_report(1)
        self.assertEqual(rows, [('MD5XYZ', 1, '')])
        self.assertEqual(rest, 0)
        self.assertIn('flapping 1h: MD5XYZ x1', eng.status_block())

    def test_link_minutes_and_hour_close(self):
        eng = make_engine('MD1NOD', 'NOD', [('TEST01', NETROM)])
        eng.history.enabled = False
        eng.history.hour.link_minute('TEST01', False)
        eng._close_hour(partial=True)
        rec = eng.history.recent[-1]
        self.assertEqual(rec['link_min'], {'TEST01': [0, 1]})


class TestCliView(unittest.TestCase):
    def test_show_flaps(self):
        self.assertIn('No flapping nodes in the last 3 h', show_flaps([], 3))
        text = show_flaps([('MD5XYZ', 4, 'TEST01'), ('MD6XYZ', 1, '')], 1, rest=2)
        self.assertIn('MD5XYZ         4  TEST01', text)
        self.assertIn('MD6XYZ         1  -', text)
        self.assertIn('+ 2 flap(s) of other nodes', text)


if __name__ == '__main__':
    unittest.main()
