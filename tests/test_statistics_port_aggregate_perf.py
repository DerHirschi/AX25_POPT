"""Bug hunt (one year of minute values on a Pi): PortStatProvider._aggregate parsed every minute row with strptime
and built set(_COUNTERS.values()) per row - a year view (1.6 million rows, 3 ports) did not finish within 44 min
on pi1. Now the bucket is computed once per time prefix (hour/day/minute). Same sums as before, including the
repeated hour at the end of summer time and rows with a datetime or an unreadable time."""
import random
import unittest
from datetime import datetime, timedelta
from unittest import mock

import cli  # noqa: F401  (import order: avoids circular imports)
from core.statistics import port_provider as pp
from core.statistics.periods import bucket_of

NCOL = max(pp.COL.values()) + 1


def row(ts, rnd):
    vals = [rnd.choice((0, 0, rnd.randint(1, 900), None)) for _ in range(NCOL)]
    vals[pp.COL['time']] = ts
    return vals


def reference(rows, resolution):
    """ the old algorithm (before the fix), kept here as the measure """
    out = {}
    for r in rows:
        try:
            bucket = bucket_of(pp._row_dt(r[pp.COL['time']]), resolution)
        except (TypeError, ValueError):
            continue
        acc = out.get(bucket)
        if acc is None:
            acc = out[bucket] = {'_minutes': 0}
        acc['_minutes'] += 1
        for col_name in set(pp._COUNTERS.values()):
            acc[col_name] = acc.get(col_name, 0) + (r[pp.COL[col_name]] or 0)
    return out


def rows_over(start, minutes, rnd):
    out = []
    t = start
    for _ in range(minutes):
        out.append(row(t.strftime('%Y-%m-%d %H:%M:%S'), rnd))
        t += timedelta(minutes=1)
    return out


class TestSameSums(unittest.TestCase):
    def check(self, rows):
        for res in ('minute', 'hour', 'day'):
            got = pp.PortStatProvider._aggregate(rows, res)
            want = reference(rows, res)
            self.assertEqual(set(got), set(want), res)
            for bucket, acc in want.items():
                for key, val in acc.items():
                    self.assertEqual(got[bucket][key], val, (res, bucket, key))

    def test_three_days(self):
        self.check(rows_over(datetime(2026, 3, 9, 22, 0), 3 * 1440, random.Random(1)))

    def test_summer_time_ends_and_begins(self):
        rnd = random.Random(2)
        rows = rows_over(datetime(2026, 10, 24, 23, 0), 6 * 60, rnd)     # 25 Oct: 02:xx twice in real life
        rows += [row('2026-10-25 02:30:00', rnd), row('2026-10-25 02:30:00', rnd)]
        rows += rows_over(datetime(2026, 3, 29, 1, 0), 4 * 60, rnd)      # 29 Mar: 02:xx does not exist
        self.check(rows)

    def test_datetime_and_bad_times(self):
        rnd = random.Random(3)
        rows = rows_over(datetime(2026, 5, 1, 10, 0), 90, rnd)
        rows += [row(datetime(2026, 5, 1, 10, 5, 30), rnd), row('garbage', rnd), row(None, rnd),
                 row('2026-05-01 11:', rnd)]
        self.check(rows)


class TestParsesPerBucket(unittest.TestCase):
    def test_one_parse_per_hour(self):
        rows = rows_over(datetime(2026, 1, 5, 0, 0), 2 * 1440, random.Random(4))      # 2880 rows, 48 hours
        with mock.patch.object(pp, '_row_dt', wraps=pp._row_dt) as parse:
            agg = pp.PortStatProvider._aggregate(rows, 'hour')
        self.assertEqual(len(agg), 48)
        self.assertEqual(parse.call_count, 48)                  # was 2880
        with mock.patch.object(pp, '_row_dt', wraps=pp._row_dt) as parse:
            pp.PortStatProvider._aggregate(rows, 'day')
        self.assertEqual(parse.call_count, 2)


if __name__ == '__main__':
    unittest.main()
