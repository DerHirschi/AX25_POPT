import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""Routing statistics tab: every history metric has an rt_metric_* text in all 11 languages
(R2 metrics flaps/link_up_pct/rtt_mean/rtt_max asked by DEV-NetRom, NETROM>GUI-2)."""
import unittest

from cfg.string_tab_routing import STR_TABLE_ROUTING
from core.routing import history_stats as hs

R2 = ('flaps', 'link_up_pct', 'rtt_mean', 'rtt_max')


class TestMetricStrings(unittest.TestCase):
    def test_r2_texts(self):
        for m in R2:
            row = STR_TABLE_ROUTING[f'rt_metric_{m}']
            self.assertEqual(len(row), 11, m)
            self.assertTrue(all(row), m)

    def test_every_metric_has_a_text(self):
        metrics = set(hs.METRICS) | set(getattr(hs, 'ALL_METRICS', ()))     # ALL_METRICS comes with R2
        missing = sorted(m for m in metrics if f'rt_metric_{m}' not in STR_TABLE_ROUTING)
        self.assertEqual(missing, [])


if __name__ == '__main__':
    unittest.main()
