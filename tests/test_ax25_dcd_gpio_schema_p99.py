"""
P99 B step 2 (KOORDINATION, diff DEV-TNC TNC>AX25-31): factory values, limits and schema of parm_dcd_*.
Factory dcd_source dw_lines (doc/anleitungen/direwolf_dcd_gpio.md), pin -1 (none), read only inputs.
"""
import unittest

import cli  # noqa: F401  (import order)
from ax25.ax25_ports.port_limits import PORT_LIMITS
from cfg.default_config import getNew_port_cfg
from cfg.schema import ax25 as schema

KEYS = ('parm_dcd_source', 'parm_dcd_gpio_pin', 'parm_dcd_gpio_active_low', 'parm_dcd_gpio_debounce_ms',
        'parm_dcd_gpio_hold_ms')


def _entries():
    return {getattr(e, 'key', None) or getattr(e, 'name', None) or str(e): e for e in schema.ENTRIES}


class TestFactory(unittest.TestCase):
    def test_values(self):
        cfg = getNew_port_cfg()
        self.assertEqual([cfg[k] for k in KEYS], ['dw_lines', -1, True, 20, 100])

    def test_limits(self):
        self.assertEqual(PORT_LIMITS['parm_dcd_gpio_pin'], (-1, 511))
        self.assertEqual(PORT_LIMITS['parm_dcd_gpio_debounce_ms'], (0, 1000))
        self.assertEqual(PORT_LIMITS['parm_dcd_gpio_hold_ms'], (0, 5000))
        for key in ('parm_dcd_gpio_pin', 'parm_dcd_gpio_debounce_ms', 'parm_dcd_gpio_hold_ms'):
            lo, hi = PORT_LIMITS[key]
            self.assertTrue(lo <= getNew_port_cfg()[key] <= hi, key)

    def test_schema(self):
        text = repr(schema.ENTRIES)
        for key in KEYS:
            self.assertIn(key, text)
        self.assertNotIn('Nur mit Sendebestätigung „PTT von Dire Wolf“: Meldet', text)


if __name__ == '__main__':
    unittest.main()
