"""
DEV-FileTransfer F5.5: pack files as one ZIP before sending (ax25_ft/ft_zip.py, FileTransport(zip_paths=...)).
Names inside the archive are file names only, limits are checked before reading, the archive is built in the
load worker and arrives as a normal ZIP that the stdlib (any unzip program) reads.
"""
import io
import os
import shutil
import tempfile
import threading
import unittest
import zipfile
from unittest import mock

from ax25.ax25_ft import ft_zip
from ax25.ax25_ft.ax25FileTransfer import FileTransport
from ft_loopback import FtLoopback, ft_env

TEXT = b'MD1ABC de MD2XYZ\r' * 2000
BLOB = os.urandom(3000)


class _Files(unittest.TestCase):
    def setUp(self):
        self.base = tempfile.mkdtemp(prefix='ft_zip_')
        self.addCleanup(shutil.rmtree, self.base, True)
        self.a = self.write('karte.txt', TEXT)
        os.makedirs(os.path.join(self.base, 'sub'))
        self.b = self.write(os.path.join('sub', 'karte.txt'), BLOB)        # same name, other folder
        self.c = self.write('bild.bin', BLOB)

    def write(self, name, data):
        path = os.path.join(self.base, name)
        with open(path, 'wb') as fh:
            fh.write(data)
        return path


class TestNames(_Files):
    def test_zip_name(self):
        self.assertEqual(ft_zip.zip_name([self.a]), 'karte.zip')
        self.assertEqual(ft_zip.zip_name([self.a, self.c, self.b]), 'karte_3.zip')
        self.assertEqual(ft_zip.zip_name(['/x/../.hidden']), 'hidden.zip')
        self.assertEqual(ft_zip.zip_name(['/x/a b;c|d.txt']), 'a_b_c_d.zip')
        self.assertEqual(ft_zip.zip_name(['/x/' + 'n' * 200 + '.txt']), 'n' * ft_zip.NAME_MAX + '.zip')
        self.assertEqual(ft_zip.zip_name([]), 'files.zip')

    def test_arc_names_without_folders(self):
        self.assertEqual(ft_zip.arc_names([self.a, self.b, self.c]), ['karte.txt', 'karte (2).txt', 'bild.bin'])
        self.assertEqual(ft_zip.arc_names(['C:\\x\\A.TXT', '/y/a.txt']), ['A.TXT', 'a (2).txt'])


class TestPack(_Files):
    def test_archive_is_readable_and_small(self):
        data, error = ft_zip.pack([self.a, self.b, self.c])
        self.assertEqual(error, '')
        with zipfile.ZipFile(io.BytesIO(data)) as zf:
            self.assertIsNone(zf.testzip())
            self.assertEqual(zf.namelist(), ['karte.txt', 'karte (2).txt', 'bild.bin'])
            self.assertEqual(zf.read('karte.txt'), TEXT)
            self.assertEqual(zf.read('karte (2).txt'), BLOB)
            self.assertTrue(all(i.compress_type == zipfile.ZIP_DEFLATED for i in zf.infolist()))
        self.assertLess(len(data), len(TEXT) // 10 + 2 * len(BLOB) + 1024)    # text packs well, random data not

    def test_old_file_date(self):
        os.utime(self.c, (0, 0))                                 # 1970: ZIP knows 1980 on
        data, error = ft_zip.pack([self.c])
        self.assertEqual(error, '')
        with zipfile.ZipFile(io.BytesIO(data)) as zf:
            self.assertEqual(zf.read('bild.bin'), BLOB)

    def test_limits_before_reading(self):
        self.assertEqual(ft_zip.pack([])[1], 'no files')
        self.assertIn('cannot read nope', ft_zip.check([self.a, os.path.join(self.base, 'nope')]))
        self.assertIn('not a file', ft_zip.check([self.base]))
        with mock.patch.object(ft_zip, 'ZIP_MAX_FILES', 2):
            self.assertIn('more than 2 files', ft_zip.check([self.a, self.b, self.c]))
        with mock.patch.object(ft_zip, 'ZIP_MAX_BYTES', len(TEXT)), \
                mock.patch.object(ft_zip.zipfile, 'ZipFile') as zf:
            self.assertIn('MiB together', ft_zip.pack([self.a, self.c])[1])
            zf.assert_not_called()

    def test_links_are_never_followed(self):
        link = os.path.join(self.base, 'link.txt')
        try:
            os.symlink(self.a, link)
        except (OSError, NotImplementedError) as e:
            self.skipTest(f'no symlinks here: {e}')
        self.assertIn('link, not sent', ft_zip.check([self.c, link]))
        self.assertEqual(ft_zip.pack([link]), (b'', 'link, not sent: link.txt'))
        # the file became a link after check(): O_NOFOLLOW refuses it (POSIX)
        if ft_zip._O_NOFOLLOW:
            with mock.patch.object(ft_zip, 'check', return_value=''):
                data, error = ft_zip.pack([link])
            self.assertEqual(data, b'')
            self.assertIn('packing failed', error)

    def test_limit_counts_what_is_read(self):
        with mock.patch.object(ft_zip, 'check', return_value=''), \
                mock.patch.object(ft_zip, 'ZIP_MAX_BYTES', len(TEXT) + 10):
            self.assertEqual(ft_zip.pack([self.a])[1], '')
            self.assertIn('MiB together', ft_zip.pack([self.a, self.c])[1])     # grew after check()

    def test_level_9(self):
        real = zipfile.zlib.compressobj
        levels = []

        def spy(level=-1, *args, **kw):
            levels.append(level)
            return real(level, *args, **kw)

        with mock.patch.object(zipfile.zlib, 'compressobj', side_effect=spy):
            data, _error = ft_zip.pack([self.a])
        self.assertEqual(levels, [9])
        with zipfile.ZipFile(io.BytesIO(data)) as zf:
            self.assertEqual(zf.getinfo('karte.txt').compress_type, zipfile.ZIP_DEFLATED)

    def test_read_error(self):
        with mock.patch.object(ft_zip.os, 'open', side_effect=PermissionError('denied')):
            data, error = ft_zip.pack([self.a])
        self.assertEqual(data, b'')
        self.assertIn('packing failed', error)


class TestSend(_Files):
    def setUp(self):
        super().setUp()
        self.dl = os.path.join(self.base, 'dl')
        os.makedirs(self.dl)

    def make(self, lb, paths, proto):
        return FileTransport(filename=ft_zip.zip_name(paths), protocol=proto, connection=lb.tx, direction='TX',
                             zip_paths=paths)

    def test_packed_in_the_worker(self):
        gate = threading.Event()
        real = ft_zip.pack

        def slow(paths):
            gate.wait(10)
            return real(paths)

        with ft_env(self.dl), mock.patch.object(ft_zip, 'pack', side_effect=slow):
            lb = FtLoopback(pac_len=64)
            ft = self.make(lb, [self.a, self.c], 'Yapp')       # returns although packing blocks
            self.assertFalse(ft.is_loaded)
            self.assertEqual(ft.raw_data_len, len(TEXT) + len(BLOB))   # first guess: the file sizes
            self.assertEqual(ft.param_filename, 'karte_2.zip')
            gate.set()
            self.assertTrue(ft.wait_loaded(10))
        self.assertFalse(ft.e)
        self.assertLess(ft.raw_data_len, len(TEXT) + len(BLOB))
        self.assertGreater(ft.file_mtime_now(), 0)               # set when packed, never a stat of the name

    def test_name_is_never_a_path_here(self):
        lb = FtLoopback(pac_len=64)
        with mock.patch('os.path.getmtime', side_effect=AssertionError('stat of the ZIP name')):
            ft = self.make(lb, [self.a], 'AutoBin')
            self.assertTrue(ft.wait_loaded(10))
            self.assertGreater(ft.file_mtime_now(), 0)
            ft.file_dos_date()

    def test_arrives_as_zip(self):
        for proto, name in (('Yapp', 'karte_3.zip'), ('AutoBin', 'KARTE_3.ZIP'), ('DIDADIT', 'karte_3.zip')):
            with ft_env(self.dl):
                lb = FtLoopback(pac_len=64)
                ft = self.make(lb, [self.a, self.b, self.c], proto)
                self.assertTrue(ft.wait_loaded(10), proto)
                ft.ft_init()
                lb.tx.ft_queue.append(ft)
                self.assertTrue(lb.run(20000), proto)
            path = os.path.join(self.dl, name)
            self.assertTrue(os.path.exists(path), (proto, os.listdir(self.dl)))
            with zipfile.ZipFile(path) as zf:
                self.assertEqual(zf.read('karte.txt'), TEXT, proto)
                self.assertEqual(zf.read('bild.bin'), BLOB, proto)
            os.remove(path)

    def test_limit_ends_without_sending(self):
        lb = FtLoopback(pac_len=64)
        with mock.patch.object(ft_zip, 'ZIP_MAX_FILES', 1):
            ft = self.make(lb, [self.a, self.c], 'Yapp')
        self.assertTrue(ft.is_loaded)
        self.assertTrue(ft.e)
        self.assertEqual(ft.raw_data, b'')


if __name__ == '__main__':
    unittest.main()
