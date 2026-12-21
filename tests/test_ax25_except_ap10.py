"""
AP-10 stage B (DEV-Cleanup B6/B7): silent except handlers in the port code.
- B6: AX25Port._rx_wants_answer gave False without a trace on any error. The result stays (only the usual wait
  after RX), but a throttled WARNING with the reason shows the programming error now.
- B7: AXIP._tx_device had a dead 'except OSError: pass' (socket.error is OSError, caught one branch before).
  Removed; an OSError from sendto still ends in the throttled 'TX failed, reinit' warning.
"""
import cli  # noqa: F401  (import order: avoids circular imports)
import logging
import unittest
from types import SimpleNamespace
from unittest import mock

from ax25.ax25_ports import ax25Port as port_mod, ax25Port_AXIP
from ax25.ax25_ports.ax25Port import AX25Port
from ax25.ax25_ports.ax25Port_AXIP import AXIP
from cfg import log_helpers


def _fresh_throttle():
    return mock.patch.object(log_helpers, '_THROTTLE', log_helpers.Throttle())


class TestRxWantsAnswerError(unittest.TestCase):
    def _port(self):
        port = object.__new__(AX25Port)
        port.port_id = 4
        port.connections = {'MD1AAA:MD2BBB': SimpleNamespace(l3_state_id=5)}
        return port

    def test_broken_frame_gives_false_and_one_warning(self):
        port = self._port()
        frame = SimpleNamespace(is_digipeated=True, addr_uid='MD1AAA:MD2BBB')    # no ctl_byte
        with _fresh_throttle(), self.assertLogs('PoPT', level=logging.DEBUG) as logs:
            self.assertFalse(port._rx_wants_answer(frame))
            self.assertFalse(port._rx_wants_answer(frame))
        warn = [r.getMessage() for r in logs.records if r.levelno == logging.WARNING]
        self.assertEqual(len(warn), 1, warn)
        self.assertIn('Port 4', warn[0])
        self.assertIn('ctl_byte', warn[0])

    def test_good_frame_logs_nothing(self):
        port = self._port()
        ctl = SimpleNamespace(flag='SABM', pf=True, cmd=True)
        frame = SimpleNamespace(is_digipeated=True, addr_uid='MD1AAA:MD2BBB', ctl_byte=ctl)
        with _fresh_throttle(), mock.patch.object(port_mod, 'log_throttled') as lt:
            self.assertTrue(port._rx_wants_answer(frame))
        lt.assert_not_called()


class TestAxipTxOsError(unittest.TestCase):
    def test_sendto_oserror_warns_and_reinits(self):
        port = AXIP.__new__(AXIP)
        port.port_id = 5
        port._port_param = ('192.0.2.10', 10093)
        port.device = mock.Mock()
        port.device.sendto.side_effect = OSError(101, 'Network is unreachable')
        port.init = mock.Mock()
        frame = SimpleNamespace(data_bytes=b'\x00' * 16, axip_add=('192.0.2.20', 10094))
        sec = mock.Mock()
        sec.allow_tx.return_value = True
        with _fresh_throttle(), \
                mock.patch.object(ax25Port_AXIP, 'get_security', return_value=sec), \
                mock.patch.object(ax25Port_AXIP, 'get_ip_by_hostname', side_effect=lambda h: h), \
                self.assertLogs('PoPT', level=logging.DEBUG) as logs:
            port._tx_device(frame, multicast=False)
        warn = [r.getMessage() for r in logs.records if r.levelno == logging.WARNING]
        self.assertEqual(len(warn), 1, warn)
        self.assertIn('reinit', warn[0])
        port.init.assert_called_once_with()


if __name__ == '__main__':
    unittest.main()
