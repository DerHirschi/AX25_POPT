"""Statistics window formatting and chart data helpers (DEV-Statistik S4c), Tk-free."""
import ast
import unittest
from datetime import datetime

from core.statistics.types import Series, SeriesSet
from gui.plots.statistic import fmt


class TestFormat(unittest.TestCase):
    def test_values(self):
        self.assertEqual(fmt.fmt_value(None, 'count'), '–')
        self.assertEqual(fmt.fmt_value(1234567, 'count'), '1 234 567')
        self.assertEqual(fmt.fmt_value(2.5, 'count'), '2.5')
        self.assertEqual(fmt.fmt_value(512, 'bytes'), '512 B')
        self.assertEqual(fmt.fmt_value(1.37, 'number'), '1.4')         # e.g. system load
        self.assertEqual(fmt.axis_unit('number'), '')
        self.assertEqual(fmt.fmt_value(20480, 'bytes'), '20.0 kB')
        self.assertEqual(fmt.fmt_value(41.26, 'percent'), '41.3 %')
        self.assertEqual(fmt.fmt_value(300, 's'), '5.0 min')

    def test_units_metric_and_imperial(self):
        self.assertEqual(fmt.fmt_value(100, 'distance', 'metric'), '100 km')
        self.assertTrue(fmt.fmt_value(100, 'distance', 'imperial').endswith('mi'))
        self.assertAlmostEqual(fmt.to_display(100, 'distance', 'imperial'), 62.137, places=2)
        self.assertEqual(fmt.axis_unit('temperature', 'imperial'), units_f())
        self.assertEqual(fmt.to_display(5, 'count'), 5)

    def test_delta(self):
        self.assertAlmostEqual(fmt.delta_pct(150, 100), 50.0)
        self.assertIsNone(fmt.delta_pct(5, 0))
        self.assertIsNone(fmt.delta_pct(None, 3))
        self.assertEqual(fmt.fmt_delta(-12.34), '▼ -12.3 %')
        self.assertEqual(fmt.fmt_delta(None), '')


def units_f():
    from cfg import units
    return units.temperature_unit('imperial')


class TestChartData(unittest.TestCase):
    def test_sum_by_metric_over_entities(self):
        ss = SeriesSet(resolution='hour', buckets=[0, 3600, 7200], series=[
            Series('n_I', [1.0, None, 2.0], '0'), Series('n_I', [3.0, None, None], '1'),
            Series('n_UI', [None, None, None], '0')])
        out = fmt.sum_by_metric(ss, ['n_I', 'n_UI'])
        self.assertEqual(out, {'n_I': [4.0, None, 2.0], 'n_UI': [None, None, None]})
        self.assertEqual(fmt.totals(out['n_I']), 6.0)
        self.assertEqual(fmt.sum_by_metric(None, ['n_I']), {'n_I': []})

    def test_weekday_hour_matrix(self):
        mon_10 = datetime(2026, 12, 14, 10).timestamp()           # Monday
        sun_23 = datetime(2026, 12, 20, 23).timestamp()
        m = fmt.weekday_hour_matrix([mon_10, mon_10 + 7 * 86400, sun_23], [2.0, 3.0, None])
        self.assertEqual(m[0][10], 5.0)
        self.assertIsNone(m[6][23])

    def test_combine_by_kind_and_entity(self):
        ss = SeriesSet(resolution='hour', buckets=[0, 3600], series=[
            Series('rtt', [100.0, None], 'MD1AAA', vmin=[80.0, None], vmax=[150.0, None]),
            Series('rtt', [300.0, 50.0], 'MD2BBB'),
            Series('n', [1.0, 2.0], 'MD1AAA'), Series('n', [3.0, None], 'MD2BBB')])
        kinds = {'rtt': 'gauge', 'n': 'counter', 'p': 'peak'}
        out = fmt.combine_by_metric(ss, ['rtt', 'n'], kinds)
        self.assertEqual(out, {'rtt': [200.0, 50.0], 'n': [4.0, 2.0]})             # gauge: mean, counter: sum
        self.assertEqual(fmt.combine_by_metric(ss, ['rtt'], kinds, entity_id='MD1AAA'), {'rtt': [100.0, None]})
        ss.series.append(Series('p', [5.0, 1.0], 'MD1AAA'))
        ss.series.append(Series('p', [7.0, None], 'MD2BBB'))
        self.assertEqual(fmt.combine_by_metric(ss, ['p'], kinds), {'p': [7.0, 1.0]})   # peak: max
        rows = fmt.by_entity(ss, 'rtt')
        self.assertEqual([r[0] for r in rows], ['MD1AAA', 'MD2BBB'])
        self.assertEqual(rows[0][2:], ([80.0, None], [150.0, None]))
        self.assertIsNone(rows[1][2])
        self.assertEqual([r[0] for r in fmt.by_entity(ss, 'rtt', ['MD2BBB', 'MD1AAA'])], ['MD2BBB', 'MD1AAA'])

    def test_bucket_pos(self):
        buckets = [1000.0, 4600.0, 8200.0]
        self.assertEqual(fmt.bucket_pos(buckets, 1000.0), -0.5)
        self.assertEqual(fmt.bucket_pos(buckets, 4600.0 + 1800), 1.0)
        self.assertIsNone(fmt.bucket_pos(buckets, 999.0))
        self.assertIsNone(fmt.bucket_pos(buckets, 8200.0 + 3600))
        self.assertIsNone(fmt.bucket_pos([], 5.0))

    def test_weekday_hour_matrix_mean(self):
        mon_10 = datetime(2026, 12, 14, 10).timestamp()
        m = fmt.weekday_hour_matrix([mon_10, mon_10 + 7 * 86400], [2.0, 4.0], mean=True)
        self.assertEqual(m[0][10], 3.0)

    def test_labels(self):
        ts = datetime(2026, 12, 19, 7, 5).timestamp()
        self.assertEqual(fmt.bucket_labels([ts], 'minute'), ['07:05'])
        self.assertEqual(fmt.bucket_labels([ts], 'day'), ['19.12.26'])

    def test_no_tk_imports(self):
        tree = ast.parse(open(fmt.__file__, encoding='utf-8').read())
        mods = [n.module for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)]
        mods += [a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names]
        self.assertFalse([m for m in mods if m and m.split('.')[0] in ('tkinter', 'matplotlib', 'gui')])


if __name__ == '__main__':
    unittest.main()
