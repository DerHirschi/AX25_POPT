"""Fehlerjagd R42 A1 (DEV-TNC): serial TNC ports open the device with a write timeout.

Without it a TNC that takes no bytes (hung USB serial, RTS/CTS held, a PTY nobody reads) blocked write()
for ever: the port thread hung in TX, and close() hung in the KISS end command. Now the write fails after
tnc_write_timeout(baud), TX raises AX25DeviceERROR (the port thread restarts the device) and close() ends.
"""
import os
import threading
import time
import unittest
from unittest import mock

import cli  # noqa: F401  (import order: avoids circular imports)
from ax25.ax25Error import AX25DeviceERROR
from ax25.ax25_ports import ax25Port_KISS as kiss_mod
from ax25.ax25_ports import ax25Port_6PACK as sixpack_mod
from ax25.ax25_ports.ax25Port_KISS import KISSSerial
from ax25.ax25_ports.serial_opt import serial, tnc_write_timeout, WRITE_TIMEOUT_MIN_S
from device_fakes import PtySerial, make_port, port_cfg, tx_frame, ui_frame_bytes

HAS_PTY = hasattr(os, 'openpty') and serial is not None


class TestWriteTimeoutValue(unittest.TestCase):
    def test_slow_lines_get_time_for_a_full_buffer(self):
        self.assertAlmostEqual(tnc_write_timeout(1200), 2 * 4096 * 10 / 1200)
        self.assertAlmostEqual(tnc_write_timeout(9600), 2 * 4096 * 10 / 9600)

    def test_fast_lines_get_the_minimum(self):
        self.assertEqual(tnc_write_timeout(115200), WRITE_TIMEOUT_MIN_S)

    def test_bad_baud_is_still_bounded(self):
        for baud in (None, '', 'x', 0, -5):
            self.assertGreater(tnc_write_timeout(baud), 0)

    def test_baud_as_text(self):
        self.assertEqual(tnc_write_timeout('9600'), tnc_write_timeout(9600))


class TestSixPackOpen(unittest.TestCase):
    @unittest.skipIf(serial is None, 'pyserial needed')
    def test_open_serial_passes_write_timeout(self):
        port = object.__new__(sixpack_mod.SixPackSerial)
        port._port_param = ('/dev/null-test', 9600)
        port._port_cfg = {}                 # old config without B25 keys: computed from the baud rate
        with mock.patch.object(sixpack_mod.serial, 'Serial') as ser:
            port._open_serial()
        self.assertEqual(ser.call_args.kwargs.get('write_timeout'), tnc_write_timeout(9600))


@unittest.skipUnless(HAS_PTY, 'PTY needed (Linux/macOS)')
class TestKissSerialTncTakesNothing(unittest.TestCase):
    """ the TNC side of the PTY is never read: the tty buffer fills and write() would block """

    def setUp(self):
        self.pty = PtySerial()
        self.addCleanup(self.pty.close)
        with mock.patch.object(kiss_mod.time, 'sleep'), \
                mock.patch.object(kiss_mod, 'serial_write_timeout', return_value=0.3):   # B25: open path
            self.port = make_port(KISSSerial, port_cfg(7, 'KISSSER', (self.pty.path, 9600)))
        self.pty.read_all(0.2)              # init bytes; from here on nobody reads

    def tearDown(self):
        self.pty.read_all(0.5)              # in case: unblock anything still writing
        with mock.patch.object(kiss_mod.time, 'sleep'):
            self.port.close_device()

    def test_open_with_write_timeout(self):
        self.assertEqual(self.port.device.write_timeout, 0.3)

    def _fill(self):
        raw = ui_frame_bytes('MD1ABC', 'MD2XYZ', b'x' * 250)
        result = {}

        def writer():
            try:
                for _n in range(10000):
                    self.port._tx_device(tx_frame(raw))
            except Exception as e:      # noqa: BLE001  (the test looks at the type)
                result['err'] = e

        th = threading.Thread(target=writer, daemon=True)
        th.start()
        th.join(15)
        return th, result

    def test_tx_fails_instead_of_hanging(self):
        th, result = self._fill()
        self.assertFalse(th.is_alive(), 'TX still blocked in write()')
        self.assertIsInstance(result.get('err'), AX25DeviceERROR)

    def test_close_ends_while_the_tnc_takes_nothing(self):
        th, _result = self._fill()
        self.assertFalse(th.is_alive())
        done = threading.Event()

        def closer():
            with mock.patch.object(kiss_mod.time, 'sleep'):
                self.port.close_device()
            done.set()

        start = time.monotonic()
        threading.Thread(target=closer, daemon=True).start()
        self.assertTrue(done.wait(10), 'close_device() hung in the KISS end command')
        self.assertLess(time.monotonic() - start, 10)
        self.assertIsNone(self.port.device)


if __name__ == '__main__':
    unittest.main()
