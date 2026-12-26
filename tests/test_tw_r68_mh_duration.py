"""
Testwache R68 closing hunt (KOORDINATION: MH window fix 37f636fdd): conv_timestamp_delta "never raises" and gives
HH:MM:SS for every form a duration can arrive in (the MH facade sends seconds over the wire, old entries text).
"""
import cli  # noqa: F401
import unittest
from datetime import timedelta
from decimal import Decimal

from fnc.str_fnc import conv_timestamp_delta

ND = '--:--:--'


class TestDurationEveryForm(unittest.TestCase):
    def test_forms(self):
        cases = [
            (timedelta(hours=2, minutes=3, seconds=4), '02:03:04'),
            (timedelta(days=1, hours=2, minutes=3, seconds=4), '26:03:04'),
            (7384, '02:03:04'), (7384.4, '02:03:04'), ('7384', '02:03:04'), ('7384.6', '02:03:05'),
            ('2:03:04', '02:03:04'), ('1 day, 2:03:04.5', '26:03:04'), ('3 days, 0:00:01', '72:00:01'),
            (59.6, '00:01:00'), (None, ND), (0, ND), ('', ND), (-5, ND), ('x', ND), (True, ND),
            (str(timedelta(seconds=-1)), ND), ('nan', ND), ('inf', ND), (float('nan'), ND), (float('-inf'), ND),
        ]
        for value, want in cases:
            with self.subTest(value=value):
                self.assertEqual(conv_timestamp_delta(value), want)

    def test_never_raises_odd_values(self):
        """ a damaged stored entry or a wire value: a huge int, Decimal, bytes, a list, a dict """
        for value in (10 ** 400, -10 ** 400, '1' * 400, '9' * 30 + ':00:00', Decimal('12.5'), b'12', [1], {'s': 1},
                      timedelta.max, 1e308, '1e308', object()):
            with self.subTest(value=repr(value)[:30]):
                try:
                    out = conv_timestamp_delta(value)
                except Exception as ex:  # noqa: BLE001
                    self.fail(f'raised {ex!r}')
                self.assertIsInstance(out, str)


if __name__ == '__main__':
    unittest.main()
