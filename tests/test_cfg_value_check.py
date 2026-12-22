""" R40 cleanup: guestbook and printer config share one int_in (cfg/value_check.py). """
import unittest

from cfg import guestbook_cfg, printer_cfg
from cfg.value_check import int_in


class IntInTest(unittest.TestCase):
    def test_numbers_are_clamped(self):
        self.assertEqual(5, int_in(5, 0, 10, 3))
        self.assertEqual(0, int_in(-4, 0, 10, 3))
        self.assertEqual(10, int_in(99, 0, 10, 3))
        self.assertEqual(7, int_in('7', 0, 10, 3))
        self.assertEqual(7, int_in(7.9, 0, 10, 3))

    def test_no_number_gives_the_default(self):
        for value in (None, 'x', '', [], {}, True, False, float('nan'), float('inf')):
            self.assertEqual(3, int_in(value, 0, 10, 3), repr(value))

    def test_both_configs_use_it(self):
        self.assertIs(int_in, guestbook_cfg.int_in)
        self.assertIs(int_in, printer_cfg.int_in)
        self.assertFalse(hasattr(guestbook_cfg, '_int_in'))
        self.assertFalse(hasattr(printer_cfg, '_int_in'))

    def test_guestbook_values_as_before(self):
        cfg = guestbook_cfg.normalize_guestbook_cfg({'keep': 'x', 'flood_per_day': 99999,
                                                     'flood_interval_min': True})
        self.assertEqual(50, cfg['keep'])
        self.assertEqual(1000, cfg['flood_per_day'])
        self.assertEqual(10, cfg['flood_interval_min'])


if __name__ == '__main__':
    unittest.main()
