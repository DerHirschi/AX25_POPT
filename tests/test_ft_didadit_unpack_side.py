import cli  # noqa: F401  (import order: avoids circular imports)
"""KOORDINATION>FILETRANSFER-49: DIDADIT unpacks into a side file next to the partial file, then os.replace.
A full disk (mocked), damaged data or a stop leave the packed fragment as it was and remove the side file.
Temporary directories only."""
import errno
import gzip
import os
import tempfile
import threading
import types
import unittest
from types import SimpleNamespace
from unittest import mock

from ax25.ax25_ft import ax25FileTransfer as aft
from ax25.ax25_ft import ft_rx_guard as guard

PLAIN = (b'MD1ABC Testdatei ' * 4000)[:60000]
PACKED = gzip.compress(PLAIN)


class TestUnpackSide(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.part = os.path.join(self.tmp.name, 'f.popt-part')
        self.side = os.path.join(self.tmp.name, 'f.unpack.popt-part')
        with open(self.part, 'wb') as fh:
            fh.write(PACKED)
        self.rx = SimpleNamespace(part_path=self.part, _fh=open(self.part, 'r+b'), space_ok=lambda n: True,
                                  received=len(PACKED))
        self.rx._fh.seek(0, os.SEEK_END)
        self.addCleanup(lambda: self.rx._fh and self.rx._fh.close())
        host = SimpleNamespace(_check_stop=threading.Event(), ft_root=SimpleNamespace(log_prefix=lambda: ''))
        host._open_part = aft.DidaditMODE._open_part
        host._check_point = types.MethodType(aft.DidaditMODE._check_point, host)
        self.host = host

    def unpack(self, size=len(PLAIN), data=None):
        if data is not None:
            with open(self.part, 'wb') as fh:
                fh.write(data)
        return aft.DidaditMODE._unpack_part(self.host, self.rx, size, 'gzip')

    def content(self):
        with open(self.part, 'rb') as fh:
            return fh.read()

    def assertFragmentKept(self, packed=PACKED):
        self.assertEqual(self.content(), packed)
        self.assertFalse(os.path.exists(self.side))
        self.assertNotIn(self.side, guard._active_parts)

    def test_unpacked_in_place(self):
        problem, md5 = self.unpack()
        self.assertEqual(problem, '')
        self.assertEqual(self.content(), PLAIN)
        self.assertEqual((self.rx.received, self.rx._fh.tell()), (len(PLAIN), len(PLAIN)))
        self.assertFalse(os.path.exists(self.side))
        import hashlib
        self.assertEqual(md5, hashlib.md5(PLAIN).hexdigest())

    def test_disk_full_while_writing_keeps_the_fragment(self):
        real = os.fdopen

        class Full:
            def __init__(self, fh):
                self._fh, self.n = fh, 0

            def write(self, data):
                self.n += len(data)
                if self.n > 20000:
                    raise OSError(errno.ENOSPC, 'No space left on device')
                return self._fh.write(data)

            def __getattr__(self, name):
                return getattr(self._fh, name)

            def __enter__(self):
                return self

            def __exit__(self, *exc):
                self._fh.close()
                return False

        def fdopen(fd, mode='r', *a, **kw):
            fh = real(fd, mode, *a, **kw)
            return Full(fh) if mode == 'wb' else fh
        with mock.patch.object(aft.os, 'fdopen', fdopen):
            with self.assertRaises(OSError):
                self.unpack()
        self.assertFragmentKept()

    def test_disk_full_at_the_last_flush_keeps_the_fragment(self):
        with mock.patch.object(aft.os, 'fsync', side_effect=OSError(errno.ENOSPC, 'full')):
            with self.assertRaises(OSError):
                self.unpack()
        self.assertFragmentKept()

    def test_damaged_and_wrong_size_keep_the_fragment(self):
        bad = PACKED[:200] + b'\xff' * 300
        self.assertTrue(self.unpack(data=bad)[0])
        self.assertFragmentKept(bad)
        self.assertEqual(self.unpack(size=len(PLAIN) - 1, data=PACKED)[0], 'unpacked size differs from SIZE')
        self.assertFragmentKept()

    def test_stop_keeps_the_fragment(self):
        self.host._check_stop.set()
        with self.assertRaises(aft._CheckCancelled):
            self.unpack()
        self.assertFragmentKept()

    def test_side_file_is_a_part_cleanup_knows(self):
        self.assertTrue(self.side.endswith(guard.PART_EXT))


if __name__ == '__main__':
    unittest.main()
