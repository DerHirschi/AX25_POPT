"""
FT bug hunt r42 (full disk): a received file is written buffered. When the disk is full at the very end, the flush
in close() failed, close() only logged it (debug) and finalize() gave the short file its final name - a truncated
file looked complete (DONE), and the resume data counted bytes that were never on disk. Now the file stays a
partial file with the size that is really on disk, and the transfer ends with ERROR.
"""
import errno
import json
import os
import shutil
import tempfile
import unittest

from ax25.ax25_ft import ft_resume, ft_rx_guard as guard
from ft_loopback import FtLoopback, ft_env

DATA = os.urandom(20000)


class FullAtFlush:
    """ a buffered file on a disk that is full at the end: write() takes the bytes, the flush in close() writes
        only `keep` of them and fails with ENOSPC """

    def __init__(self, fh, keep):
        self.fh, self.keep, self.buf = fh, keep, bytearray()

    def write(self, data):
        self.buf += data
        return len(data)

    def flush(self):
        self._out()

    def _out(self):
        self.fh.write(self.buf[:self.keep])
        self.fh.flush()
        self.buf.clear()
        raise OSError(errno.ENOSPC, 'No space left on device')

    def close(self):
        try:
            self._out()
        finally:
            self.fh.close()

    def __getattr__(self, name):
        return getattr(self.fh, name)


class TestRxFile(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix='ft_full_')
        self.addCleanup(shutil.rmtree, self.dir, True)

    def _check(self, f):
        self.assertEqual(f.open(), '')
        f._fh = FullAtFlush(f._fh, 600)
        self.assertTrue(f.write(os.urandom(1000)))
        self.assertEqual(f.finalize(), '')                  # not renamed
        self.assertFalse(os.path.exists(os.path.join(self.dir, 'voll.bin')))
        self.assertEqual(os.path.getsize(f.part_path), 600)
        self.assertEqual(f.received, 600)                   # what is on disk
        self.assertEqual(f.error, guard.REASON_STORE)
        return f

    def test_plain(self):
        self._check(guard.RxFile({'rx_dir': self.dir}, 'voll.bin', 1000))

    def test_resumable_counts_what_is_on_disk(self):
        f = self._check(ft_resume.ResumableRxFile({'rx_dir': self.dir}, 'voll.bin', 1000, 'MD1AAA', 'autobin'))
        with open(f.meta_path, encoding='utf-8') as fh:
            meta = json.load(fh)
        self.assertIn(600, meta.values())                   # a resume goes on at 600, not at 1000

    def test_normal_close_still_finalizes(self):
        f = guard.RxFile({'rx_dir': self.dir}, 'gut.bin', 1000)
        self.assertEqual(f.open(), '')
        self.assertTrue(f.write(os.urandom(1000)))
        self.assertTrue(f.finalize().endswith('gut.bin'))


class TestTransfer(unittest.TestCase):
    """ AutoBIN end to end: the receiver's disk is full at the last flush """

    def setUp(self):
        self.base = tempfile.mkdtemp(prefix='ft_full_tr_')
        self.addCleanup(shutil.rmtree, self.base, True)
        self.dl = os.path.join(self.base, 'dl')
        os.makedirs(self.dl)
        self.src = os.path.join(self.base, 'voll.bin')
        with open(self.src, 'wb') as fh:
            fh.write(DATA)

    def test_autobin_ends_with_error_and_keeps_the_part(self):
        with ft_env(self.dl):
            lb = FtLoopback()
            lb.start_tx(self.src, 'AutoBin')
            rx = None
            for _ in range(200):
                lb.step()
                ft = lb.rx.ft_obj
                f = getattr(getattr(ft, 'class_protocol', None), 'file', None)
                if f is not None and f._fh is not None and not isinstance(f._fh, FullAtFlush):
                    f._fh = FullAtFlush(f._fh, 5000)
                    rx = ft
                    break
            self.assertIsNotNone(rx)
            lb.run()
        self.assertEqual(rx._trace_result(), 'ERROR')
        names = [n for _root, _dirs, files in os.walk(self.dl) for n in files]
        self.assertFalse([n for n in names if n.upper() == 'VOLL.BIN'])     # no final name
        parts = [os.path.join(root, n) for root, _dirs, files in os.walk(self.dl) for n in files
                 if n.endswith('.popt-part')]
        self.assertEqual(len(parts), 1)                     # kept for a resume
        self.assertLess(os.path.getsize(parts[0]), len(DATA))


if __name__ == '__main__':
    unittest.main()
