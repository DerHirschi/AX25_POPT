import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""Routing statistics tab with the R2 metrics (flaps, link uptime, RTT mean/max): selectable, per link
where the core offers it, values shown as delivered (ms, %) with their unit."""
import time
import tkinter as tk
import unittest
from unittest import mock

from core.routing import history_stats as hs


def _hours():
    t = time.time() - 3 * 3600
    return hs.merge_hours([dict(t=t + i * 3600, counts={}, links={'MD2XYZ': {'flap': i}},
                                link_min={'MD2XYZ': [30 + i, 60]}, rtt={'MD2XYZ': [40 * (i + 1), 2, 30]})
                           for i in range(3)])


class TestStatsR2(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as e:
            self.skipTest(f'no display: {e}')
        self.root.withdraw()
        from gui.routing.tab_stats import StatsTab
        self.tab = StatsTab(self.root, mock.MagicMock(engine=None))
        self.tab._hours = _hours()
        self.tab._link.configure(values=['*'] + hs.links_in(self.tab._hours))

    def tearDown(self):
        self.root.destroy()

    def select(self, metric, link='MD2XYZ'):
        self.tab._metric.current(hs.ALL_METRICS.index(metric))
        self.tab._link.set(link)
        self.tab._draw()

    def test_r2_metrics_selectable(self):
        names = list(self.tab._metric['values'])
        self.assertEqual(len(names), len(hs.ALL_METRICS))
        for metric in hs.R2_METRICS:
            self.assertIn(metric, hs.ALL_METRICS)
            self.assertNotIn(f'rt_metric_{metric}', names)          # translated, not the raw key

    def test_rtt_per_link_in_ms(self):
        self.select('rtt_mean')
        self.assertEqual(self.tab._selected_link(), 'MD2XYZ')       # per-link metric keeps the link
        fmt = self.tab._ax.yaxis.get_major_formatter()
        self.assertEqual(fmt(200.0, 0), '200 ms')                    # value as delivered, unit added
        self.assertIn('MD2XYZ', self.tab._ax.get_title())

    def test_link_uptime_percent(self):
        self.select('link_up_pct')
        self.assertEqual(self.tab._ax.yaxis.get_major_formatter()(50.0, 0), '50 %')

    def test_flaps_per_link(self):
        self.select('flaps')
        self.assertIn('MD2XYZ', self.tab._ax.get_title())


if __name__ == '__main__':
    unittest.main()
