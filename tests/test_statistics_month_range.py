"""core.statistics.periods.month_range (PRIO 54 monthly report): local calendar month, end exclusive."""
import unittest
from datetime import datetime

from core.statistics.periods import month_range


class TestMonthRange(unittest.TestCase):
    def test_months(self):
        start, end = month_range(2026, 11)
        self.assertEqual((datetime.fromtimestamp(start), datetime.fromtimestamp(end)),
                         (datetime(2026, 11, 1), datetime(2026, 12, 1)))
        start, end = month_range(2026, 12)
        self.assertEqual(datetime.fromtimestamp(end), datetime(2027, 1, 1))
        start, end = month_range(2028, 2)
        self.assertEqual(datetime.fromtimestamp(end) - datetime.fromtimestamp(start),
                         datetime(2028, 3, 1) - datetime(2028, 2, 1))
        self.assertEqual(month_range(2026, 1)[1], month_range(2026, 2)[0])

    def test_bad_month(self):
        for month in (0, 13):
            with self.assertRaises(ValueError):
                month_range(2026, month)


if __name__ == '__main__':
    unittest.main()
