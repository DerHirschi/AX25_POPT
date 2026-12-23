"""
B-0481: files of the security system hold IP addresses and the ban history - owner only (0600, directory 0700),
whatever the umask; older files are corrected at the start, symlinks are never followed. POSIX only.
IPs from RFC 5737.
"""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import os
import shutil
import stat
import tempfile
import unittest

from core.security import store
from core.security.f2b_log import F2BLog
from core.security.store import SecurityStore, make_private_dir, secure_dir, write_json_atomic

POSIX = os.name != 'nt'


def mode(path: str) -> int:
    return stat.S_IMODE(os.lstat(path).st_mode)


@unittest.skipUnless(POSIX, 'file modes are POSIX')
class TestFileModes(unittest.TestCase):
    def setUp(self):
        self.old_umask = os.umask(0o002)                     # as in the finding: 664 / 775 without the fix
        self.base = tempfile.mkdtemp(prefix='popt_sec_modes_')
        self.dir = os.path.join(self.base, 'security')

    def tearDown(self):
        os.umask(self.old_umask)
        shutil.rmtree(self.base, ignore_errors=True)

    def test_new_files_are_private(self):
        st = SecurityStore(self.dir)
        self.assertTrue(st.save_bans({'203.0.113.7': {'until': 1}}))
        self.assertEqual(mode(self.dir), 0o700)
        self.assertEqual(mode(st.bans_file), 0o600)
        st._flush({'events_2026-12.jsonl': ['{"ip":"203.0.113.7"}']})
        self.assertEqual(mode(os.path.join(self.dir, 'events_2026-12.jsonl')), 0o600)
        path = os.path.join(self.dir, 'notices.json')
        write_json_atomic(path, {})
        self.assertEqual(mode(path), 0o600)

    def test_old_tmp_with_wide_mode_is_tightened(self):
        make_private_dir(self.dir)
        path = os.path.join(self.dir, 'bans.json')
        with open(path + '.tmp', 'w') as file:
            file.write('x')
        os.chmod(path + '.tmp', 0o664)
        write_json_atomic(path, {})
        self.assertEqual(mode(path), 0o600)

    def test_append_to_old_wide_file_keeps_content(self):
        os.makedirs(self.dir)
        path = os.path.join(self.dir, 'audit_2026-12.jsonl')
        with open(path, 'w') as file:
            file.write('old\n')
        os.chmod(path, 0o664)
        self.assertEqual(secure_dir(self.dir), 2)            # directory + file
        SecurityStore(self.dir)._flush({'audit_2026-12.jsonl': ['new']})
        with open(path) as file:
            self.assertEqual(file.read(), 'old\nnew\n')
        self.assertEqual((mode(self.dir), mode(path)), (0o700, 0o600))
        self.assertEqual(secure_dir(self.dir), 0)            # nothing left to do, stricter modes stay

    def test_secure_dir_never_follows_symlinks(self):
        os.makedirs(self.dir)
        outside = os.path.join(self.base, 'outside.txt')
        with open(outside, 'w') as file:
            file.write('x')
        os.chmod(outside, 0o644)
        os.symlink(outside, os.path.join(self.dir, 'link.json'))
        secure_dir(self.dir)
        self.assertEqual(mode(outside), 0o644)
        with self.assertRaises(OSError):                     # no write through a planted symlink either
            store._open_private(os.path.join(self.dir, 'link.json'), os.O_WRONLY | os.O_APPEND)

    def test_secure_dir_missing_or_broken_never_raises(self):
        self.assertEqual(secure_dir(os.path.join(self.base, 'nope')), 0)
        self.assertEqual(secure_dir(''), 0)

    def test_f2b_log_private_also_old_rotations(self):
        os.makedirs(self.dir)
        path = os.path.join(self.dir, 'security.log')
        with open(path + '.1', 'w') as file:
            file.write('old\n')
        os.chmod(path + '.1', 0o664)
        log = F2BLog(path)
        log.set_enabled(True)
        try:
            log.fail('203.0.113.7', 'axip', 'crc_error', 3)
            self.assertEqual((mode(path), mode(path + '.1')), (0o600, 0o600))
        finally:
            log.set_enabled(False)


if __name__ == '__main__':
    unittest.main()
