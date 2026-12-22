"""DEV-Cleanup r42 (CLEANUP>FILETRANSFER-2) in the file transfer:
SOLL-1 ft_compress: the unpacked stream comes piece by piece (pieces()), never a whole packed chunk at once, and
       _unpack_part checks for a stop per piece.
SOLL-2 ft_rx_guard RxFile.close: the reservation (_open_rx, _active_parts) always goes, also when the file was
       closed already (a failed adopt()).
NIT    ft_resume: no .json.tmp stays after a failed replace.
Temporary directories only; calls MD<n>xxx, invented.
"""
import gzip
import os
import tempfile
import threading
import types
import unittest
from types import SimpleNamespace
from unittest import mock

from ax25.ax25_ft import ft_compress as fc
from ax25.ax25_ft import ft_resume, ft_rx_guard as guard
from ax25.ax25_ft import ax25FileTransfer as aft


class TestPiecesOneByOne(unittest.TestCase):

    def test_bomb_is_unpacked_only_as_far_as_asked(self):
        size = 64 << 20
        bomb = gzip.compress(b'\0' * size, 9)            # about 64 KiB packed: one rx chunk
        self.assertLessEqual(len(bomb), 2 * fc.CHUNK)
        u = fc.unpacker('gzip', size)
        it = u.pieces(bomb)
        first = next(it)
        self.assertLessEqual(len(first), fc.CHUNK)
        self.assertLessEqual(u._total, fc.CHUNK)          # nothing beyond the piece handed out
        n = len(first) + sum(len(p) for p in it)
        self.assertEqual(n, size)

    def test_lzma_pieces(self):
        if fc.lzma is None:
            self.skipTest('no lzma')
        raw = b'MD1AAA ' * 50000
        u = fc.unpacker('lzma', len(raw))
        it = u.pieces(fc.lzma.compress(raw, format=fc.lzma.FORMAT_XZ))
        first = next(it)
        self.assertLessEqual(u._total, fc.CHUNK)
        self.assertEqual(first + b''.join(it) + u.end(), raw)

    def test_feed_still_a_list(self):
        raw = b'x' * 1000
        u = fc.unpacker('gzip', len(raw))
        out = u.feed(gzip.compress(raw))
        self.assertIsInstance(out, list)
        self.assertEqual(b''.join(out) + u.end(), raw)

    def test_damage_is_compress_error(self):
        u = fc.unpacker('gzip', 100)
        with self.assertRaises(fc.CompressError):
            list(u.pieces(b'\x1f\x8b\x08\x00' + b'\xff' * 40))

    def test_unpack_part_stops_between_pieces(self):
        """ a stop (the connection ends) is seen after the first piece, not after the whole chunk """
        size = 16 << 20
        with tempfile.TemporaryDirectory() as d:
            part = os.path.join(d, 'f.popt-part')
            with open(part, 'wb') as fh:
                fh.write(gzip.compress(b'\0' * size, 9))
            rx = SimpleNamespace(part_path=part, _fh=open(part, 'r+b'), space_ok=lambda n: True, received=0)
            host = SimpleNamespace(_check_stop=threading.Event(), ft_root=SimpleNamespace(log_prefix=lambda: ''))
            host._open_part = aft.DidaditMODE._open_part                     # static
            host._check_point = types.MethodType(aft.DidaditMODE._check_point, host)
            seen = []
            real = fc._ZlibUnpacker.pieces

            def pieces(self_u, data):
                for p in real(self_u, data):
                    seen.append(len(p))
                    host._check_stop.set()          # stop after the first piece
                    yield p
            try:
                with mock.patch.object(fc._ZlibUnpacker, 'pieces', pieces):
                    with self.assertRaises(aft._CheckCancelled):
                        aft.DidaditMODE._unpack_part(host, rx, size, 'gzip')
            finally:
                rx._fh.close()
            self.assertEqual(len(seen), 1)


class TestCloseReleases(unittest.TestCase):

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.cfg = {'rx_dir': self.tmp.name}

    def tearDown(self):
        self.tmp.cleanup()

    def _open(self):
        f = ft_resume.ResumableRxFile(self.cfg, 'bericht.txt', 1000, 'MD1AAA', 'didadit')
        self.assertEqual(f.open(), '')
        self.assertIn(f, guard._open_rx)
        self.assertIn(f.part_path, guard._active_parts)
        return f

    def test_close_after_failed_adopt(self):
        f = self._open()
        f._fh.close()
        f._fh = None                    # as adopt() leaves it when _reopen_empty fails
        f.close()
        self.assertNotIn(f, guard._open_rx)
        self.assertNotIn(f.part_path, guard._active_parts)

    def test_close_normal(self):
        f = self._open()
        f.close()
        self.assertNotIn(f, guard._open_rx)
        self.assertNotIn(f.part_path, guard._active_parts)

    def test_no_tmp_after_failed_replace(self):
        f = self._open()
        with mock.patch.object(ft_resume.os, 'replace', side_effect=OSError('disk')):
            f._write_meta()
        self.assertFalse(os.path.exists(f.meta_path + '.tmp'))
        f.close()


if __name__ == '__main__':
    unittest.main()
