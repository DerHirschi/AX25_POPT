"""
DEV-LOGS (LOGS>AX25-5): at shutdown close_popt and the port thread both close an AXIP port; 'AXIP closed'
stood twice in the log. Now only the close of a running device logs at INFO.
"""
import cli  # noqa: F401  (import order: avoids circular imports)
import logging
import unittest
from unittest import mock

from ax25.ax25_ports.ax25Port_AXIP import AXIP


class TestAxipCloseLog(unittest.TestCase):
    def test_second_close_does_not_log_info(self):
        port = AXIP.__new__(AXIP)
        port.port_id = 3
        port.device = mock.Mock()
        port.device_is_running = True
        with self.assertLogs('PoPT', level=logging.DEBUG) as logs:
            port.close_device()
            port.close_device()
        info = [r for r in logs.records if r.levelno == logging.INFO and 'AXIP closed' in r.getMessage()]
        self.assertEqual(len(info), 1)
        self.assertFalse(port.device_is_running)


if __name__ == '__main__':
    unittest.main()
