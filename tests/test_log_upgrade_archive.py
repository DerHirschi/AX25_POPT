"""Audit R42 U-4 (decision KOORDINATION>LOGS-27): the first start after an upgrade from 2.127.11 deleted the log
book, BBS and admin logs older than 30 days without a copy. cfg/logger_config.prune_logs_at_start now packs them
into data/logs/archiv_<version>.tar.gz (owner-only) first when the version mark is missing or different, notes it
(INFO + monitor line) and prunes as before from then on. Data folder of the upgrade: tests/old_cfg/v2_127_11."""
import os
import pickle
import shutil
import tarfile
import tempfile
import time
import unittest
from unittest import mock

import cfg.logger_config as lc
from fnc.str_fnc import get_strTab

OLD_CFG = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'old_cfg', 'v2_127_11')
DAY = 86400
OLD_LOGS = ('log_book261001.log', 'bbs261001.log', 'admin261001.log', 'popt261001-0800.log', 'popt261001-0800.log.1')


class UpgradeArchiveTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix='popt_upgr_')
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.data = os.path.join(self.tmp, 'data')
        shutil.copytree(OLD_CFG, self.data)                     # a data folder of 2.127.11
        self.logs = os.path.join(self.data, 'logs')
        os.makedirs(self.logs)
        self.now = time.time()
        p = mock.patch.object(lc._st(), 'upgrade_archive', None)
        p.start()
        self.addCleanup(p.stop)

    def put(self, name, age_days, text=None):
        full = os.path.join(self.logs, name)
        with open(full, 'w', encoding='utf-8') as f:
            f.write(text if text is not None else f'content of {name}\n')
        stamp = self.now - age_days * DAY
        os.utime(full, (stamp, stamp))
        return full

    def retention(self):
        """ 2.127.11 has no log_cfg: the default retention (30 days) applies """
        with open(os.path.join(self.data, 'popt_cfg.popt'), 'rb') as f:
            old = pickle.load(f)
        return lc.normalize_logging_cfg(old.get('log_cfg'))['retention_days']

    def start(self, version='2.127.99'):
        with self.assertLogs(lc.logger, 'INFO') as cm:
            lc.logger.info('start')
            deleted = lc.prune_logs_at_start(self.retention(), version=version, path=self.logs, now=self.now)
        return deleted, cm.output

    def test_upgrade_packs_old_logs_before_pruning(self):
        self.assertEqual(self.retention(), 30)
        for name in OLD_LOGS:
            self.put(name, 60)
        recent = self.put('log_book261215.log', 5)
        deleted, out = self.start()
        self.assertEqual(sorted(deleted), sorted(OLD_LOGS))
        archive = os.path.join(self.logs, 'archiv_2.127.99.tar.gz')
        with tarfile.open(archive) as tar:
            self.assertEqual(sorted(tar.getnames()), sorted(OLD_LOGS))
            self.assertEqual(tar.extractfile('log_book261001.log').read(), b'content of log_book261001.log\n')
        if os.name == 'posix':
            self.assertEqual(os.stat(archive).st_mode & 0o777, 0o600)
        self.assertTrue(os.path.exists(recent))
        self.assertEqual(sorted(os.listdir(self.logs)), ['.popt_version', 'archiv_2.127.99.tar.gz',
                                                         'log_book261215.log'])
        with open(os.path.join(self.logs, '.popt_version'), encoding='utf-8') as f:
            self.assertEqual(f.read().strip(), '2.127.99')
        self.assertTrue(any('first start of 2.127.99 (before: unknown): 5 old log files packed into '
                            'archiv_2.127.99.tar.gz' in line for line in out), out)
        self.assertEqual(lc.UPGRADE_ARCHIVE, (5, 'archiv_2.127.99.tar.gz'))
        note = lc.upgrade_archive_note(1)
        self.assertIn('5', note)
        self.assertIn('data/logs/archiv_2.127.99.tar.gz', note)

    def test_next_start_of_the_same_version_prunes_as_before(self):
        self.put('bbs261001.log', 60)
        self.start()
        self.put('bbs261002.log', 60)
        with mock.patch.object(lc._st(), 'upgrade_archive', None):
            deleted, _out = self.start()
            self.assertIsNone(lc.UPGRADE_ARCHIVE)
        self.assertEqual(deleted, ['bbs261002.log'])
        self.assertEqual(sorted(n for n in os.listdir(self.logs) if n.endswith('.tar.gz')),
                         ['archiv_2.127.99.tar.gz'])

    def test_next_version_packs_again_under_its_own_name(self):
        self.put('bbs261001.log', 60)
        self.start('2.127.99')
        self.put('admin261002.log', 60)
        self.start('2.128.0')
        with tarfile.open(os.path.join(self.logs, 'archiv_2.128.0.tar.gz')) as tar:
            self.assertEqual(tar.getnames(), ['admin261002.log'])

    def test_fresh_folder_packs_nothing(self):
        deleted, _out = self.start()
        self.assertEqual(deleted, [])
        self.assertEqual(os.listdir(self.logs), ['.popt_version'])
        self.assertEqual(lc.upgrade_archive_note(1), '')

    def test_packing_fails_nothing_is_deleted(self):
        for name in OLD_LOGS:
            self.put(name, 60)
        with mock.patch.object(lc.tarfile, 'open', side_effect=OSError(28, 'No space left on device')):
            with self.assertLogs(lc.logger, 'WARNING') as cm:
                deleted = lc.prune_logs_at_start(30, version='2.127.99', path=self.logs, now=self.now)
        self.assertEqual(deleted, [])
        self.assertEqual(sorted(os.listdir(self.logs)), sorted(OLD_LOGS))    # no mark, no half archive
        self.assertIn('none deleted', cm.output[0])

    def test_archive_is_written_under_a_part_name_first(self):
        """ CORE>LOGS-14: SIGTERM or power loss while packing must not leave a half archive under the real name """
        for name in OLD_LOGS:
            self.put(name, 60)
        seen = []
        real_replace = os.replace

        def replace(src, dst):
            seen.append((os.path.basename(src), os.path.basename(dst)))
            return real_replace(src, dst)
        with mock.patch.object(lc.os, 'replace', replace):
            self.start()
        self.assertIn(('archiv_2.127.99.tar.gz.part', 'archiv_2.127.99.tar.gz'), seen)

    def test_killed_start_leaves_no_archive_and_the_next_cleans_up(self):
        for name in OLD_LOGS:
            self.put(name, 60)

        class Killed(BaseException):
            pass
        real_add = tarfile.TarFile.add

        def add(tar, name, *args, **kw):
            if name.endswith('admin261001.log'):
                raise Killed()                              # the process ends in the middle of packing
            return real_add(tar, name, *args, **kw)
        with mock.patch.object(tarfile.TarFile, 'add', add), self.assertRaises(Killed):
            lc.prune_logs_at_start(30, version='2.127.99', path=self.logs, now=self.now)
        self.assertFalse(any(n.startswith('archiv_') and n.endswith('.tar.gz') for n in os.listdir(self.logs)))
        with open(os.path.join(self.logs, 'archiv_2.127.99.tar.gz.part'), 'wb') as f:
            f.write(b'half')                                # what a hard kill (no cleanup) leaves behind
        deleted, out = self.start()                         # the next start
        self.assertEqual(sorted(deleted), sorted(OLD_LOGS))
        self.assertNotIn('archiv_2.127.99.tar.gz.part', os.listdir(self.logs))
        with tarfile.open(os.path.join(self.logs, 'archiv_2.127.99.tar.gz')) as tar:
            self.assertEqual(sorted(tar.getnames()), sorted(OLD_LOGS))
        self.assertTrue(any('incomplete archive archiv_2.127.99.tar.gz.part' in line for line in out), out)

    def test_info_before_packing(self):
        self.put('bbs261001.log', 60)
        _deleted, out = self.start()
        first = [i for i, line in enumerate(out) if 'packing 1 old log files' in line]
        done = [i for i, line in enumerate(out) if 'packed into' in line]
        self.assertTrue(first and done and first[0] < done[0], out)

    def test_note_in_every_language(self):
        texts = [get_strTab('cfg_log_upgrade_archived', lang) for lang in range(11)]
        self.assertTrue(all(t and t != 'cfg_log_upgrade_archived' and t.count('{}') == 2 for t in texts), texts)
        self.assertGreater(len(set(texts)), 8)


if __name__ == '__main__':
    unittest.main()
