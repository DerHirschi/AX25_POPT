"""Fehlerjagd R66 T1 (DEV-TNC, KOORDINATION): the serial line of the TNC2 emulator never blocks the port thread
(SOLL-7, like TCP and PTY). write_timeout 0: the line takes what it can, the rest waits in _out and goes out with
poll(); partial writes and SerialTimeoutException count as 'taken so much'. A client that takes nothing for
TX_STALL_S is seen as stalled, what waits is dropped, the line stays open. Before: a fixed 2 s timeout closed a
slow line (1200 baud, full tty buffer), reset the client's session and reopened it 5 s later."""
import sys
import time
import unittest
from types import SimpleNamespace
from unittest import mock

from ax25.ax25_ports.tnc_emu import transport as tr
from ax25.ax25_ports.tnc_emu.transport import SerialTransport


class SerialTimeoutException(Exception):
    pass


class SlowLine:
    """ a 1200 baud line: takes 'room' bytes per call (non-blocking), then nothing (SerialTimeoutException or 0) """
    def __init__(self, room=0, raise_timeout=True):
        self.room, self.raise_timeout, self.taken, self.write_timeout = room, raise_timeout, bytearray(), 'unset'
        self.in_waiting = 0
        self.closed = False

    def open(self):
        pass

    def write(self, data):
        if self.write_timeout != 0:
            time.sleep(0.5)                 # a blocking write: the port thread waits
            raise SerialTimeoutException('Write timeout')
        n = min(self.room, len(data))
        if not n and self.raise_timeout:
            raise SerialTimeoutException('Write timeout')
        self.taken += data[:n]
        self.room -= n
        return n

    def read(self, n):
        return b''

    def close(self):
        self.closed = True


class SerialCase(unittest.TestCase):
    def setUp(self):
        self.now = [100.0]
        self.line = SlowLine()
        fake = SimpleNamespace(serial_for_url=lambda url, do_not_open=True: self.line,
                               SerialTimeoutException=SerialTimeoutException)
        patcher = mock.patch.dict(sys.modules, {'serial': fake})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.t = SerialTransport({'ser_dev': '/dev/ttyX', 'ser_baud': 1200}, clock=lambda: self.now[0])
        self.events = []
        self.t.on_client = lambda c, p: self.events.append(c)
        self.t.open()

    def timed_write(self, data):
        start = time.monotonic()
        ok = self.t.write(data)
        self.assertLess(time.monotonic() - start, 0.1)
        return ok


class TestFullLine(SerialCase):
    def test_full_line_neither_blocks_nor_closes(self):
        self.assertEqual(self.line.write_timeout, 0)
        for _ in range(5):
            self.assertTrue(self.timed_write(b'x' * 1000))
        self.assertIsNotNone(self.t.serial)
        self.assertEqual(self.events, [True])                # never 'client gone'
        self.line.room = 3000                                # the line takes bytes again
        self.t.poll(0)
        self.assertEqual(len(self.line.taken), 3000)
        self.line.room = 10000
        self.t.poll(0)
        self.assertEqual(bytes(self.line.taken), b'x' * 5000)
        self.assertEqual(self.t.tx_bytes, 5000)

    def test_partial_writes_keep_the_order(self):
        self.line.raise_timeout = False
        self.line.room = 2
        self.timed_write(b'abcdef')
        self.line.room = 3
        self.t.poll(0)
        self.timed_write(b'gh')
        self.line.room = 10
        self.t.poll(0)
        self.assertEqual(bytes(self.line.taken), b'abcdefgh')

    def test_slow_line_keeps_taking_is_no_stall(self):
        self.timed_write(b'y' * 500)
        for _ in range(30):
            self.now[0] += tr.TX_STALL_S / 3
            self.line.room = 10                              # a few bytes each round
            self.t.poll(0)
        self.assertFalse(self.t.stalled)
        self.assertEqual(len(self.line.taken), 300)

    def test_client_that_never_reads_is_seen(self):
        self.timed_write(b'z' * 100)
        self.now[0] += 1
        self.t.poll(0)                                       # first round without progress: clock starts
        self.now[0] += tr.TX_STALL_S + 1
        self.t.poll(0)
        self.assertTrue(self.t.stalled)
        self.assertEqual(self.t.tx_dropped, 100)
        self.assertIsNotNone(self.t.serial)                  # the line stays open
        self.assertEqual(self.events, [True])

    def test_over_pending_max_dropped(self):
        self.assertTrue(self.timed_write(b'a' * tr.TX_PENDING_MAX))
        self.assertFalse(self.timed_write(b'b'))
        self.assertEqual(self.t.tx_dropped, 1)
        self.assertIsNotNone(self.t.serial)

    def test_other_errors_are_still_a_lost_line(self):
        def broken(_data):
            raise OSError(5, 'I/O error')
        self.line.write = broken
        self.assertFalse(self.t.write(b'q'))
        self.assertIsNone(self.t.serial)
        self.assertEqual(self.events, [True, False])


if __name__ == '__main__':
    unittest.main()
