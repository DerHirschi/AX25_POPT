"""Statistics periods and hourly counters across the DST changes in Europe/Berlin (Fehlerjagd 22.12.):
spring had two buckets for 03:00 (data counted twice), autumn had no bucket for the repeated 02:00 hour,
hour_start() picked either pass of the repeated hour, '24h' was 23 h / 25 h on these days."""
import os
import time
import unittest
from datetime import datetime

from core.statistics.hourly import HourlyCounters, hour_start
from core.statistics.periods import bucket_of, bucket_seconds, bucket_starts, period

SPRING = datetime(2026, 3, 29)          # 02:00 -> 03:00
AUTUMN = datetime(2026, 10, 25)         # 03:00 -> 02:00
AUTUMN_2ND_0200 = 1792890000.0          # 2026-10-25 02:00 CET (second pass)


@unittest.skipUnless(hasattr(time, 'tzset'), 'needs time.tzset()')
class TestDst(unittest.TestCase):

    def setUp(self):
        self._tz = os.environ.get('TZ')
        os.environ['TZ'] = 'Europe/Berlin'
        time.tzset()

    def tearDown(self):
        if self._tz is None:
            os.environ.pop('TZ', None)
        else:
            os.environ['TZ'] = self._tz
        time.tzset()

    def hours(self, day, h0, h1, res='hour'):
        return bucket_starts(day.replace(hour=h0).timestamp(), day.replace(hour=h1).timestamp(), res)

    def test_spring_hour_buckets_unique(self):
        b = self.hours(SPRING, 0, 5)
        self.assertEqual([datetime.fromtimestamp(x).hour for x in b], [0, 1, 3, 4])
        self.assertEqual(len(set(b)), len(b))
        self.assertEqual(len(set(self.hours(SPRING, 1, 4, 'minute'))), 120)

    def test_autumn_repeated_hour_has_two_buckets(self):
        b = self.hours(AUTUMN, 0, 5)
        self.assertEqual([datetime.fromtimestamp(x).hour for x in b], [0, 1, 2, 2, 3, 4])
        self.assertIn(AUTUMN_2ND_0200, b)
        self.assertEqual({bucket_seconds(x, 'hour') for x in b}, {3600.0})
        self.assertEqual(len(self.hours(AUTUMN, 0, 5, 'minute')), 360)

    def test_bucket_of_fromtimestamp_hits_a_bucket(self):
        b = set(self.hours(AUTUMN, 0, 5))
        for ts in range(int(AUTUMN.replace(hour=0).timestamp()), int(AUTUMN.replace(hour=5).timestamp()), 900):
            self.assertIn(bucket_of(datetime.fromtimestamp(ts), 'hour'), b, ts)

    def test_day_buckets_23_and_25_hours(self):
        self.assertEqual(bucket_seconds(SPRING.timestamp(), 'day'), 23 * 3600.0)
        self.assertEqual(bucket_seconds(AUTUMN.timestamp(), 'day'), 25 * 3600.0)

    def test_24h_is_24_hours(self):
        for day in (SPRING, AUTUMN):
            start, end = period('24h', day.replace(hour=12).timestamp())
            self.assertEqual(end - start, 24 * 3600.0)
        start, end = period('7d', AUTUMN.replace(hour=12).timestamp())
        self.assertEqual(datetime.fromtimestamp(start), datetime(2026, 10, 18, 12))

    def test_hour_start_second_pass(self):
        self.assertEqual(hour_start(AUTUMN_2ND_0200 + 1800), AUTUMN_2ND_0200)
        self.assertEqual(hour_start(AUTUMN_2ND_0200 - 1800), AUTUMN_2ND_0200 - 3600)

    def test_hourly_counters_keep_both_passes(self):
        now = [AUTUMN_2ND_0200 - 1800]
        ring = HourlyCounters(clock=lambda: now[0])
        ring.add('rx')
        now[0] = AUTUMN_2ND_0200 + 1800
        ring.add('rx', 2)
        got = dict(ring.hours(AUTUMN.timestamp(), AUTUMN.replace(hour=5).timestamp()))
        self.assertEqual(got[AUTUMN_2ND_0200 - 3600], {'rx': 1})
        self.assertEqual(got[AUTUMN_2ND_0200], {'rx': 2})


if __name__ == '__main__':
    unittest.main()
