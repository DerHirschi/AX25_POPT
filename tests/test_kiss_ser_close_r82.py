"""
R82 Mac (KOORDINATION>TNC-38): close_device() of a KISS serial port flushed the output (tcdrain) on every system
but Linux. On macOS a pty nobody reads keeps tcdrain blocked for ever: test_kiss_params_wire and
test_kiss_params_live_r41 hung in their cleanup on the Mac, and a TNC that holds CTS hung the close the same way.
flush_bounded() waits as long as KISSSerial._close_flush_wait() allows (at least parm_kiss_close_wait, longer
when the queued rest needs more line time), then discards the rest (never blocks) and closes.
"""
import cli  # noqa: F401  (import order: avoids circular imports)
import threading
import time
import unittest
from unittest import mock

from ax25.ax25_l2.ax25Kiss import Kiss
from ax25.ax25_ports import ax25Port_KISS
from ax25.ax25_ports.ax25Port_KISS import KISSSerial, flush_bounded
from ax25.ax25_ports.serial_opt import tnc_write_timeout


class StuckDevice:
    """ flush() blocks until reset_output_buffer() (like tcdrain on a macOS pty nobody reads) """
    def __init__(self, stuck=True, out_waiting=0, drain_s=None):
        self.drained = threading.Event()
        if not stuck:
            self.drained.set()
        self.out_waiting = out_waiting
        self.drain_s = drain_s          # slow line that is read: flush ends by itself after drain_s
        self.flushed = False
        self.resets = 0
        self.closed = 0
        self.written = []

    def write(self, data):
        self.written.append(bytes(data))

    def flush(self):
        self.drained.wait(self.drain_s if self.drain_s is not None else 10)
        self.flushed = self.resets == 0

    def reset_output_buffer(self):
        self.resets += 1
        self.drained.set()

    def close(self):
        self.closed += 1


class TestFlushBounded(unittest.TestCase):
    def test_free_line_flushes(self):
        dev = StuckDevice(stuck=False)
        self.assertTrue(flush_bounded(dev, 0.5))
        self.assertEqual(dev.resets, 0)

    def test_no_flush_attribute(self):
        self.assertTrue(flush_bounded(object(), 0.1))

    def test_stuck_line_discards_and_returns(self):
        dev = StuckDevice()
        t0 = time.monotonic()
        with self.assertLogs(ax25Port_KISS.logger, 'WARNING') as logs:
            self.assertFalse(flush_bounded(dev, 0.2, 'Port 1: '))
        self.assertLess(time.monotonic() - t0, 2.0)
        self.assertEqual(dev.resets, 1)
        self.assertTrue(any('rest discarded' in line for line in logs.output))

    def test_flush_error_is_no_crash(self):
        dev = StuckDevice(stuck=False)
        dev.flush = mock.Mock(side_effect=OSError(6, 'Device not configured'))
        self.assertTrue(flush_bounded(dev, 0.5))


def _port(cfg=None, baud=9600):
    port = object.__new__(KISSSerial)
    port.port_id = 1
    port._logTag = 'Port 1: '
    port._port_param = ('/dev/fake', baud)
    port._port_cfg = dict(cfg or {})
    port.tnc_protocol = Kiss({'parm_kiss_is_on': True, 'parm_kiss_end_cmd': [(b'\xc0\xff\xc0', True)]})
    port.device = None
    port.device_is_running = True
    return port


class TestCloseFlushWait(unittest.TestCase):
    """ review KOORDINATION (R82): no fixed wait - at 1200 baud 1 s is only about 120 bytes """
    def test_empty_queue_is_the_close_wait(self):
        self.assertEqual(_port()._close_flush_wait(StuckDevice()), 2.0)                 # B25 factory
        self.assertEqual(_port(dict(parm_kiss_close_wait=5000))._close_flush_wait(StuckDevice()), 5.0)

    def test_rest_at_a_slow_baud_rate_waits_longer(self):
        port = _port(baud=1200)
        self.assertEqual(port._close_flush_wait(StuckDevice(out_waiting=300)), 5.0)    # 2 x 300 x 10 / 1200

    def test_capped_by_the_write_timeout(self):
        port = _port(baud=1200)
        self.assertEqual(port._close_flush_wait(StuckDevice(out_waiting=10 ** 6)), tnc_write_timeout(1200))

    def test_rest_unknown_waits_the_write_timeout(self):
        class NoCount(StuckDevice):
            @property
            def out_waiting(self):
                raise OSError(25, 'Inappropriate ioctl for device')

            @out_waiting.setter
            def out_waiting(self, _value):
                pass
        self.assertEqual(_port()._close_flush_wait(NoCount()), tnc_write_timeout(9600))


class TestCloseOnMac(unittest.TestCase):
    def _close(self, port, dev):
        port.device = dev
        with mock.patch.object(ax25Port_KISS, 'is_linux', return_value=False), \
                mock.patch.object(ax25Port_KISS.time, 'sleep'):
            t0 = time.monotonic()
            port._close_handle(final=True)
        return time.monotonic() - t0

    def test_close_with_stuck_line_ends(self):
        """ counter-check: before, _close_handle() called device.flush() directly and hung (here 10 s) """
        port = _port(dict(parm_kiss_close_wait=200))
        dev = StuckDevice()
        with self.assertLogs(ax25Port_KISS.logger, 'WARNING'):
            took = self._close(port, dev)
        self.assertLess(took, 3.0)
        self.assertEqual((dev.closed, dev.resets, dev.flushed), (1, 1, False))
        self.assertIsNone(port.device)
        self.assertFalse(port.device_is_running)

    def test_slow_line_that_is_read_loses_nothing(self):
        """ review KOORDINATION: the TNC reads, but the line is slow - the rest (last frame, KISS end) needs
            1.3 s, more than a fixed 1 s; 1000 bytes at 9600 baud allow 2.1 s: flushed, nothing discarded """
        port = _port(dict(parm_kiss_close_wait=200))
        dev = StuckDevice(out_waiting=1000, drain_s=1.3)
        with mock.patch.object(ax25Port_KISS.logger, 'warning') as warn:
            self._close(port, dev)
        self.assertEqual((dev.closed, dev.resets, dev.flushed), (1, 0, True))
        warn.assert_not_called()

if __name__ == '__main__':
    unittest.main()
