""" ft_history._cfg: if the FT settings cannot be read, _prune cuts with the defaults and saves, so older
entries are lost for good. That fallback stays, but it must not be silent any more. """
import unittest
from unittest import mock

from ax25.ax25_ft import ft_history
from cfg.log_helpers import Throttle
from log_assert import assert_no_logs


class TestFtHistoryCfgLog(unittest.TestCase):
    def setUp(self):
        patcher = mock.patch('cfg.log_helpers._THROTTLE', Throttle())
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_unreadable_cfg_is_logged(self):
        with mock.patch('ax25.ax25_ft.ft_rx_guard.load_ft_cfg', side_effect=KeyError('ft_cfg')):
            with self.assertLogs('PoPT', level='WARNING') as cm:
                self.assertEqual(ft_history._cfg(), {})
        self.assertTrue(any('history settings not readable' in line for line in cm.output), cm.output)

    def test_readable_cfg_is_quiet(self):
        cfg = {'history_max': 5, 'history_days': 2}
        with mock.patch('ax25.ax25_ft.ft_rx_guard.load_ft_cfg', return_value=cfg):
            with assert_no_logs(self, 'PoPT', level='WARNING'):
                self.assertEqual(ft_history._cfg(), cfg)


if __name__ == '__main__':
    unittest.main()
