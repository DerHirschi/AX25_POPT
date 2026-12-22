""" dama_master._raw_waiting: an exception from conn._is_tx_buffer() (COMP tx_waiting, PRP remote, L3
buffer) made the master take the station for empty without any trace. It must be logged (throttled). """
import types
import unittest
from unittest import mock

from ax25.ax25_ports import dama_master
from cfg.log_helpers import Throttle
from log_assert import assert_no_logs

LOGGER = 'ax25.ax25_ports.dama_master'


class TestRawWaitingLog(unittest.TestCase):
    def setUp(self):
        patcher = mock.patch('cfg.log_helpers._THROTTLE', Throttle())
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_error_is_logged_and_station_counts_as_empty(self):
        def boom():
            raise AttributeError("'NoneType' object has no attribute 'tx_waiting'")
        conn = types.SimpleNamespace(uid='MD1ABC:MD1XYZ', _is_tx_buffer=boom)
        with self.assertLogs(LOGGER, level='WARNING') as cm:
            self.assertFalse(dama_master._raw_waiting(conn))
        self.assertTrue(any('MD1ABC:MD1XYZ' in line and 'tx_waiting' in line for line in cm.output), cm.output)

    def test_normal_cases_are_quiet(self):
        with assert_no_logs(self, LOGGER, level='WARNING'):
            self.assertTrue(dama_master._raw_waiting(types.SimpleNamespace(_is_tx_buffer=lambda: True)))
            self.assertFalse(dama_master._raw_waiting(types.SimpleNamespace(_is_tx_buffer=lambda: 0)))
            self.assertFalse(dama_master._raw_waiting(types.SimpleNamespace()))


if __name__ == '__main__':
    unittest.main()
