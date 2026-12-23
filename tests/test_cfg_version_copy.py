import cli  # noqa: F401  (import order: avoids circular imports)
"""
R43 (KOORDINATION, after the import/export bug hunt): when another PoPT version wrote popt_cfg.popt, it is copied to
popt_cfg.popt.bak-<that version> before this version saves; at most 3 copies stay. Only a copy, no restore.
"""
import os
import pickle
import stat
import time
import unittest
from unittest import mock

from cfg import popt_config as PC
from cfg.constant import CFG_data_path, CFG_MAIN_data_file, VER
from cfg.popt_config import Main_CFG
from cfg_tmpdir import TmpDataDirMixin

MAIN = CFG_data_path + CFG_MAIN_data_file


def write_main(config: dict):
    with open(MAIN, 'wb') as f:
        pickle.dump(config, f, 2)
    os.chmod(MAIN, 0o600)


def copies():
    return sorted(name for name in os.listdir(CFG_data_path) if name.startswith(CFG_MAIN_data_file + '.bak-'))


class VersionCopyTest(TmpDataDirMixin, unittest.TestCase):

    def test_first_start_makes_no_copy(self):
        cfg = Main_CFG()
        self.assertEqual(copies(), [])
        cfg.save_MAIN_CFG_to_file()
        with open(MAIN, 'rb') as f:
            self.assertEqual(pickle.load(f)[PC.VERSION_KEY], VER)

    def test_same_version_makes_no_copy(self):
        Main_CFG().save_MAIN_CFG_to_file()
        Main_CFG().save_MAIN_CFG_to_file()
        self.assertEqual(copies(), [])

    def test_older_version_copied_before_the_first_save(self):
        Main_CFG().save_MAIN_CFG_to_file()
        with open(MAIN, 'rb') as f:
            config = pickle.load(f)
        config[PC.VERSION_KEY] = '2.127.11'
        config['zz_marker'] = 'old state'
        write_main(config)
        with open(MAIN, 'rb') as f:
            before = f.read()
        cfg = Main_CFG()
        self.assertEqual(copies(), [CFG_MAIN_data_file + '.bak-2.127.11'])
        with open(MAIN + '.bak-2.127.11', 'rb') as f:
            self.assertEqual(f.read(), before)
        self.assertEqual(stat.S_IMODE(os.stat(MAIN + '.bak-2.127.11').st_mode), 0o600)
        cfg.save_MAIN_CFG_to_file()
        Main_CFG()
        self.assertEqual(len(copies()), 1)          # the new version wrote its own mark: no second copy

    def test_file_without_version_is_old(self):
        # written before R43 or by a PoPT that dropped the key
        Main_CFG().save_MAIN_CFG_to_file()
        with open(MAIN, 'rb') as f:
            config = pickle.load(f)
        del config[PC.VERSION_KEY]
        write_main(config)
        Main_CFG()
        self.assertEqual(copies(), [CFG_MAIN_data_file + '.bak-old'])

    def test_at_most_three_copies_newest_kept(self):
        Main_CFG().save_MAIN_CFG_to_file()
        with open(MAIN, 'rb') as f:
            config = pickle.load(f)
        for n, version in enumerate(('2.1', '2.2', '2.3', '2.4', '2.5')):
            config[PC.VERSION_KEY] = version
            write_main(config)
            Main_CFG()
            stamp = time.time() - 100 + n
            os.utime(MAIN + '.bak-' + version, (stamp, stamp))
        self.assertEqual(copies(), [CFG_MAIN_data_file + '.bak-' + v for v in ('2.3', '2.4', '2.5')])

    def test_strange_version_text_is_a_safe_name(self):
        Main_CFG().save_MAIN_CFG_to_file()
        with open(MAIN, 'rb') as f:
            config = pickle.load(f)
        config[PC.VERSION_KEY] = '../../x y'
        write_main(config)
        Main_CFG()
        self.assertEqual(copies(), [CFG_MAIN_data_file + '.bak-.._.._x_y'])
        self.assertEqual(os.listdir(os.path.dirname(os.path.abspath(CFG_data_path))).count('x y'), 0)

    def test_failed_copy_does_not_stop_the_start(self):
        Main_CFG().save_MAIN_CFG_to_file()
        with open(MAIN, 'rb') as f:
            config = pickle.load(f)
        config[PC.VERSION_KEY] = '2.1'
        write_main(config)
        with mock.patch.object(PC.shutil, 'copy2', side_effect=OSError('disk full')):
            with self.assertLogs(PC.logger, 'WARNING') as logs:
                cfg = Main_CFG()
        self.assertIn('not made', '\n'.join(logs.output))
        self.assertEqual(cfg.get_CFG_by_key(PC.VERSION_KEY), VER)


if __name__ == '__main__':
    unittest.main()
