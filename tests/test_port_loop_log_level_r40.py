"""R40 (DIREWOLF>TNC-8 SOLL): 'port loop stopped' is DEBUG when the device restart takes over, ERROR without it."""
import logging
import unittest
from types import SimpleNamespace

from ax25.ax25_ports.ax25Port import AX25Port
from ax25.ax25Error import AX25DeviceERROR
from cfg.logger_config import logger as POPT_LOGGER


def fake_port(reconnect: bool, closing: bool = False):
    port = SimpleNamespace(port_id=3)
    port._reconnect_enabled = lambda: reconnect
    port._close_requested = lambda: closing
    return port


class TestLoopStoppedLevel(unittest.TestCase):
    def levels(self, port, where='RX'):
        with self.assertLogs(POPT_LOGGER, level=logging.DEBUG) as cm:
            AX25Port._note_device_lost(port, AX25DeviceERROR('connection closed by the KISS TCP peer'), where)
        return [(r.levelno, r.getMessage()) for r in cm.records]

    def test_restart_wanted_debug(self):
        port = fake_port(True)
        records = self.levels(port)
        self.assertEqual(records[0][0], logging.DEBUG)
        self.assertIn('Port 3: port loop stopped: ', records[0][1])
        self.assertTrue(port._device_lost)
        self.assertTrue(port.device_error.startswith('RX: '))

    def test_no_restart_error(self):
        records = self.levels(fake_port(False), 'TX')
        self.assertEqual(records[0][0], logging.ERROR)
        self.assertIn('port loop stopped (TX): ', records[0][1])

    def test_closing_error(self):
        self.assertEqual(self.levels(fake_port(True, closing=True))[0][0], logging.ERROR)


if __name__ == '__main__':
    unittest.main()
