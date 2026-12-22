"""
DEV-FileTransfer, Fehlerjagd r42 (CLEANUP>FILETRANSFER-3): the partial file or the upload cannot be removed after the
hard link (Windows lock). ft_rx_guard.RxFile._rename and share_upload._move_no_replace had link and unlink in one
try: the failing unlink went on to the next candidate name, one more hard link per name; finalize gave ''.
Now the file counts as in place after the link, the old name only stays (WARNING).
"""
import os
import shutil
import tempfile
import unittest
from unittest import mock

from ax25.ax25_ft import ft_rx_guard as guard
from ax25.ax25_ft import share_upload
from ax25.ax25_ft.ft_rx_guard import RxFile
from cfg.ft_cfg import normalize_ft_cfg

DATA = bytes(range(256)) * 8


def locked(name_part):
    """ os.unlink that fails for paths containing name_part, as a Windows lock """
    real = os.unlink

    def unlink(path, *a, **kw):
        if name_part in str(path):
            raise PermissionError(13, 'locked', str(path))
        return real(path, *a, **kw)
    return unlink


@unittest.skipUnless(hasattr(os, 'link'), 'no hard links')
class TestRxFinalizeLocked(unittest.TestCase):
    def setUp(self):
        self.base = tempfile.mkdtemp(prefix='ft_lock_')
        self.dl = os.path.join(self.base, 'dl')
        os.makedirs(self.dl)
        self.cfg = normalize_ft_cfg(dict(rx_dir=self.dl, rx_policy='always', rx_min_free_mb=0))
        self.addCleanup(shutil.rmtree, self.base, True)

    def test_locked_part_gives_the_file_once(self):
        f = RxFile(self.cfg, 'a.bin', len(DATA))
        self.assertEqual(f.open(), '')
        self.assertTrue(f.write(DATA))
        with mock.patch.object(guard.os, 'unlink', locked(guard.PART_EXT)), \
                self.assertLogs('PoPT', level='WARNING') as cm:
            final = f.finalize()
        self.assertEqual(final, os.path.join(os.path.realpath(self.dl), 'a.bin'))
        names = sorted(os.listdir(self.dl))
        self.assertEqual(names, ['a.bin', 'a.bin' + guard.PART_EXT], 'one name for the file, no a_1.bin ...')
        with open(final, 'rb') as fh:
            self.assertEqual(fh.read(), DATA)
        self.assertTrue(any('stays' in line for line in cm.output))


@unittest.skipUnless(hasattr(os, 'link'), 'no hard links')
class TestUploadMoveLocked(unittest.TestCase):
    def setUp(self):
        self.base = tempfile.mkdtemp(prefix='ft_lock_up_')
        self.addCleanup(shutil.rmtree, self.base, True)
        self.src = os.path.join(self.base, 'src.bin')
        with open(self.src, 'wb') as fh:
            fh.write(DATA)

    def test_locked_source_counts_as_moved(self):
        dst = os.path.join(self.base, 'dst.bin')
        with mock.patch.object(share_upload.os, 'unlink', locked('src.bin')), \
                self.assertLogs('PoPT', level='WARNING'):
            self.assertTrue(share_upload._move_no_replace(self.src, dst))
        with open(dst, 'rb') as fh:
            self.assertEqual(fh.read(), DATA)

    def test_existing_target_still_refused(self):
        dst = os.path.join(self.base, 'dst.bin')
        with open(dst, 'wb') as fh:
            fh.write(b'old')
        self.assertFalse(share_upload._move_no_replace(self.src, dst))
        with open(dst, 'rb') as fh:
            self.assertEqual(fh.read(), b'old')

    def test_normal_move(self):
        dst = os.path.join(self.base, 'dst.bin')
        self.assertTrue(share_upload._move_no_replace(self.src, dst))
        self.assertFalse(os.path.exists(self.src))


if __name__ == '__main__':
    unittest.main()
