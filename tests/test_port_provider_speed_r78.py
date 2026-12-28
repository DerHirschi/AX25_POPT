"""R78 (TW-P147-8): PortStatProvider's fast paths give the same values as the general ones - time texts parsed
with fromisoformat, counters read without _value per bucket, sums of minute/hour views not kept as totals."""
import unittest
from datetime import datetime
from types import SimpleNamespace

from core.statistics import port_provider as pp
from core.statistics.types import Query

from stat_fake import row

T0 = datetime(2026, 12, 19, 10, 0, 0)


class RowTime(unittest.TestCase):
    def test_database_form_as_strptime(self):
        for text in ('2026-12-19 10:00:00', '2026-02-28 23:59:59', '2026-12-19 10:00:00.123456'):
            self.assertEqual(pp._row_dt(text), datetime.strptime(text[:19], pp.SQL_TIME_FORMAT))

    def test_other_forms_stay_strict(self):
        for text in ('2026-12-19T10:00:00', '2026-02-30 10:00:00', '2026-12-19', 'x'):
            with self.assertRaises(ValueError):
                pp._row_dt(text)


class CounterSeries(unittest.TestCase):
    def setUp(self):
        rows = {0: [row('2026-12-19 10:00:00', 0, N_pack=3, n_I=2, n_REJ=1, DATA_W_HEADER=120),
                    row('2026-12-19 10:00:30', 0, N_pack=1, n_I=1, DATA_W_HEADER=40),
                    row('2026-12-19 10:02:00', 0, N_pack=5, n_UI=5, DATA_W_HEADER=500)],
                1: [row('2026-12-19 10:01:00', 1, N_pack=2, n_RR=2)]}
        mh = SimpleNamespace(port_statistic=SimpleNamespace(_db=object()),
                             PortStat_get_data_by_port_range=lambda p, a, b: [
                                 r for r in rows.get(p, ()) if a.strftime('%Y-%m-%d %H:%M:%S') <= r[1]
                                 < b.strftime('%Y-%m-%d %H:%M:%S')])
        ports = {0: SimpleNamespace(portname='A'), 1: SimpleNamespace(portname='B')}
        self.prov = pp.PortStatProvider(lambda: mh, lambda: ports, get_port_cfgs=lambda: {})

    def query(self, metrics, res='minute'):
        start = T0.timestamp()
        return self.prov.series(Query(metrics, start, start + 4 * 60, res))

    def test_counters_as_value(self):
        metrics = ['frames', 'n_I', 'n_REJ', 'n_UI', 'n_RR', 'bytes']
        got = self.query(metrics)
        for series in got.series:
            agg = self.prov._agg(int(series.entity_id), T0.timestamp(), T0.timestamp() + 240, 'minute')
            want = [self.prov._value(series.metric_id, agg.get(b), b, 'minute', 1200) for b in got.buckets]
            self.assertEqual(series.values, want, series)
        frames0 = next(s for s in got.series if s.metric_id == 'frames' and s.entity_id == '0')
        self.assertEqual(frames0.values, [4.0, None, 5.0, None])
        self.assertEqual(got.coverage, [0.5, 0.5, 0.5, 0.0])

    def test_mixed_with_computed_metrics(self):
        got = self.query(['busy_pct', 'n_I', 'rej_ratio'])
        port0 = {s.metric_id: s.values for s in got.series if s.entity_id == '0'}
        self.assertEqual(port0['n_I'], [3.0, None, 0.0, None])
        self.assertEqual(port0['rej_ratio'], [33.333, None, None, None])
        self.assertEqual(port0['busy_pct'][1], 0.0)        # active port, a minute without frames is idle

    def test_totals_only_of_day_sums(self):
        self.query(['frames'], 'minute')
        self.assertEqual(self.prov._tot_cache, {})
        start = T0.timestamp()
        self.assertEqual(self.prov._totals(0, start, start + 240)['N_pack'], 9)


if __name__ == '__main__':
    unittest.main()
