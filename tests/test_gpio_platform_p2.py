import cli  # noqa: F401  (import order: avoids circular imports)
"""
P2 (gap audit R42 part 3): GPIO under Windows/macOS. default_backends() imported gpio_ioctl (import fcntl)
before any try, so PoPT ended at the start on Windows even without pins. Windows is simulated:
sys.platform patched, sys.modules['fcntl'] = None (import fails), the ioctl/gpiod modules not loaded yet.
"""
import sys
import importlib.util
import unittest
from unittest.mock import patch

from poptGPIO import gpio_backend as gb
from poptGPIO import poptGPIO_main as main_mod

def _windows():
    """ like a Windows Python: fcntl and the two backend modules cannot be imported """
    mods = patch.dict(sys.modules)
    mods.start()
    for name in ('poptGPIO.gpio_ioctl', 'poptGPIO.gpio_gpiod'):
        sys.modules.pop(name, None)
    sys.modules['fcntl'] = None
    return mods


class DefaultBackendsTest(unittest.TestCase):
    def test_windows_without_fcntl(self):
        mods = _windows()
        self.addCleanup(mods.stop)
        for platform in ('win32', 'darwin'):
            with self.subTest(platform=platform), patch.object(sys, 'platform', platform):
                self.assertEqual(gb.default_backends(), gb.BACKENDS)

    def test_linux_without_fcntl_logs_and_goes_on(self):
        mods = _windows()
        self.addCleanup(mods.stop)
        with self.assertLogs(level='INFO') as logs:
            self.assertEqual(gb.default_backends(platform='linux'), gb.BACKENDS)
        self.assertIn('ioctl/gpiod backend not available', '\n'.join(logs.output))

    @unittest.skipUnless(importlib.util.find_spec('fcntl'), 'needs fcntl (ioctl/gpiod backends); Windows: see '
                         'test_linux_without_fcntl_logs_and_goes_on')
    def test_counter_check_linux(self):
        names = [cls.name for cls in gb.default_backends(platform='linux')]
        self.assertEqual(names[:2], ['gpiochip', 'gpiod'])
        self.assertEqual(len(names), len(gb.BACKENDS) + 2)


class StartTest(unittest.TestCase):
    """ poptGPIO_main on 'Windows': no backend -> GpioNotConfigured / IOError, both caught by popt_core """

    def start(self, gpio_cfg):
        mods = _windows()
        self.addCleanup(mods.stop)
        cfg = type('Cfg', (), {'get_gpio_cfg': staticmethod(lambda: gpio_cfg)})()
        with patch.object(sys, 'platform', 'win32'), patch.object(main_mod, 'POPT_CFG', cfg), \
                patch.object(gb.PinctrlBackend, 'available', classmethod(lambda cls, cmd='pinctrl': False)), \
                patch.object(gb.SysfsBackend, 'available', classmethod(lambda cls, path=None: False)):
            main_mod.poptGPIO_main(None)

    def test_without_pins(self):
        with self.assertRaises(main_mod.GpioNotConfigured), self.assertLogs(level='INFO'):
            self.start({})

    def test_with_pins(self):
        pins = {'pin_17': {'pin': 17, 'pin_dir_in': False, 'task_name': 'sysop_alarm'}}
        with self.assertRaises(IOError) as ctx, self.assertLogs(level='WARNING'):
            self.start(pins)
        self.assertNotIsInstance(ctx.exception, main_mod.GpioNotConfigured)

    def test_core_catches_both(self):
        # the start of the core catches exactly these two (DEV-Core checks it): an ImportError never comes
        src = open('core/popt_core.py', encoding='utf-8').read()
        block = src[src.index('self._gpio = poptGPIO_main(self)'):][:400]
        self.assertIn('except GpioNotConfigured', block)
        self.assertIn('except IOError', block)


if __name__ == '__main__':
    unittest.main()
