"""SECURITY>KOORDINATION-838 KANN 2 (KOORDINATION>CORE-239): db_maint_cfg.backup_dir must be absolute (schema). A
relative one would be resolved against the working directory; the night job's merged_cfg (one source:
db_nightjob.backup_dir_of, also for the backup before a migration) now gives '' (= data/backup/db/) with a warning,
like cfg/db_cfg.normalize_db_maint_cfg. Counter-check: merged_cfg without backup_dir_of keeps 'rel/dir' - red.
"""
import os
import tempfile
import unittest
from unittest import mock

import cli  # noqa: F401  (import order)
from cfg.db_cfg import normalize_db_maint_cfg
from core import db_nightjob
from core.db_nightjob import backup_dir_of, merged_cfg


class BackupDir(unittest.TestCase):
    def test_rules(self):
        absolute = os.path.join(tempfile.gettempdir(), 'popt_bk')
        self.assertEqual(backup_dir_of(' %s ' % absolute), absolute)
        for value in ('', '   ', None, 123, ['x']):
            self.assertEqual(backup_dir_of(value), '', value)
        with mock.patch.object(db_nightjob, 'log_throttled') as log:
            self.assertEqual(backup_dir_of('rel/dir'), '')
        self.assertIn('no absolute path', log.call_args[0][3])
        self.assertNotIn('rel/dir', log.call_args[0][3])

    def test_merged_cfg_and_db_cfg_agree(self):
        with mock.patch.object(db_nightjob, 'log_throttled'):
            for value in ('rel/dir', './x', '../up', 123, '', os.path.join(tempfile.gettempdir(), 'a')):
                got = merged_cfg({'backup_dir': value})['backup_dir']
                self.assertEqual(got, normalize_db_maint_cfg({'backup_dir': value})['backup_dir'], value)

    def test_job_uses_the_default_folder(self):
        jobs = db_nightjob._DefaultJobs.__new__(db_nightjob._DefaultJobs)
        jobs._data_path = os.path.join(tempfile.gettempdir(), 'data') + os.sep
        with mock.patch.object(db_nightjob, 'log_throttled'):
            got = jobs.backup_dir(merged_cfg({'backup_dir': 'rel'}))
        self.assertEqual(got, jobs._data_path + 'backup/db/')


if __name__ == '__main__':
    unittest.main()
