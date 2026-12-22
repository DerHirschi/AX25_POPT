"""HourlyCounters.seen(): only the current hour keeps its id sets (soak CORE>APRS-4: a full APRS-IS feed held
48 hours of ids in memory); the counts of past hours stay. Invented calls only."""
import unittest

from core.statistics.hourly import MAX_IDS_PER_HOUR, HourlyCounters, hour_start


class TestHourlyIds(unittest.TestCase):
    def test_ids_only_for_the_current_hour(self):
        now = [hour_start(1_800_000_000.0) + 60.0]
        ring = HourlyCounters(clock=lambda: now[0])
        for n in range(3):
            ring.seen('stations', f'MD{n}AAA')
        ring.seen('stations', 'MD0AAA')                 # same hour: once
        first = hour_start(now[0])
        for hour in range(1, 5):
            now[0] += 3600.0
            for n in range(hour + 1):
                ring.seen('stations', f'MD{n}AAA')       # a new hour counts again
            self.assertEqual(list(ring._ids), [hour_start(now[0])])
        counts = [c['stations'] for _h, c in ring.hours()]
        self.assertEqual(counts, [3, 2, 3, 4, 5])
        self.assertEqual(ring.hours()[0][0], first)

    def test_cap_and_counts_kept(self):
        now = [hour_start(1_800_000_000.0) + 10.0]
        ring = HourlyCounters(hours=2, clock=lambda: now[0])
        for n in range(MAX_IDS_PER_HOUR + 10):
            ring.seen('stations', n)
        self.assertEqual(len(ring._ids[hour_start(now[0])]['stations']), MAX_IDS_PER_HOUR)
        self.assertEqual(ring.total('stations'), MAX_IDS_PER_HOUR + 10)
        for _ in range(3):
            now[0] += 3600.0
            ring.add('frames')
        self.assertEqual(len(ring.hours()), 2)               # ring length unchanged
        self.assertEqual(sum(len(v) for ids in ring._ids.values() for v in ids.values()), 0)


if __name__ == '__main__':
    unittest.main()
