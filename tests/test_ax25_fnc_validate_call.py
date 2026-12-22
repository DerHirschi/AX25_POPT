"""
fnc.ax25_fnc.validate_ax25Call (CLI-143, KOORDINATION>AX25-41): two '-' raised ValueError, non ASCII letters and
digits ('Ä', '²', Arabic digits in the SSID) passed. Now False, never an exception. Calls are free inventions.
"""
import unittest

from fnc.ax25_fnc import validate_ax25Call


class TestValidateAx25Call(unittest.TestCase):
    def test_valid(self):
        for call in ('MD1ABC', 'MD1ABC-0', 'MD1ABC-15', 'MD1ABC-01', 'CQ', 'ID', 'MD1A', '123456'):
            self.assertTrue(validate_ax25Call(call), call)

    def test_invalid(self):
        for call in ('', None, 'M', 'MD1ABCD', 'MD1ABC-16', 'MD1ABC-', 'MD1ABC-1-2', 'MD3-XY-1', '-1',
                     'md1abc', 'MD1ÄBC', 'MD²ABC', 'MD1ABC-٣', 'MD1ABC- 1', 'MD1ABC-+1', 'MD1ABC-1_0',
                     ' MD1ABC', 'MD1ABC ', 'MD1ABC-100', 'MD1ABC\n', b'MD1ABC', 12345):
            self.assertFalse(validate_ax25Call(call), repr(call))

    def test_never_raises(self):
        for call in ('--', '-', 'A-B-C-D', 'MD1ABC--1', '\x00', 'Ä' * 50, object()):
            self.assertFalse(validate_ax25Call(call), repr(call))


if __name__ == '__main__':
    unittest.main()
