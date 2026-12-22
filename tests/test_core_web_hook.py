"""DEV-Core: web interface hooked into the core (KOORDINATION>CORE-16): start_web at the end of the
core start, stop_web at the beginning of close_popt; a web error never stops PoPT."""
import inspect
import sys
import unittest
from unittest import mock

import cli  # noqa: F401  (import order: avoids circular imports)
from core import popt_core
from core.popt_core import PoPTCore


class TestWebHook(unittest.TestCase):

    def _core(self):
        return PoPTCore.__new__(PoPTCore)

    def test_start_calls_start_web_with_core(self):
        core = self._core()
        with mock.patch('web.service.start_web') as start:
            core._start_web()
        start.assert_called_once_with(core)

    def test_start_error_is_logged_not_raised(self):
        core = self._core()
        with mock.patch('web.service.start_web', side_effect=RuntimeError('boom')), \
                self.assertLogs(popt_core.logger, level='ERROR'):
            core._start_web()

    def test_missing_web_package_is_logged_not_raised(self):
        core = self._core()
        with mock.patch.dict(sys.modules, {'web.service': None}), \
                self.assertLogs(popt_core.logger, level='ERROR'):
            core._start_web()
            PoPTCore._stop_web()

    def test_stop_calls_stop_web(self):
        with mock.patch('web.service.stop_web') as stop:
            PoPTCore._stop_web()
        stop.assert_called_once_with()

    def test_stop_error_is_logged_not_raised(self):
        with mock.patch('web.service.stop_web', side_effect=RuntimeError('boom')), \
                self.assertLogs(popt_core.logger, level='ERROR'):
            PoPTCore._stop_web()

    def test_real_service_all_off_nothing_listens(self):
        from web import service
        core = self._core()
        try:
            with mock.patch.object(service, '_config_web_cfg', return_value={}):
                core._start_web()
                web = service.get_web_service()
                self.assertIsNotNone(web)
                self.assertEqual(web.listeners, {})
        finally:
            PoPTCore._stop_web()
        self.assertIsNone(service.get_web_service())

    def test_order_in_core(self):
        init = inspect.getsource(PoPTCore._init_parts)          # the init body since the storage bug hunt
        self.assertLess(init.index('self._security.start()'), init.index('self._start_web()'))
        self.assertLess(init.index('self._init_bbs()'), init.index('self._start_web()'))
        self.assertLess(init.index('self._start_web()'), init.index('"PH: Init Complete"'))
        close = inspect.getsource(PoPTCore.close_popt)
        self.assertLess(close.index('self._stop_web'), close.index('self._shutdown.run'))
        self.assertLess(close.index('self._stop_web'), close.index('close_all_ports'))


if __name__ == '__main__':
    unittest.main()
