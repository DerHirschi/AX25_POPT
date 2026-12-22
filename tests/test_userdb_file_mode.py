"""
B-0481: the user DB file and every copy of it are written owner-only (0600) whatever the umask, and files written
before with a wider mode are tightened at load. POSIX only (Windows keeps its ACLs). Invented calls only.
"""
import os
import stat
import tempfile
import unittest
from unittest import mock

import UserDB.UserDBmain as udbm


def mode(path):
    return stat.S_IMODE(os.stat(path).st_mode)


@unittest.skipIf(os.name == 'nt', 'POSIX file modes')
class FileModeTest(unittest.TestCase):

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(__import__('shutil').rmtree, self.tmp)
        self.json = os.path.join(self.tmp, 'UserDB.json')
        for name, value in (('CFG_user_db_json', self.json), ('CFG_user_db_json_bak', self.json + '.bak'),
                            ('CFG_user_db', os.path.join(self.tmp, 'UserDB.popt'))):
            patcher = mock.patch.object(udbm, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        old = os.umask(0o002)                                   # the setup of the finding
        self.addCleanup(os.umask, old)

    def _touch(self, path, perm=0o664):
        with open(path, 'w') as f:
            f.write('{}')
        os.chmod(path, perm)

    def test_secure_file_mode(self):
        path = os.path.join(self.tmp, 'x')
        self._touch(path)
        self.assertTrue(udbm.secure_file_mode(path))
        self.assertEqual(mode(path), 0o600)
        self.assertFalse(udbm.secure_file_mode(path))           # already owner only
        os.chmod(path, 0o400)
        self.assertFalse(udbm.secure_file_mode(path))           # stricter stays
        self.assertEqual(mode(path), 0o400)
        self.assertFalse(udbm.secure_file_mode(os.path.join(self.tmp, 'missing')))

    def test_symlink_left_alone(self):
        target = os.path.join(self.tmp, 'elsewhere')
        self._touch(target)
        link = os.path.join(self.tmp, 'UserDB.json.bak')
        os.symlink(target, link)
        self.assertFalse(udbm.secure_file_mode(link))
        self.assertEqual(udbm.secure_userdb_files(), 0)
        self.assertEqual(mode(target), 0o664)                   # the target is not ours to change

    def test_tighten_all_copies_at_load(self):
        names = ['UserDB.json', 'UserDB.json.bak', 'UserDB.json.v1.bak', 'UserDB.json.pre_n54',
                 'UserDB.json.corrupt-20261222-120000', 'UserDB.popt']
        for n in names:
            self._touch(os.path.join(self.tmp, n))
        other = os.path.join(self.tmp, 'popt_other.json')
        self._touch(other)
        with mock.patch.object(udbm.logger, 'warning') as warn:
            self.assertEqual(udbm.secure_userdb_files(), len(names))
        self.assertEqual(warn.call_count, 1)
        for n in names:
            self.assertEqual(mode(os.path.join(self.tmp, n)), 0o600, n)
        self.assertEqual(mode(other), 0o664)                    # not ours
        self.assertEqual(udbm.secure_userdb_files(), 0)

    def test_load_tightens(self):
        self._touch(self.json)
        with mock.patch.object(udbm.logger, 'warning') as warn:
            udbm.UserDB._load_db_file(udbm.UserDB.__new__(udbm.UserDB))
        self.assertEqual(mode(self.json), 0o600)
        self.assertIn('0600', warn.call_args[0][0])

    def test_save_and_backup_owner_only(self):
        udbm.UserDB._write_backup(b'{}')
        self.assertEqual(mode(self.json + '.bak'), 0o600)
        db = udbm.UserDB.__new__(udbm.UserDB)
        db.__dict__.update(db={}, _lock=__import__('threading').RLock(), _save_lock=__import__('threading').Lock(),
                           _save_blocked=False)
        self._touch(self.json, 0o664)
        with mock.patch.object(udbm, 'secure_userdb_files'):
            db.save_data()
        self.assertEqual(mode(self.json), 0o600)

    def test_broken_file_copy_owner_only(self):
        self._touch(self.json)
        target = udbm.UserDB._keep_broken_file()
        self.assertTrue(target)
        self.assertEqual(mode(target), 0o600)


if __name__ == '__main__':
    unittest.main()
