"""Pipe S5 (PRIO 60): serial backend with a fake pyserial module (no device, no pyserial needed).
Covers: data both ways through the PipeLoop, flush_rx_at_init drops INPUT (reset_input_buffer, not flush(),
DOKU>CORE-2), c_text goes to AX.25 (the old pipe never sent it), send_at_init to the device, back-pressure in the
reader thread, reopen with backoff after the device was lost, no pyserial -> state error."""
import threading
import time
import unittest
from unittest import mock

from core.pipe import loop as loop_mod
from core.pipe.loop import PipeLoop
from core.pipe.backends import serial_dev
from core.pipe.backends.serial_dev import SerialBackend


class _Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


class _FakeDev:
    def __init__(self, mod, device, baud, timeout=None, write_timeout=None):
        if mod.fail_open:
            raise OSError('no such device')
        self.mod, self.device, self.baud = mod, device, baud
        self.rx = bytearray(mod.waiting)          # input waiting on the device before open
        self.written = bytearray()
        self.calls = []
        self.lost = False
        self.closed = False
        self.cond = threading.Condition()
        mod.devs.append(self)

    def reset_input_buffer(self):
        self.calls.append('reset_input_buffer')
        self.rx = bytearray()

    def flush(self):
        self.calls.append('flush')

    def feed(self, data):
        with self.cond:
            self.rx += data
            self.cond.notify_all()

    def read(self, n):
        with self.cond:
            if not self.rx and not self.lost and not self.closed:
                self.cond.wait(0.05)
            if self.lost:
                raise OSError('device unplugged')
            out = bytes(self.rx[:n])
            del self.rx[:n]
            return out

    def write(self, data):
        if self.lost:
            raise OSError('device unplugged')
        self.written += data
        return len(data)

    def close(self):
        with self.cond:
            self.closed = True
            self.cond.notify_all()


class _FakeSerialModule:
    def __init__(self):
        self.devs = []
        self.fail_open = False
        self.waiting = b''

    def Serial(self, *a, **k):
        return _FakeDev(self, *a, **k)


class TestSerialBackend(unittest.TestCase):
    def setUp(self):
        self.clock = _Clock()
        self.mod = _FakeSerialModule()
        self.loop = PipeLoop(clock=self.clock, start_thread=False)
        self.addCleanup(self.loop.stop)
        for name in (loop_mod, serial_dev):
            p = mock.patch.object(name, 'logger')
            p.start()
            self.addCleanup(p.stop)

    def backend(self, **kw):
        kw.setdefault('serial_module', self.mod)
        be = SerialBackend('/dev/ttyUSB0', 9600, clock=self.clock, **kw)
        ch = self.loop.add(be)
        self.loop.run_once(0)
        return be, ch

    def spin(self, cond, rounds=300):
        for _ in range(rounds):
            self.loop.run_once(0.01)
            if cond():
                return True
            time.sleep(0.002)
        return cond()

    def test_data_both_ways(self):
        be, ch = self.backend()
        self.assertEqual(be.state, 'up')
        dev = self.mod.devs[0]
        dev.feed(b'from device')
        self.assertTrue(self.spin(lambda: len(ch.to_ax25) >= 11))
        self.assertEqual(ch.to_ax25.get(), b'from device')
        self.loop.put(ch, b'from air')
        self.assertTrue(self.spin(lambda: bytes(dev.written) == b'from air'))

    def test_flush_drops_input_and_greetings(self):
        self.mod.waiting = b'old greeting'
        be, ch = self.backend(flush_rx_at_init=True, send_at_init=b'INIT\r', c_text=b'MD1ABC serial\r')
        dev = self.mod.devs[0]
        self.assertIn('reset_input_buffer', dev.calls)
        self.assertNotIn('flush', dev.calls)
        self.assertEqual(bytes(dev.written), b'INIT\r')
        self.assertTrue(self.spin(lambda: len(ch.to_ax25) >= 14))
        self.spin(lambda: False, rounds=10)
        self.assertEqual(ch.to_ax25.get(), b'MD1ABC serial\r')          # c_text, not the old greeting

    def test_no_flush_keeps_input(self):
        self.mod.waiting = b'waiting'
        be, ch = self.backend()
        self.assertTrue(self.spin(lambda: len(ch.to_ax25) >= 7))
        self.assertEqual(ch.to_ax25.get(), b'waiting')

    def test_back_pressure_in_reader(self):
        be = SerialBackend('/dev/ttyUSB0', 9600, clock=self.clock, serial_module=self.mod, limit=4096)
        ch = self.loop.add(be)
        self.loop.run_once(0)
        dev = self.mod.devs[0]
        sent = bytes(range(256)) * 64                                    # 16 KiB > 4 KiB reader queue
        dev.feed(sent)
        got = bytearray()
        for _ in range(2000):
            self.loop.run_once(0.002)
            self.assertLessEqual(len(be._rx), 4096)
            got += ch.to_ax25.get(300)
            if len(got) == len(sent):
                break
        self.assertEqual(bytes(got), sent)
        self.assertEqual(be._rx.dropped + ch.to_ax25.dropped, 0)

    def test_reopen_after_lost(self):
        be, ch = self.backend()
        dev = self.mod.devs[0]
        with dev.cond:
            dev.lost = True
            dev.cond.notify_all()
        self.assertTrue(self.spin(lambda: be.state == 'waiting'))
        self.assertIn('device lost', be.last_error)
        self.loop.put(ch, b'kept')                                       # stays while reopening
        self.spin(lambda: False, rounds=5)
        self.assertEqual(len(self.mod.devs), 1)                          # not before the backoff
        self.clock.t += 2
        self.assertTrue(self.spin(lambda: be.state == 'up'))
        self.assertEqual(be.opens, 2)
        self.assertTrue(self.spin(lambda: bytes(self.mod.devs[1].written) == b'kept'))

    def test_open_fails_backoff(self):
        self.mod.fail_open = True
        be, ch = self.backend()
        self.assertEqual(be.state, 'waiting')
        self.mod.fail_open = False
        self.clock.t += 2
        self.loop.run_once(0)
        self.assertEqual(be.state, 'up')

    def test_no_pyserial(self):
        with mock.patch.object(serial_dev, '_serial_module', side_effect=ImportError('no serial')):
            be = SerialBackend('/dev/ttyUSB0', 9600, clock=self.clock)
            self.loop.add(be)
            self.loop.run_once(0)
        self.assertEqual(be.state, 'error')
        self.assertIn('pyserial', be.last_error)

    def test_bad_cfg(self):
        be = SerialBackend('', 'x', clock=self.clock, serial_module=self.mod)
        self.loop.add(be)
        self.loop.run_once(0)
        self.assertEqual(be.state, 'error')

    def test_close_ends_reader(self):
        be, ch = self.backend()
        th = be._reader
        self.assertTrue(self.loop.remove(ch))
        self.assertFalse(th.is_alive())
        self.assertEqual(be.state, 'off')


if __name__ == '__main__':
    unittest.main()
