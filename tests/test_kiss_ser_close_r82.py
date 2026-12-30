"""
R82 Mac (KOORDINATION>TNC-38): close_device() of a KISS serial port flushed the output (tcdrain) on every system
but Linux. On macOS a pty nobody reads keeps tcdrain blocked for ever: test_kiss_params_wire and
test_kiss_params_live_r41 hung in their cleanup on the Mac, and a TNC that holds CTS hung the close the same way.
flush_bounded() waits FLUSH_WAIT_S, then discards the rest (never blocks) and closes.
"""
import cli  # noqa: F401  (import order: avoids circular imports)
import threading
import time
import unittest
from unittest import mock

from ax25.ax25_l2.ax25Kiss import Kiss
from ax25.ax25_ports import ax25Port_KISS
from ax25.ax25_ports.ax25Port_KISS import KISSSerial, flush_bounded


class StuckDevice:
    """ flush() blocks until reset_output_buffer() (like tcdrain on a macOS pty nobody reads) """
    def __init__(self, stuck=True):
        self.drained = threading.Event()
        if not stuck:
            self.drained.set()
        self.resets = 0
        self.closed = 0
        self.written = []

    def write(self, data):
        self.written.append(bytes(data))

    def flush(self):
        self.drained.wait(10)

    def reset_output_buffer(self):
        self.resets += 1
        self.drained.set()

    def close(self):
        self.closed += 1


class TestFlushBounded(unittest.TestCase):
    def test_free_line_flushes(self):
        dev = StuckDevice(stuck=False)
        self.assertTrue(flush_bounded(dev, wait_s=0.5))
        self.assertEqual(dev.resets, 0)

    def test_no_flush_attribute(self):
        self.assertTrue(flush_bounded(object(), wait_s=0.1))

    def test_stuck_line_discards_and_returns(self):
        dev = StuckDevice()
        t0 = time.monotonic()
        with self.assertLogs(ax25Port_KISS.logger, 'WARNING') as logs:
            self.assertFalse(flush_bounded(dev, 'Port 1: ', wait_s=0.2))
        self.assertLess(time.monotonic() - t0, 2.0)
        self.assertEqual(dev.resets, 1)
        self.assertTrue(any('rest discarded' in line for line in logs.output))

    def test_flush_error_is_no_crash(self):
        dev = StuckDevice(stuck=False)
        dev.flush = mock.Mock(side_effect=OSError(6, 'Device not configured'))
        self.assertTrue(flush_bounded(dev, wait_s=0.5))


class TestCloseOnMac(unittest.TestCase):
    def test_close_with_stuck_line_ends(self):
        """ counter-check: before, _close_handle() called device.flush() directly and hung (here 10 s) """
        port = object.__new__(KISSSerial)
        port.port_id = 1
        port._logTag = 'Port 1: '
        port._port_cfg = {}
        port.tnc_protocol = Kiss({'parm_kiss_is_on': True, 'parm_kiss_end_cmd': [(b'\xc0\xff\xc0', True)]})
        dev = port.device = StuckDevice()
        port.device_is_running = True
        with mock.patch.object(ax25Port_KISS, 'is_linux', return_value=False), \
                mock.patch.object(ax25Port_KISS, 'FLUSH_WAIT_S', 0.2), \
                mock.patch.object(ax25Port_KISS.time, 'sleep'), \
                self.assertLogs(ax25Port_KISS.logger, 'WARNING'):
            t0 = time.monotonic()
            port._close_handle(final=True)
        self.assertLess(time.monotonic() - t0, 3.0)
        self.assertEqual(dev.closed, 1)
        self.assertEqual(dev.resets, 1)
        self.assertIsNone(port.device)
        self.assertFalse(port.device_is_running)


if __name__ == '__main__':
    unittest.main()
