"""
R30 (review DEV-TNC of R29): KISSSerial.init after a successful open. The TNC banner read and the switch of the
read timeout to RX_POLL_S can fail when the device is lost at that moment (USB adapter pulled). Both are a clean
open failure now: one log line, handle closed, AX25DeviceFAIL; on a device restart AX25DeviceERROR (next attempt
after the backoff). Before, the raw SerialException left init() and neither the constructor nor
_device_reopen() caught it.
"""
import cli  # noqa: F401  (import order: avoids circular imports)
import unittest
from unittest import mock

from ax25.ax25Error import AX25DeviceERROR, AX25DeviceFAIL
from ax25.ax25_l2.ax25Kiss import Kiss
from ax25.ax25_ports import ax25Port_KISS
from ax25.ax25_ports.ax25Port import RX_POLL_S
from ax25.ax25_ports.ax25Port_KISS import KISSSerial
from ax25.ax25_ports.serial_opt import SerialException


class LostSerial:
    """ opens fine; `lose_at` names the step where the device is gone: 'banner' (readall) or 'timeout' """
    lose_at = None
    made = []

    def __init__(self, *args, **kwargs):
        object.__setattr__(self, 'closed', 0)
        object.__setattr__(self, 'written', [])
        object.__setattr__(self, 'timeout', kwargs.get('timeout'))
        LostSerial.made.append(self)

    def __setattr__(self, name, value):
        if name == 'timeout' and self.lose_at == 'timeout':
            raise SerialException('could not configure port: device disconnected')
        object.__setattr__(self, name, value)

    def readall(self):
        if self.lose_at == 'banner':
            raise SerialException('device reports readiness to read but returned no data')
        return b''

    def write(self, data):
        self.written.append(bytes(data))

    def flush(self):
        pass

    def close(self):
        object.__setattr__(self, 'closed', self.closed + 1)


def _port():
    port = object.__new__(KISSSerial)
    port.port_id = 0
    port._logTag = 'Port 0: '
    port._port_param = ('/dev/fake', 9600)
    port._port_cfg = {}
    port.tnc_protocol = Kiss({'parm_kiss_init_cmd': [(b'\x1b@K', True)], 'parm_set_kiss_param': False})
    port.device = None
    port.device_is_running = False
    port._loop_is_running = True
    port._init_kiss_rx()
    return port


class TestInitDeviceLost(unittest.TestCase):
    def setUp(self):
        LostSerial.made = []
        for target, name, kw in ((ax25Port_KISS.time, 'sleep', {}),
                                 (ax25Port_KISS, 'is_macos', {'return_value': False}),
                                 (ax25Port_KISS, 'is_linux', {'return_value': True})):
            p = mock.patch.object(target, name, **kw)
            p.start()
            self.addCleanup(p.stop)

    def _serial(self, lose_at):
        return type('Lost_' + str(lose_at), (LostSerial,), {'lose_at': lose_at})

    def _init(self, port, lose_at):
        with mock.patch.object(ax25Port_KISS.serial, 'Serial', side_effect=self._serial(lose_at)):
            KISSSerial.init(port)

    def _assert_clean_failure(self, port, step):
        self.assertIsNone(port.device)
        self.assertFalse(port.device_is_running)
        self.assertTrue(port._loop_is_running)          # X3b: the loop flag stays (restart decides)
        self.assertEqual(LostSerial.made[-1].closed, 1)
        self.assertEqual(LostSerial.made[-1].written, [] if step == 'reading the TNC banner' else [b'\x1b@K\r'])
        self.assertIn(f'{step} failed', port._init_error)

    def test_ok_path_unchanged(self):
        port = _port()
        self._init(port, None)
        self.assertTrue(port.device_is_running)
        self.assertEqual(port.device.timeout, RX_POLL_S)
        self.assertEqual(port.device.written, [b'\x1b@K\r'])

    def test_banner_read_lost(self):
        port = _port()
        port._port_cfg = {'parm_dev_reconnect': False}    # U2c: with restart the first failure is DEBUG only
        with self.assertLogs(ax25Port_KISS.logger, 'ERROR'):
            with self.assertRaises(AX25DeviceFAIL):
                self._init(port, 'banner')
        self._assert_clean_failure(port, 'reading the TNC banner')

    def test_timeout_switch_lost(self):
        port = _port()
        port._port_cfg = {'parm_dev_reconnect': False}    # U2c: with restart the first failure is DEBUG only
        with self.assertLogs(ax25Port_KISS.logger, 'ERROR'):
            with self.assertRaises(AX25DeviceFAIL):
                self._init(port, 'timeout')
        self._assert_clean_failure(port, 'setting the read timeout')

    def test_restart_turns_it_into_a_device_error(self):
        """ on a device restart the failure goes to the backoff (AX25DeviceERROR), logged at DEBUG only """
        for lose_at, step in (('banner', 'reading the TNC banner'), ('timeout', 'setting the read timeout')):
            with self.subTest(lose_at=lose_at):
                port = _port()
                with mock.patch.object(ax25Port_KISS.serial, 'Serial', side_effect=self._serial(lose_at)):
                    with self.assertRaises(AX25DeviceERROR):
                        KISSSerial._device_reopen(port)
                self._assert_clean_failure(port, step)
                self.assertFalse(port._reopening)


if __name__ == '__main__':
    unittest.main()
