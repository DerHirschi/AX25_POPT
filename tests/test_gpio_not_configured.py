"""
DEV-Automation / DEV-Logs (LOGS>PLAN-AUTOMATION-1): poptGPIO_main without a GPIO device.
No pin configured -> GpioNotConfigured (subclass of IOError) and one INFO line, no WARNING.
Pins configured -> IOError with one WARNING (no 'Init failed' line). The core catches
GpioNotConfigured before IOError (DEV-Core 05903ee9).
"""
import unittest
from unittest import mock

import cli  # noqa: F401  (import order: avoids circular imports)
from poptGPIO import poptGPIO_main as M


def _pin(n):
    return {'pin': n, 'pin_dir_in': False, 'task_name': 'pms_alarm'}


class HasPinsTest(unittest.TestCase):
    def test_values(self):
        self.assertFalse(M.has_configured_pins({}))
        self.assertFalse(M.has_configured_pins(None))
        self.assertFalse(M.has_configured_pins({'pin_17': {'pin': 0}}))
        self.assertFalse(M.has_configured_pins({'other': {'pin': 17}}))
        self.assertFalse(M.has_configured_pins({'pin_17': 'bad'}))
        self.assertTrue(M.has_configured_pins({'pin_17': _pin(17)}))


class InitTest(unittest.TestCase):
    def init(self, gpio_cfg):
        with mock.patch.object(M, 'select_backend', return_value=(None, 'no pinctrl, no sysfs')), \
                mock.patch.object(M.POPT_CFG, 'get_gpio_cfg', return_value=gpio_cfg), \
                self.assertLogs('PoPT', level='DEBUG') as cm:
            try:
                M.poptGPIO_main(object())
            except IOError as ex:
                return ex, cm.output
        self.fail('no exception')

    def test_no_pins(self):
        ex, out = self.init({})
        self.assertIsInstance(ex, M.GpioNotConfigured)
        self.assertIsInstance(ex, IOError)
        self.assertEqual([l for l in out if l.startswith('WARNING')], [])
        self.assertEqual(sum('no GPIO device, GPIO off' in l and l.startswith('INFO') for l in out), 1)

    def test_pins_configured(self):
        ex, out = self.init({'pin_17': _pin(17)})
        self.assertNotIsInstance(ex, M.GpioNotConfigured)
        warnings = [l for l in out if l.startswith('WARNING')]
        self.assertEqual(len(warnings), 1)
        self.assertIn('No GPIO Device found', warnings[0])
        self.assertFalse(any('Init failed' in l for l in out))

    def test_core_sees_the_class(self):
        from core import popt_core
        self.assertIs(popt_core.GpioNotConfigured, M.GpioNotConfigured)


if __name__ == '__main__':
    unittest.main()
