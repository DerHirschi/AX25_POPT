"""Bug hunt DST (Europe/Berlin): the port statistic stores local time texts without offset, so on 25 Oct both passes
of 02:xx land in the first 02:00 bucket (120 minutes in an hour bucket). busy_pct divided them by one hour (double
load, up to the 100 % cap) and the second 02:00 bucket showed 0 % although PoPT ran and sent."""
import os
import time
import unittest
from datetime import datetime, timedelta

import cli  # noqa: F401  (import order: avoids circular imports)
from core.statistics.port_provider import PortStatProvider
from core.statistics.types import Query

from stat_fake import row

AUTUMN = datetime(2026, 10, 25)          # 03:00 CEST -> 02:00 CET
PER_MIN = 4500                            # bytes per minute: 270 000 per hour = 50 % of 1200 baud


class FakeMH:
    def __init__(self, rows):
        self.rows = rows

    def PortStat_get_data_by_port_range(self, port_id, since, to=None):
        return [r for r in self.rows if since <= datetime.strptime(r[1], '%Y-%m-%d %H:%M:%S') < to]


@unittest.skipUnless(hasattr(time, 'tzset'), 'needs time.tzset()')
class TestAutumnHour(unittest.TestCase):
    def setUp(self):
        self._tz = os.environ.get('TZ')
        os.environ['TZ'] = 'Europe/Berlin'
        time.tzset()
        # the writer's texts: 01:00..03:59 local, 02:xx twice (both passes)
        rows = []
        t = AUTUMN.replace(hour=1)
        while t < AUTUMN.replace(hour=4):
            for _ in range(2 if t.hour == 2 else 1):
                rows.append(row(t.strftime('%Y-%m-%d %H:%M:%S'), 0, N_pack=1, DATA_W_HEADER=PER_MIN))
            t += timedelta(minutes=1)
        self.prov = PortStatProvider(lambda: FakeMH(rows), lambda: {0: object()},
                                     get_port_cfgs=lambda: {0: {'parm_baud': 1200}})

    def tearDown(self):
        if self._tz is None:
            os.environ.pop('TZ', None)
        else:
            os.environ['TZ'] = self._tz
        time.tzset()

    def busy(self, res):
        start, end = AUTUMN.replace(hour=1).timestamp(), AUTUMN.replace(hour=4).timestamp()
        res_set = self.prov.series(Query(['busy_pct', 'bytes'], start, end, res))
        series = {s.metric_id: s.values for s in res_set.series}
        labels = [(datetime.fromtimestamp(b).strftime('%H:%M'), datetime.fromtimestamp(b).fold)
                  for b in res_set.buckets]
        return labels, series

    def test_hour_buckets(self):
        labels, series = self.busy('hour')
        self.assertEqual(labels, [('01:00', 0), ('02:00', 0), ('02:00', 1), ('03:00', 0)])
        busy = series['busy_pct']
        self.assertEqual(busy[0], 50.0)
        self.assertEqual(busy[1], 50.0)                 # 120 minutes over 2 h, not 100 % over 1 h
        self.assertIsNone(busy[2])                      # its minutes are in the first pass: no fake 0 %
        self.assertEqual(busy[3], 50.0)
        self.assertEqual(sum(series['bytes'][:2] + series['bytes'][3:]), 4 * 60 * PER_MIN)   # nothing lost

    def test_minute_buckets(self):
        labels, series = self.busy('minute')
        first = labels.index(('02:30', 0))
        second = labels.index(('02:30', 1))
        self.assertEqual(series['busy_pct'][first], 50.0)
        self.assertIsNone(series['busy_pct'][second])

    def test_day_bucket_25_hours(self):
        start, end = AUTUMN.timestamp(), (AUTUMN + timedelta(days=1)).timestamp()
        res = self.prov.series(Query(['busy_pct'], start, end, 'day'))
        # 4 hours of 50 % in a 25 h day
        self.assertAlmostEqual(res.series[0].values[0], round(4 * 60 * PER_MIN / (150.0 * 25 * 3600) * 100, 3))


if __name__ == '__main__':
    unittest.main()
