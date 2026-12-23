"""Fehlerjagd R42 B4 (DEV-TNC): TNC2 emulator in KISS mode, an escaped parameter value.

A host sending TXDELAY 0xC0 or 0xDB must escape the value (C0 01 DB DC C0). The emulator took the still
escaped byte: T=219 (0xDB) instead of 192.
"""
import unittest

import cli  # noqa: F401  import order (circular imports in PoPT)
from ax25.ax25_ports.tnc_emu.kissmode import KissHandler


class TestEscapedParam(unittest.TestCase):
    def setUp(self):
        self.params = []
        self.h = KissHandler(lambda raw: None, lambda n, v: self.params.append((n, v)))

    def test_fend_value(self):
        self.h.feed(b'\xc0\x01\xdb\xdc\xc0')
        self.assertEqual(self.params, [('T', 0xC0)])

    def test_fesc_value(self):
        self.h.feed(b'\xc0\x02\xdb\xdd\xc0')
        self.assertEqual(self.params, [('P', 0xDB)])

    def test_plain_value_unchanged(self):
        self.h.feed(b'\xc0\x01\x28\xc0')
        self.assertEqual(self.params, [('T', 40)])


if __name__ == '__main__':
    unittest.main()
