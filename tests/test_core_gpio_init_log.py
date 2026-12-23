"""DEV-Core: GPIO init log level (LOGS>CORE-3, PLAN-AUTOMATION>CORE-4): no pins configured -> no
WARNING (GpioNotConfigured, DEBUG), a real IOError with pins set up -> WARNING as before."""
import inspect
import unittest

import cli  # noqa: F401  (import order: avoids circular imports)
from core import popt_core


class TestGpioInitLog(unittest.TestCase):

    def test_not_configured_is_ioerror_or_absent(self):
        exc = popt_core.GpioNotConfigured
        if exc == ():
            self.skipTest('poptGPIO has no GpioNotConfigured yet')
        self.assertTrue(issubclass(exc, IOError))

    def test_handler_order(self):
        src = inspect.getsource(popt_core.PoPTCore._init_parts)     # the init body since the storage bug hunt
        i_nc, i_io = src.index('except GpioNotConfigured'), src.index('except IOError as e:')
        self.assertLess(i_nc, i_io)                         # the special case before the general one
        block = src[i_nc:i_io]
        self.assertIn('logger.debug', block)
        self.assertNotIn('logger.warning', block)
        self.assertIn('logger.warning', src[i_io:i_io + 200])

    def test_empty_tuple_catches_nothing(self):
        try:
            try:
                raise IOError('no device')
            except ():
                self.fail('() must not catch')
        except IOError:
            pass


if __name__ == '__main__':
    unittest.main()
