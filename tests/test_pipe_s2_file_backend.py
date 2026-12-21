"""Pipe S2 (PRIO 60, P3b step 1): ByteQueue (bounded, back-pressure, threads) and the new file backend (atomic take
over of the TX file M3, pieces only as far as there is room, a work file from a crash is sent first, RX file created
only in an existing folder, errors set the state and never raise). Temp folders, fake clock, no PoPT start."""
import os
import shutil
import tempfile
import threading
import unittest

from core.pipe.buffers import ByteQueue, clamp_limit, DEFAULT_LIMIT, LIMIT_MIN, LIMIT_MAX
from core.pipe.backends.file_dev import FileBackend, WORK_SUFFIX


class _Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


class TestByteQueue(unittest.TestCase):
    def test_limits_clamped(self):
        self.assertEqual(clamp_limit('x'), DEFAULT_LIMIT)
        self.assertEqual(clamp_limit(1), LIMIT_MIN)
        self.assertEqual(clamp_limit(10 ** 9), LIMIT_MAX)

    def test_partial_and_all_or_nothing(self):
        q = ByteQueue(LIMIT_MIN)
        self.assertEqual(q.put(b'a' * (LIMIT_MIN - 10)), LIMIT_MIN - 10)
        self.assertEqual(q.put(b'b' * 20, partial=False), 0)       # all or nothing: nothing
        self.assertEqual(q.dropped, 20)
        self.assertEqual(q.put(b'c' * 20), 10)                      # what fits
        self.assertEqual(q.dropped, 30)
        self.assertTrue(q.high())
        self.assertEqual(len(q.get(LIMIT_MIN // 2 + 1)), LIMIT_MIN // 2 + 1)
        self.assertTrue(q.low())
        self.assertFalse(q.high())

    def test_get_unget_order(self):
        q = ByteQueue()
        q.put(b'hello world')
        part = q.get(5)
        q.unget(part[2:])
        self.assertEqual(q.get(), b'llo world')
        self.assertEqual(q.get(), b'')
        self.assertEqual((q.total_in, q.total_out), (11, 11))

    def test_threads_never_pass_limit_or_lose_order(self):
        q = ByteQueue(LIMIT_MIN)
        sent = bytes(range(256)) * 200
        got = bytearray()
        done = threading.Event()

        def writer():
            pos = 0
            while pos < len(sent):
                pos += q.put(sent[pos:pos + 300], partial=True) if q.room() >= 300 else 0
            done.set()

        th = threading.Thread(target=writer)
        th.start()
        while not (done.is_set() and len(q) == 0):
            self.assertLessEqual(len(q), q.limit)
            got += q.get(512)
        th.join(5)
        self.assertEqual(bytes(got), sent)
        self.assertEqual(q.dropped, 0)


class _Tmp(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix='pipe_s2_')
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.clock = _Clock()
        self.tx = os.path.join(self.tmp, 'tx.txt')
        self.rx = os.path.join(self.tmp, 'rx.txt')

    def be(self, **kw):
        kw.setdefault('tx_path', self.tx)
        kw.setdefault('rx_path', self.rx)
        b = FileBackend(clock=self.clock, poll_s=10, **kw)
        b.open()
        return b

    def write_tx(self, data):
        with open(self.tx, 'wb') as f:
            f.write(data)

    def drain(self, b, room=1 << 20):
        out = bytearray()
        while True:
            data = b.read(room)
            if not data:
                return bytes(out)
            out += data


class TestFileTx(_Tmp):
    def test_take_over_atomic_and_poll(self):
        b = self.be()
        self.assertEqual(b.state, 'up')
        self.write_tx(b'one\r')
        b.tick()
        self.assertFalse(os.path.exists(self.tx))                   # moved away at once (M3)
        self.assertTrue(os.path.exists(self.tx + WORK_SUFFIX))
        self.assertEqual(self.drain(b), b'one\r')
        self.assertFalse(os.path.exists(self.tx + WORK_SUFFIX))
        self.write_tx(b'two\r')
        b.tick()                                                    # before the next poll: not taken
        self.assertTrue(os.path.exists(self.tx))
        self.clock.t += 10
        b.tick()
        self.assertEqual(self.drain(b), b'two\r')

    def test_pieces_with_room_and_new_file_waits(self):
        b = self.be()
        self.write_tx(b'abcdefghij')
        b.tick()
        self.assertEqual(b.read(0), b'')                            # no room: nothing read
        self.assertEqual(b.read(4), b'abcd')
        self.write_tx(b'NEW')
        self.clock.t += 10
        b.tick()                                                    # work file not used up: the new one waits
        self.assertTrue(os.path.exists(self.tx))
        self.assertTrue(b.pending())
        self.assertEqual(self.drain(b, 3), b'efghij')
        self.clock.t += 10
        b.tick()
        self.assertEqual(self.drain(b), b'NEW')

    def test_work_file_from_crash_sent_first(self):
        with open(self.tx + WORK_SUFFIX, 'wb') as f:
            f.write(b'left over')
        self.write_tx(b'newer')
        b = self.be()
        b.tick()
        self.assertEqual(self.drain(b), b'left over')
        self.clock.t += 10
        b.tick()
        self.assertEqual(self.drain(b), b'newer')

    def test_missing_tx_is_no_error(self):
        b = self.be()
        for _ in range(5):
            self.clock.t += 10
            b.tick()
        self.assertEqual((b.state, b.read(100)), ('up', b''))

    def test_no_files_configured(self):
        b = self.be(tx_path='', rx_path='')
        self.assertEqual(b.state, 'error')


class TestFileRx(_Tmp):
    def test_rx_created_and_appended(self):
        b = self.be()
        self.assertEqual(b.write(b'ab'), 2)
        self.assertEqual(b.write(b'cd'), 2)
        with open(self.rx, 'rb') as f:
            self.assertEqual(f.read(), b'abcd')

    def test_rx_folder_missing_then_there(self):
        rx = os.path.join(self.tmp, 'sub', 'rx.txt')
        b = self.be(rx_path=rx)
        self.assertEqual(b.write(b'x'), 0)
        self.assertEqual(b.state, 'error')
        self.assertFalse(os.path.exists(os.path.dirname(rx)))      # no folder made
        os.mkdir(os.path.dirname(rx))
        self.assertEqual(b.write(b'x'), 1)
        self.assertEqual(b.state, 'up')
        self.assertIn('folder', b.last_error)

    def test_rx_path_is_folder(self):
        b = self.be(rx_path=self.tmp)
        self.assertEqual(b.write(b'x'), 0)
        self.assertEqual(b.state, 'error')

    def test_no_rx_file_takes_data(self):
        b = self.be(rx_path='')
        self.assertEqual(b.write(b'xyz'), 3)

    def test_close_keeps_work_file(self):
        b = self.be()
        self.write_tx(b'abc')
        b.tick()
        b.read(1)
        b.close()
        self.assertEqual(b.state, 'off')
        self.assertTrue(os.path.exists(self.tx + WORK_SUFFIX))


if __name__ == '__main__':
    unittest.main()
