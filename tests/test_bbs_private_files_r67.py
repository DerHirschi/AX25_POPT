""" R67 BBS hunt (KOORDINATION go): files that may hold private mail are owner only, whatever the umask """
import os
import shutil
import stat
import tempfile
import unittest
from unittest import mock

from bbs import bbs_mail_import as imp
from bbs import bbs_private_files as pf
from bbs import bbs_rx_error_store as rx


def mode(path):
    return stat.S_IMODE(os.stat(path).st_mode)


@unittest.skipIf(os.name == 'nt', 'file modes are POSIX only')
class TestPrivateFiles(unittest.TestCase):
    def setUp(self):
        self.old_umask = os.umask(0o022)
        self.tmp = tempfile.mkdtemp()
        os.chmod(self.tmp, 0o755)
        pf._DIRS_DONE.clear()

    def tearDown(self):
        os.umask(self.old_umask)
        shutil.rmtree(self.tmp, ignore_errors=True)
        pf._DIRS_DONE.clear()

    def test_open_new_0600_and_exclusive(self):
        path = os.path.join(self.tmp, 'a')
        with pf.open_new(path) as out:
            out.write(b'x')
        self.assertEqual(mode(path), 0o600)
        with self.assertRaises(FileExistsError):
            pf.open_new(path)

    def test_private_dir_0700_once(self):
        self.assertTrue(pf.private_dir(self.tmp))
        self.assertEqual(mode(self.tmp), 0o700)
        os.chmod(self.tmp, 0o755)
        self.assertTrue(pf.private_dir(self.tmp))       # once per run: the sysop may widen it again
        self.assertEqual(mode(self.tmp), 0o755)

    def test_errors_logged_not_raised(self):
        with self.assertLogs('BBS', 'WARNING'):
            self.assertFalse(pf.private_file(os.path.join(self.tmp, 'missing')))
        with self.assertLogs('BBS', 'WARNING'):
            self.assertFalse(pf.private_dir(os.path.join(self.tmp, 'missing')))

    def test_windows_skipped(self):
        with mock.patch.object(pf, '_WINDOWS', True), mock.patch('os.chmod', side_effect=AssertionError):
            self.assertTrue(pf.private_file(self.tmp))
            self.assertTrue(pf.private_dir(self.tmp))

    def test_rx_error_raw_text_0600_dir_0700(self):
        folder = os.path.join(self.tmp, 'rx')
        name = rx.save_rx_error(b'geheime PN', 'A1_MD2BBS', 'MD2BBS', 'test', path=folder)
        self.assertTrue(name)
        self.assertEqual(mode(name), 0o600)
        self.assertEqual(mode(folder), 0o700)

    def test_import_failed_and_bad_0600_folder_0700(self):
        import_file = os.path.join(self.tmp, 'import.txt')
        work = import_file + '.work'
        with open(work, 'wb') as f:
            f.write(b'x')
        kept, whole = imp._keep_failed(import_file, work, [b'SP MD5USR\rT\rgeheim\r/EX\r'], 0)
        self.assertFalse(whole)
        self.assertEqual(mode(kept), 0o600)
        with open(work, 'wb') as f:
            f.write(b'x')
        bad = imp._keep_bad(import_file, work, 'format').bad_file
        self.assertEqual(mode(bad), 0o600)

    def test_import_folder_0700(self):
        import_file = os.path.join(self.tmp, 'import.txt')
        imp.take_mail_import(lambda *a, **k: None, import_file=import_file)
        self.assertEqual(mode(self.tmp), 0o700)


if __name__ == '__main__':
    unittest.main()
