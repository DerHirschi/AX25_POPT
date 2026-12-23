"""
Disk hunt F (CORE>SECURITY-16): the data folder is renamed or removed while PoPT runs. The security system must
not create it again - else bans, call bans, notices, the remote lock and the audit land in a new, half data
folder, and after renaming back the user finds two half states. Saving fails (logged), nothing is created.
The remote lock still applies in memory (fail closed). IPs from RFC 5737, calls MD<n>xxx.
"""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import os
import shutil
import tempfile
import unittest

from cfg import log_helpers
from core.security import remote_lock as rl
from core.security.audit_file import audit_offline
from core.security.store import SecurityStore, make_private_dir


class DataDirGone(unittest.TestCase):
    def setUp(self):
        log_helpers._THROTTLE.reset()             # the error logs are throttled per key
        self.addCleanup(log_helpers._THROTTLE.reset)
        self.base = tempfile.mkdtemp(prefix='popt_sec_gone_')
        self.addCleanup(shutil.rmtree, self.base, True)
        self.data = os.path.join(self.base, 'data')
        self.sec = os.path.join(self.data, 'security')
        os.makedirs(self.sec)
        os.rename(self.data, os.path.join(self.base, 'data.moved'))    # the data folder vanishes while running

    def assert_not_recreated(self):
        self.assertFalse(os.path.exists(self.data), 'the data folder was created again')

    def test_make_private_dir_never_creates_the_parent(self):
        with self.assertRaises(FileNotFoundError):
            make_private_dir(self.sec)
        self.assert_not_recreated()

    def test_make_private_dir_creates_the_last_level(self):
        os.mkdir(self.data)
        make_private_dir(self.sec)
        make_private_dir(self.sec)                  # existing: no error
        self.assertTrue(os.path.isdir(self.sec))

    def test_bans_not_saved_and_logged(self):
        store = SecurityStore(self.sec)
        with self.assertLogs('', 'ERROR') as logs:
            self.assertFalse(store.save_bans({'203.0.113.7': {'until': 1}}))
        self.assertIn('missing', '\n'.join(logs.output))
        self.assert_not_recreated()

    def test_archive_flush_not_written(self):
        store = SecurityStore(self.sec)
        with self.assertLogs('', 'ERROR'):
            store._flush({'events_2026-12.jsonl': ['{"ip":"198.51.100.4"}']})
        self.assertEqual(store.written, 0)
        self.assert_not_recreated()

    def test_audit_offline_false(self):
        with self.assertLogs('', 'ERROR'):
            self.assertFalse(audit_offline('console', 'set_level', 'MD1ABC', path=self.sec))
        self.assert_not_recreated()

    def test_remote_lock_applies_but_not_saved(self):
        old = rl._path
        rl.set_path(os.path.join(self.sec, rl.FILE_NAME))
        self.addCleanup(rl.set_path, old)
        with self.assertLogs(rl.logger, 'WARNING'):
            self.assertFalse(rl.set_remote_locked(True, by='gui'))
        self.assertTrue(rl.is_remote_locked())     # fail closed: the lock holds in memory
        with self.assertLogs(rl.logger, 'INFO'):
            rl.set_remote_locked(False, by='gui')
        self.assert_not_recreated()


if __name__ == '__main__':
    unittest.main()
