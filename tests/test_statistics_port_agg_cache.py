"""Bug hunt (20 ports x 30 days on pi1): the view 'ports' sends four requests over the same period (two series, two
tables); each read and summed every minute row of every port again - the view did not finish within 10 minutes.
Now the sums of a port, period and resolution are kept AGG_MAX_AGE s: one DB read per port and
resolution, same values."""
import random
import unittest
from datetime import datetime
from types import SimpleNamespace
from unittest import mock

import cli  # noqa: F401  (import order: avoids circular imports)
from core.statistics import port_provider as pp
from core.statistics.types import Query
from tests.test_statistics_port_aggregate_perf import rows_over

START = datetime(2026, 10, 20, 0, 0)        # over the end of summer time (25 October)
PORTS = (0, 1, 2)


class FakeMH:
    def __init__(self):
        rnd = random.Random(7)
        self.rows = {p: rows_over(START, 7 * 1440, rnd) for p in PORTS}
        self.reads = 0

    def PortStat_get_data_by_port_range(self, port_id, start, end):
        self.reads += 1
        lo, hi = start.strftime('%Y-%m-%d %H:%M:%S'), end.strftime('%Y-%m-%d %H:%M:%S')
        return [r for r in self.rows.get(port_id, ()) if lo <= r[pp.COL['time']] < hi]


def make(mh):
    ports = {p: SimpleNamespace(portname=f'P{p}', port_typ='KISSSER') for p in PORTS}
    return pp.PortStatProvider(lambda: mh, lambda: ports, get_port_cfgs=lambda: {p: {'parm_baud': 1200}
                                                                                   for p in PORTS})


def view(prov, start, end):
    """ the requests of the view 'ports' (model.requests) """
    return (prov.series(Query(['frames'], start, end, 'hour')).series,
            prov.series(Query(['busy_pct'], start, end, 'hour')).series,
            prov.table('ports', start, end), prov.table('port_kinds', start, end), prov.table('types', start, end))


def plain(result):
    series_a, series_b, *tables = result
    return ([(s.metric_id, s.entity_id, s.values) for s in series_a + series_b],
            [(getattr(t, 'rows', t)) for t in tables])


class TestOneReadPerView(unittest.TestCase):
    def setUp(self):
        self.start, self.end = START.timestamp(), START.timestamp() + 7 * 86400

    def test_one_read_per_port_same_values(self):
        mh = FakeMH()
        got = plain(view(make(mh), self.start, self.end))
        # before: 5 requests -> 15 reads; now one for the hour series and one for the day totals (rolled-up
        # day rows only count there) per port
        self.assertEqual(mh.reads, 2 * len(PORTS))
        with mock.patch.object(pp, 'AGG_CACHE_BUCKETS', 0), mock.patch.object(pp, 'AGG_MAX_AGE', -1.0):
            want = plain(view(make(FakeMH()), self.start, self.end))   # nothing kept: the old way
        self.assertEqual(got, want)

    def test_new_rows_after_max_age(self):
        mh = FakeMH()
        prov = make(mh)
        clock = [1000.0]
        with mock.patch.object(pp.time, 'monotonic', lambda: clock[0]):
            before = prov.table('ports', self.start, self.end)
            mh.rows[0] = mh.rows[0] + mh.rows[0][:60]           # more frames on port 0
            self.assertEqual(prov.table('ports', self.start, self.end), before)
            clock[0] += pp.AGG_MAX_AGE + 1
            self.assertNotEqual(prov.table('ports', self.start, self.end), before)
        self.assertEqual(mh.reads, 2 * len(PORTS))

    def test_other_period_reads_again(self):
        mh = FakeMH()
        prov = make(mh)
        prov.table('ports', self.start, self.end)
        prov.table('ports', self.start, self.end - 3600)
        self.assertEqual(mh.reads, 2 * len(PORTS))

    def test_cache_bounded(self):
        mh = FakeMH()
        prov = make(mh)
        with mock.patch.object(pp, 'AGG_CACHE_BUCKETS', 200):          # 7 days of hours: 169 buckets
            for _ in range(2):
                prov.series(Query(['frames'], self.start, self.end, 'hour'))
            self.assertLessEqual(sum(len(v) for _t, v in prov._agg_cache.values()), 200)
        self.assertEqual(mh.reads, 2 * len(PORTS) - 1)                 # only port 0 kept

    def test_day_rows_count_in_totals_not_in_hours(self):
        # S2b: a rolled-up day row cannot be split into hours - the totals (day) count it, the hour series not
        mh = FakeMH()
        day_row = {'time': (START.replace(day=22)).strftime('%Y-%m-%d %H:%M:%S'), 'minutes': 1440, 'N_pack': 5000}

        def stat_rows(level, port_id, since, until):
            return [dict(day_row)] if level == 'day' and port_id == 0 else []
        mh.port_statistic = SimpleNamespace(_db=SimpleNamespace(stat_rows=stat_rows))
        prov = make(mh)
        hours = prov.series(Query(['frames'], self.start, self.end, 'hour')).series[0].values
        in_range = FakeMH.PortStat_get_data_by_port_range(mh, 0, datetime.fromtimestamp(self.start),
                                                          datetime.fromtimestamp(self.end))  # 7 x 86400 s: 1 h short
        minutes_only = sum(r[pp.COL['N_pack']] or 0 for r in in_range)
        self.assertEqual(sum(v or 0 for v in hours), minutes_only)
        self.assertEqual(prov._totals(0, self.start, self.end)['N_pack'], minutes_only + 5000)

    def test_result_not_changed_by_callers(self):
        prov = make(FakeMH())
        first = prov._totals(0, self.start, self.end)
        first['N_pack'] = -1
        self.assertNotEqual(prov._totals(0, self.start, self.end)['N_pack'], -1)


if __name__ == '__main__':
    unittest.main()
