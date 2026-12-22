"""Long-run robustness (DEV-Cleanup CLEANUP>NETROM-3): the routing history writer and the IP kernel
reader must not die silently; the writer queue is bounded."""
import os
import queue
import tempfile
import threading
import time
import unittest
from unittest import mock

from core.routing import history as H
from core.routing.ip import ip_kernel as K


class TestHistoryWriter(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.hist = H.RoutingHistory(os.path.join(self.tmp.name, 'routing'))

    def tearDown(self):
        self.hist.stop()
        self.tmp.cleanup()

    def _lines(self):
        out = []
        for name in sorted(os.listdir(self.hist.path)):
            with open(os.path.join(self.hist.path, name), encoding='utf-8') as fh:
                out += fh.read().splitlines()
        return out

    def test_not_serializable_is_written_as_text(self):
        self.hist.start()
        self.hist._put('events', dict(t=time.time(), k='x', x=object.__new__(object)))
        self.hist.stop()
        self.assertEqual(len(self._lines()), 1)

    def test_writer_survives_an_error(self):
        calls = []

        def broken(buffer):
            calls.append(1)
            if len(calls) == 1:
                raise RuntimeError('disk gone')
            H.RoutingHistory._flush(self.hist, buffer)
        with mock.patch.object(self.hist, '_flush', broken), mock.patch.object(H, 'FLUSH_SEC', 0), \
                self.assertLogs(level='ERROR'):
            self.hist.start()
            self.hist._put('events', dict(t=time.time(), k='a'))
            deadline = time.time() + 10
            while not calls and time.time() < deadline:
                time.sleep(0.05)
            self.hist._put('events', dict(t=time.time(), k='b'))
            self.hist.stop(timeout=10)
        self.assertEqual(self.hist.errors, 1)
        self.assertEqual(len(self._lines()), 1)              # 'b' written after the error
        self.assertIn('"k":"b"', self._lines()[0])

    def test_queue_is_bounded(self):
        self.hist._q = queue.Queue(maxsize=3)                # writer not started
        with self.assertLogs(level='WARNING'):
            for i in range(5):
                self.hist._put('events', dict(t=time.time(), k=str(i)))
        self.assertEqual((self.hist._q.qsize(), self.hist.dropped), (3, 2))

    def test_stop_with_full_queue_does_not_hang(self):
        self.hist._q = queue.Queue(maxsize=1)
        self.hist._put('events', dict(t=time.time(), k='a'))
        self.hist._thread = threading.Thread(target=lambda: None)   # dead writer
        self.hist._thread.start()
        with self.assertLogs(level='WARNING'):
            self.hist.stop(timeout=0.1)


class TestKernelReader(unittest.TestCase):
    def test_post_error_keeps_reading(self):
        posted = []

        def post(data):
            posted.append(data)
            if len(posted) == 1:
                raise ValueError('queue closed')
        dev = K.KernelTun(post)
        rd, wr = os.pipe()
        packets = [bytes([0x45]) + b'a' * 19, bytes([0x45]) + b'b' * 19]
        reads = iter(packets)

        def fake_read(fd, size):
            try:
                return next(reads)
            except StopIteration:
                dev._running = False
                return b''
        dev.fd, dev._running = rd, True
        with mock.patch.object(K.os, 'read', fake_read), \
                mock.patch.object(K.select, 'select', lambda r, w, x, t: (r, [], [])), \
                self.assertLogs(level='ERROR'):
            dev._reader()
        os.close(rd)
        os.close(wr)
        self.assertEqual(len(posted), 2)                     # kept reading after the error
        self.assertIn('queue closed', dev.error)


if __name__ == '__main__':
    unittest.main()
