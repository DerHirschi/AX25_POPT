"""R3 hour record fields (2026-12-20): rtt min, rtt_h classes, his_q; merge with R2 records."""
import unittest

from core.routing import history_stats as hs
from core.routing.history import RTT_CLASSES, HourStats, rtt_class


class TestR3Record(unittest.TestCase):
    def test_classes(self):
        self.assertEqual([rtt_class(v) for v in (0, 9, 10, 19, 99, 100, 999, 1000, 5000)],
                         [0, 0, 1, 1, 3, 4, 6, 7, 7])
        self.assertEqual(len(RTT_CLASSES) + 1, 8)

    def test_record_fields(self):
        hour = HourStats(3600.0)
        for rtt in (13, 40, 250):
            hour.add_rtt('MD1AAA', rtt)
        hour.add_his_q('MD1AAA', 7)
        hour.add_his_q('MD1AAA', 3)
        rec = hour.record(7200.0, 10, 1, {}, {})
        self.assertEqual(rec['rtt']['MD1AAA'], [303, 3, 250, 13])
        self.assertEqual(rec['rtt_h']['MD1AAA'], [0, 1, 1, 0, 0, 1, 0, 0])
        self.assertEqual(rec['his_q']['MD1AAA'], [3, 7])


def _rec(hour, rtt=None, rtt_h=None, his_q=None, partial=True, t=3600.0):
    return dict(t=t, hour=hour, partial=partial, rtt=rtt or {}, rtt_h=rtt_h or {}, his_q=his_q or {})


class TestR3Merge(unittest.TestCase):
    def test_two_parts_of_one_hour(self):
        recs = [_rec('2026-12-20 10', {'L': [100, 2, 60, 40]}, {'L': [0, 0, 0, 2, 0, 0, 0, 0]}, {'L': [4, 6]}),
                _rec('2026-12-20 10', {'L': [30, 1, 30, 30]}, {'L': [0, 0, 1, 0, 0, 0, 0, 0]}, {'L': [2, 5]},
                     t=3700.0)]
        rec = hs.merge_hours(recs)[0]
        self.assertEqual(rec['rtt']['L'], [130, 3, 60, 30])
        self.assertEqual(rec['rtt_h']['L'], [0, 0, 1, 2, 0, 0, 0, 0])
        self.assertEqual(rec['his_q']['L'], [2, 6])
        self.assertEqual(hs.value(rec, 'rtt_min', 'L'), 300.0)
        self.assertEqual(hs.value(rec, 'his_quality_min', 'L'), 20.0)
        self.assertEqual(hs.value(rec, 'his_quality_max', 'L'), 60.0)

    def test_r2_record_has_no_min(self):
        old = _rec('2026-12-19 10', {'L': [100, 2, 60]})
        self.assertIsNone(hs.value(hs.merge_hours([old])[0], 'rtt_min', 'L'))
        self.assertIsNone(hs.value(hs.merge_hours([old])[0], 'rtt_p90', 'L'))
        # R2 part + R3 part of the same hour: min unknown, sums still add up
        mixed = hs.merge_hours([old, _rec('2026-12-19 10', {'L': [10, 1, 10, 10]}, t=3700.0)])[0]
        self.assertEqual(mixed['rtt']['L'], [110, 3, 60])
        self.assertIsNone(hs.value(mixed, 'rtt_min', 'L'))
        mixed = hs.merge_hours([_rec('2026-12-19 10', {'L': [10, 1, 10, 10]}), _rec('2026-12-19 10', {'L': [100, 2, 60]}, t=3700.0)])[0]
        self.assertEqual(mixed['rtt']['L'], [110, 3, 60])

    def test_p90_from_classes(self):
        hist = [0, 0, 0, 9, 0, 0, 0, 1]
        self.assertEqual(hs.hist_quantile(hist, 0.9), 1000.0)      # 9 of 10 below 1 s
        self.assertEqual(hs.hist_quantile(hist, 0.95), 20000.0)    # open class: 2 x 10 s
        self.assertIsNone(hs.hist_quantile([0] * 8, 0.9))
        rec = _rec('2026-12-20 10', rtt_h={'A': [0, 0, 0, 9, 0, 0, 0, 0], 'B': [0, 0, 0, 0, 0, 0, 0, 1]})
        self.assertEqual(hs.value(rec, 'rtt_p90', 'A'), 1000.0)
        self.assertEqual(hs.value(rec, 'rtt_p90'), 1000.0)

    def test_r3_metrics_not_in_the_gui_list(self):
        for metric in hs.R3_METRICS:
            self.assertNotIn(metric, hs.ALL_METRICS)


if __name__ == '__main__':
    unittest.main()
