"""
LOGS>CONFIG-9 (U3 log review): creating missing data directories on the first start is expected, so it logs
INFO 'Directory ... created (was missing)', no WARNING; a failing makedirs still raises.
"""
import cli  # noqa: F401  (test convention: import order like PoPT)
import logging
import os
import tempfile
import unittest
from unittest import mock

from cfg import cfg_fnc


class MissingDirLog(unittest.TestCase):

    def test_info_not_warning(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, 'new_dir')
            with self.assertLogs(cfg_fnc.logger, level='INFO') as logs:
                cfg_fnc._make_missing_dir(path)
            self.assertTrue(os.path.isdir(path))
            self.assertEqual([r.levelno for r in logs.records], [logging.INFO])
            self.assertIn('created (was missing)', logs.output[0])

    def test_failing_makedirs_raises(self):
        with mock.patch.object(cfg_fnc.os, 'makedirs', side_effect=PermissionError('no')):
            with self.assertRaises(PermissionError):
                cfg_fnc._make_missing_dir('/nonexistent/x')

    def test_init_dir_struct_logs_no_warning(self):
        with tempfile.TemporaryDirectory() as tmp:
            paths = dict(CFG_data_path=os.path.join(tmp, 'data/'), CFG_usertxt_path='usertxt/',
                         CFG_ft_downloads=os.path.join(tmp, 'ft/'), CFG_logging_path=os.path.join(tmp, 'logs/'))
            with mock.patch.multiple(cfg_fnc, **paths), self.assertLogs(cfg_fnc.logger, level='INFO') as logs:
                self.assertTrue(cfg_fnc.init_dir_struct())
            self.assertEqual({r.levelno for r in logs.records}, {logging.INFO})
            self.assertEqual(len(logs.records), 4)


if __name__ == '__main__':
    unittest.main()
