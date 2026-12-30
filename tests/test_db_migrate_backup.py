"""
Backup before a schema migration (A10, KOORDINATION>DB-40, sql_db/db_migrate_backup.py): only when a migration
changes something, once per run, a fresh backup is reused (no second write burst), no space -> no migration.
Invented data only.
"""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import os
import shutil
import sqlite3
import tempfile
import time
import unittest
from collections import namedtuple
from datetime import datetime
from unittest import mock

from sql_db import db_maint
from sql_db.db_migrate_backup import KIND, fresh_backup, migration_backup
from test_db_maint_all_groups import open_db
from test_db_statistic import minute
from test_db_statistic_tx import OLD_HOUR_DDL, cols
from tests.log_assert import assert_no_logs

Usage = namedtuple('Usage', 'total used free')
FULL = Usage(10, 10, 0)
NOW = datetime(2026, 12, 29, 20, 0, 0)


def make_file(path, rows=50):
    conn = sqlite3.connect(path)
    conn.execute("CREATE TABLE t (id INTEGER PRIMARY KEY, v TEXT);")
    conn.executemany("INSERT INTO t (v) VALUES (?);", [('x' * 100,)] * rows)
    conn.commit()
    conn.close()


def age(path, seconds):
    t = time.time() - seconds
    os.utime(path, (t, t))


class Case(unittest.TestCase):

    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix='popt_premig_')
        self.path = os.path.join(self.dir, 'popt_db')
        self.bak = os.path.join(self.dir, 'backup')
        os.makedirs(self.bak)

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def backups(self, kind=KIND):
        return db_maint.list_backups(self.bak, kind)


class TestMigrationBackup(Case):

    def test_first_makes_one_then_reused(self):
        make_file(self.path)
        age(self.path, 60)
        res = migration_backup(self.path, self.bak, now=NOW, pause=0)
        self.assertTrue(res.ok)
        self.assertFalse(res.details['reused'])
        self.assertEqual(len(self.backups()), 1)
        self.assertTrue(os.path.basename(res.file).startswith(f'popt_db_{KIND}_'))
        again = migration_backup(self.path, self.bak, now=NOW, pause=0)
        self.assertTrue(again.details['reused'])                    # unchanged DB: nothing written
        self.assertEqual(again.file, res.file)
        self.assertEqual(len(self.backups()), 1)

    def test_changed_db_gets_a_new_backup(self):
        make_file(self.path)
        age(self.path, 60)
        first = migration_backup(self.path, self.bak, now=NOW, pause=0)
        age(first.file, 30)                                          # backup older than the next change
        conn = sqlite3.connect(self.path)
        conn.execute("INSERT INTO t (v) VALUES ('y');")
        conn.commit()
        conn.close()
        second = migration_backup(self.path, self.bak, now=NOW.replace(minute=5), pause=0)
        self.assertFalse(second.details['reused'])
        self.assertNotEqual(second.file, first.file)
        self.assertEqual([f for _t, f in self.backups()], [second.file])   # one per day (rotation keep_daily)

    def test_fresh_nightly_backup_is_reused(self):
        make_file(self.path)
        age(self.path, 60)
        nightly = db_maint.backup_online(self.path, self.bak, pause=0, now=NOW)
        self.assertTrue(nightly.ok)
        self.assertEqual(fresh_backup(self.path, self.bak), nightly.file)
        res = migration_backup(self.path, self.bak, now=NOW, pause=0)
        self.assertEqual((res.ok, res.details['reused'], res.file), (True, True, nightly.file))
        self.assertEqual(self.backups(), [])                         # no premig copy written

    def test_no_space_no_backup(self):
        make_file(self.path)
        with mock.patch.object(db_maint.shutil, 'disk_usage', return_value=Usage(10, 10, 0)):
            res = migration_backup(self.path, self.bak, now=NOW, pause=0)
        self.assertFalse(res.ok)
        self.assertEqual(res.reason, 'no_space')
        self.assertEqual(os.listdir(self.bak), [])

    def test_no_file_needs_nothing(self):
        res = migration_backup(self.path, self.bak, now=NOW)
        self.assertTrue(res.ok)
        self.assertEqual(os.listdir(self.bak), [])

    def test_premig_rotation_keeps_nightly(self):
        make_file(self.path)
        nightly = db_maint.backup_online(self.path, self.bak, pause=0, now=datetime(2026, 12, 1, 3, 0))
        for day in (10, 11, 12):
            age(self.path, 0)
            for _ts, f in self.backups() + self.backups(''):
                age(f, 120)
            self.assertTrue(migration_backup(self.path, self.bak, now=datetime(2026, 12, day, 9, 0), pause=0).ok)
        self.assertEqual(len(self.backups()), 2)                    # premig: KEEP
        self.assertTrue(os.path.isfile(nightly.file))


class TestMigrationHook(Case):
    """ stat_migrate_columns as a real migration on a SQLite file. """

    def open(self):
        db = open_db(self.path)
        db.db.path = self.path
        db.migration_backup_dir = self.bak
        return db

    def old_state(self):
        db = self.open()                    # opening migrates: build the old state afterwards
        for table in ('PortStatHour', 'PortStatDay'):
            db._run(f"DROP TABLE {table};", commit=True)
            db._run(OLD_HOUR_DDL.replace('PortStatHour', table), commit=True)
        return db

    def test_backup_then_migration(self):
        db = self.old_state()
        with mock.patch.object(db_maint, 'backup_online', wraps=db_maint.backup_online) as spy:
            added = db.stat_migrate_columns()
        self.assertEqual(len(added), 4)
        self.assertEqual(spy.call_count, 1)                          # once for all four columns
        self.assertEqual(len(self.backups()), 1)
        copy = sqlite3.connect(self.backups()[0][1])
        try:                                                         # the backup has the old state
            self.assertNotIn('tx_bytes', [r[1] for r in copy.execute("PRAGMA table_info(PortStatHour);")])
        finally:
            copy.close()
        self.assertIn('tx_bytes', cols(db, 'PortStatHour'))

    def test_no_backup_no_migration(self):
        db = self.old_state()
        with mock.patch.object(db_maint.shutil, 'disk_usage', return_value=FULL), \
                self.assertLogs('PoPT', 'ERROR') as logs:
            self.assertEqual(db.stat_migrate_columns(), [])
        self.assertIn('skipped: no backup', logs.output[0])
        self.assertNotIn('tx_bytes', cols(db, 'PortStatHour'))
        db._migration_backup_ok = None                                       # next start, space again
        self.assertEqual(len(db.stat_migrate_columns()), 4)

    def test_one_try_per_run(self):
        db = self.old_state()
        with mock.patch.object(db_maint.shutil, 'disk_usage', return_value=FULL), \
                mock.patch.object(db_maint, 'backup_online', wraps=db_maint.backup_online) as spy, \
                self.assertLogs('PoPT', 'ERROR'):
            self.assertEqual(db.stat_migrate_columns(), [])
            self.assertFalse(db._before_migration('peer_params.modulo'))      # same run: no second copy
        self.assertEqual(spy.call_count, 1)

    def test_bad_backup_dir_never_stops_the_start(self):
        db = self.old_state()
        blocker = os.path.join(self.dir, 'a_file')
        open(blocker, 'w').close()
        db.migration_backup_dir = blocker                                   # a file where the directory should be
        with self.assertLogs('PoPT', 'ERROR') as logs:
            self.assertEqual(db.stat_migrate_columns(), [])
        self.assertIn('skipped: no backup', logs.output[0])
        self.assertNotIn('tx_bytes', cols(db, 'PortStatHour'))

    def test_backup_dir_from_config_is_normalised(self):
        db = self.old_state()
        db.migration_backup_dir = None
        with mock.patch('cfg.popt_config.POPT_CFG.get_CFG_by_key', return_value={'backup_dir': 123}):
            target = db._migration_target()
        self.assertIsInstance(target, str)
        self.assertTrue(target.endswith('backup/db/'))
        with mock.patch('cfg.popt_config.POPT_CFG.get_CFG_by_key', return_value={'backup_dir': self.bak}):
            self.assertEqual(db._migration_target(), self.bak)

    def test_skipped_migration_gives_a_daily_notice(self):
        db = self.old_state()
        sec = mock.Mock()
        with mock.patch('core.security.get_security', return_value=sec), \
                mock.patch.object(db_maint.shutil, 'disk_usage', return_value=FULL), self.assertLogs('PoPT', 'ERROR'):
            db.stat_migrate_columns()
        sec.notice.assert_called_once()
        args, kwargs = sec.notice.call_args
        self.assertEqual(args[:2], ('db', 'migration_skipped'))
        self.assertEqual(kwargs['severity'], 'warn')
        self.assertEqual(kwargs['key'], 'db|migration_skipped|' + time.strftime('%Y-%m-%d'))
        self.assertEqual(kwargs['text_key'], 'db_ntc_migration_skipped')
        self.assertEqual(kwargs['args'], {'reason': 'no_space'})
        self.assertNotIn('text', kwargs)                                     # no path, no raw value

    def test_notice_has_only_the_reason(self):
        db = self.old_state()
        blocker = os.path.join(self.dir, 'secret_dir_name')
        open(blocker, 'w').close()
        db.migration_backup_dir = blocker
        sec = mock.Mock()
        with mock.patch('core.security.get_security', return_value=sec), self.assertLogs('PoPT', 'ERROR') as logs:
            db.stat_migrate_columns()
        self.assertNotIn('secret_dir_name', repr(sec.notice.call_args))
        self.assertTrue(any('secret_dir_name' in line for line in logs.output))   # the details stay in the log

    def test_notice_text_in_all_languages(self):
        from cfg.string_tab import STR_TABLE
        texts = STR_TABLE['db_ntc_migration_skipped']
        self.assertGreaterEqual(len(texts), 11)
        for text in texts:
            self.assertIn('{reason}', text)
            text.format(reason='no_space')

    def test_new_code_runs_without_the_new_columns(self):
        """ KOORDINATION>DB-41: a skipped migration - statistics write, roll up and read without errors; the TX
            minutes wait in PortStatTx and reach the hours after the migration (nothing lost). """
        db = self.old_state()
        with mock.patch.object(db_maint.shutil, 'disk_usage', return_value=FULL), self.assertLogs('PoPT', 'ERROR'):
            self.assertEqual(db.stat_migrate_columns(), [])
        with assert_no_logs(self, 'PoPT', 'ERROR'):
            for t in ('2026-12-01 10:00:00', '2026-12-01 10:30:00'):
                minute(db, t)
                db.stat_tx_add(t, 1, 1000, 10)
            self.assertEqual(db.stat_roll_up('hour', '2026-12-01 00:00:00', '2026-12-02 00:00:00')[1], 2)
            self.assertEqual(db.stat_roll_up('day', '2026-12-01 00:00:00', '2026-12-02 00:00:00')[1], 1)
            self.assertEqual(db.stat_tx_sums('2026-12-01', '2027-01-01'), {1: {'tx_bytes': 2000, 'tx_frames': 20}})
            self.assertEqual([r['tx_bytes'] for r in db.stat_rows('day')], [0])
        db._migration_backup_ok = None                                       # next start, space again
        self.assertEqual(len(db.stat_migrate_columns()), 4)
        minute(db, '2026-12-01 11:00:00')
        db.stat_roll_up('hour', '2026-12-01 00:00:00', '2026-12-02 00:00:00')
        self.assertEqual(db.stat_tx_sums('2026-12-01', '2027-01-01'), {1: {'tx_bytes': 2000, 'tx_frames': 20}})
        self.assertEqual(db._run("SELECT COUNT(*) FROM PortStatTx;")[0][0], 0)

    def test_mysql_never_skips(self):
        db = self.open()
        db.MYSQL = True
        with mock.patch.object(db_maint, 'backup_online') as spy:
            self.assertTrue(db._before_migration('peer_params.modulo'))
        spy.assert_not_called()

    def test_nothing_to_migrate_writes_nothing(self):
        db = self.open()
        with mock.patch.object(db_maint, 'backup_online') as spy:
            self.assertEqual(db.stat_migrate_columns(), [])
        spy.assert_not_called()
        self.assertEqual(os.listdir(self.bak), [])


if __name__ == '__main__':
    unittest.main()
