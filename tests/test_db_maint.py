"""Tests for sql_db/db_maint.py (data plan S2): info, check, online backup with rotation, offline restore and
vacuum. Every test works on a SQLite file of its own in a temporary directory (invented data)."""
import os
import shutil
import sqlite3
import tempfile
import unittest
from collections import namedtuple
from datetime import datetime, timedelta
from unittest import mock

from sql_db import db_maint
from sql_db.db_maint import (backup_online, check, db_in_use, exclusive_access, list_backups, restore_offline,
                             rotate_backups, storage_info, vacuum_offline, backup_name)

_Usage = namedtuple('_Usage', 'total used free')


def make_db(path, rows=2000):
    conn = sqlite3.connect(path)
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("CREATE TABLE PortStatistic (ID INTEGER PRIMARY KEY, time TEXT, port_id INT, DATA TEXT);")
    conn.execute("CREATE TABLE UserDB (call TEXT PRIMARY KEY, name TEXT);")
    conn.executemany("INSERT INTO PortStatistic (time, port_id, DATA) VALUES (?,?,?)",
                     [('2026-12-20 10:%02d:00' % (n % 60), n % 4, 'x' * 400) for n in range(rows)])
    conn.executemany("INSERT INTO UserDB VALUES (?,?)", [('MD%dABC' % n, 'Op%d' % n) for n in range(10)])
    conn.commit()
    conn.close()


def rows(path, table='PortStatistic'):
    conn = sqlite3.connect(path)
    try:
        return conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
    finally:
        conn.close()


class _Case(unittest.TestCase):

    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix='popt_maint_')
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.path = os.path.join(self.dir, 'popt_db')
        self.bak = os.path.join(self.dir, 'backup')
        make_db(self.path)

    def popt_connection(self):
        """ Like PoPT: open, WAL, idle between writes. """
        conn = sqlite3.connect(self.path, timeout=10, check_same_thread=False)
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("SELECT COUNT(*) FROM UserDB").fetchone()
        self.addCleanup(conn.close)
        return conn


class TestInfoCheck(_Case):

    def test_storage_info(self):
        info = storage_info(self.path)
        self.assertEqual(info['tables'], {'PortStatistic': 2000, 'UserDB': 10})
        self.assertEqual(info['journal_mode'], 'wal')
        self.assertGreater(info['file_mb'] + info['wal_mb'], 0.5)
        self.assertEqual(info['free_pages'], 0)
        self.assertIsNone(storage_info(self.path, count_rows=False)['tables']['UserDB'])
        if info['table_mb'] is not None:
            self.assertIn('PortStatistic', info['table_mb'])

    def test_check_ok_and_missing_file_not_created(self):
        for full in (False, True):
            result = check(self.path, full=full)
            self.assertTrue(result.ok, result)
            self.assertEqual(result.action, 'integrity_check' if full else 'quick_check')
        missing = os.path.join(self.dir, 'nothing')
        self.assertEqual(check(missing).reason, 'not_found')
        self.assertFalse(os.path.exists(missing))
        with self.assertRaises(FileNotFoundError):
            storage_info(missing)
        self.assertFalse(os.path.exists(missing))

    def test_check_finds_damage(self):
        conn = sqlite3.connect(self.path)
        conn.execute("PRAGMA wal_checkpoint(TRUNCATE);")
        page = conn.execute("PRAGMA page_size;").fetchone()[0]
        conn.close()
        with open(self.path, 'r+b') as f:
            f.seek(page * 5)
            f.write(b'\xa5' * page)
        result = check(self.path, full=True)
        self.assertFalse(result.ok)
        self.assertEqual(result.reason, 'check_failed')
        self.assertTrue(result.details['messages'])
        self.assertLessEqual(len(result.details['messages']), db_maint.CHECK_MAX_MESSAGES)


class TestBackup(_Case):

    def test_backup_while_popt_writes(self):
        """ Plan S2: copy == original at its start (no restart by the writer), copy passes integrity_check.
        The wait of the writer is not asserted: on a loaded machine it stalls for seconds without any backup. """
        popt = self.popt_connection()
        writes = []

        def write_between_steps():                  # PoPT writes after every copy step (deterministic)
            popt.execute("INSERT INTO PortStatistic (time, port_id, DATA) VALUES ('2026-12-20 11:00:00', 1, 'w')")
            popt.commit()
            writes.append(1)
            return len(writes) > 1000                   # a copy that restarts endlessly fails, not hangs
        result = backup_online(self.path, self.bak, step_pages=8, pause=0, verify_rows=True,
                               should_stop=write_between_steps)
        self.assertTrue(result.ok, result)
        self.assertTrue(result.file.endswith(db_maint.BACKUP_SUFFIX))
        self.assertTrue(check(result.file, full=True).ok)
        self.assertEqual(rows(result.file), 2000)                   # the state at the start of the copy
        self.assertEqual(rows(self.path), 2000 + len(writes))
        n_pages = sqlite3.connect(self.path).execute("PRAGMA page_count;").fetchone()[0]
        self.assertGreater(len(writes), 10)
        self.assertLess(len(writes), n_pages // 8 + 5)              # no restart: about one write per step
        self.assertEqual(os.listdir(self.bak), [os.path.basename(result.file)])

    def test_pause_after_every_step(self):
        """ Connection.backup(sleep=) only sleeps on BUSY; the pause has to come from the progress callback. """
        n_pages = sqlite3.connect(self.path).execute("PRAGMA page_count;").fetchone()[0]
        with mock.patch.object(db_maint.time, 'sleep') as sleep:
            self.assertTrue(backup_online(self.path, self.bak, step_pages=16, pause=0.25).ok)
        self.assertGreaterEqual(sleep.call_count, n_pages // 16)
        self.assertEqual({c.args for c in sleep.call_args_list}, {(0.25,)})

    def test_should_stop(self):
        """ DEV-Core (CORE>DB-1): PoPT ends - the copy stops after the current step, no .part is left. """
        calls = []

        def stop():
            calls.append(1)
            return len(calls) >= 3
        result = backup_online(self.path, self.bak, step_pages=4, pause=0, should_stop=stop)
        self.assertFalse(result.ok)
        self.assertEqual((result.reason, result.level), ('stopped', 'info'))
        self.assertEqual(len(calls), 3)
        self.assertEqual(os.listdir(self.bak), [])
        self.assertTrue(backup_online(self.path, self.bak, should_stop=lambda: False).ok)

    def test_no_space_starts_nothing(self):
        with mock.patch.object(db_maint.shutil, 'disk_usage', return_value=_Usage(10 ** 9, 10 ** 9, 1000)):
            result = backup_online(self.path, self.bak)
        self.assertFalse(result.ok)
        self.assertEqual(result.reason, 'no_space')
        self.assertEqual(os.listdir(self.bak), [])
        self.assertIn('FAILED (no_space)', result.line())

    def test_failure_leaves_no_file(self):
        with mock.patch.object(db_maint, 'check', return_value=db_maint.MaintResult(False, 'quick_check',
                                                                                    'check_failed')):
            result = backup_online(self.path, self.bak)
        self.assertEqual(result.reason, 'check_failed')
        self.assertEqual(os.listdir(self.bak), [])
        os.makedirs(self.bak, exist_ok=True)
        stale = os.path.join(self.bak, backup_name(datetime(2026, 1, 1)) + db_maint.PART_SUFFIX)
        foreign = os.path.join(self.bak, 'my_notes.part')
        for p in (stale, foreign):
            open(p, 'w').close()
        self.assertTrue(backup_online(self.path, self.bak).ok)
        self.assertFalse(os.path.exists(stale))
        self.assertTrue(os.path.exists(foreign))                     # only our own leftovers are removed

    def test_rotation_daily_and_weekly(self):
        os.makedirs(self.bak)
        start = datetime(2026, 12, 1, 3, 30)                         # Tuesday
        stamps = [start + timedelta(days=d, hours=h) for d in range(20) for h in (0, 5)]
        for ts in stamps:
            open(os.path.join(self.bak, backup_name(ts)), 'w').close()
        for other in ('notes.txt', backup_name(start, 'before_restore')):
            open(os.path.join(self.bak, other), 'w').close()
        removed = rotate_backups(self.bak, keep_daily=3, keep_weekly=2)
        kept = sorted(ts for ts, _ in list_backups(self.bak))
        newest = start + timedelta(days=19, hours=5)                 # Sunday 20.12., ISO week 51
        self.assertEqual(kept, [datetime(2026, 12, 13, 8, 30), newest - timedelta(days=2),
                                newest - timedelta(days=1), newest])
        self.assertEqual(len(removed), len(stamps) - 4)
        self.assertTrue(os.path.exists(os.path.join(self.bak, 'notes.txt')))
        self.assertEqual(len(list_backups(self.bak, 'before_restore')), 1)

    @unittest.skipUnless(os.name == 'posix', 'POSIX rights')
    def test_private_rights(self):
        """ Review R17 D1: backups 0600, a new backup folder 0700 - also with a permissive umask. """
        old = os.umask(0o002)
        try:
            result = backup_online(self.path, self.bak)
        finally:
            os.umask(old)
        self.assertTrue(result.ok)
        self.assertEqual(os.stat(result.file).st_mode & 0o777, 0o600)
        self.assertEqual(os.stat(self.bak).st_mode & 0o777, 0o700)
        own = os.path.join(self.dir, 'own')
        os.makedirs(own)
        os.chmod(own, 0o755)
        self.assertTrue(backup_online(self.path, own).ok)
        self.assertEqual(os.stat(own).st_mode & 0o777, 0o755)        # an existing folder keeps its rights

    def test_rotation_keeps_newest(self):
        """ Review R17 D2: 0 days / 0 weeks never removes the backup just made. """
        result = backup_online(self.path, self.bak, keep_daily=0, keep_weekly=0, now=datetime(2026, 12, 20, 3, 30))
        self.assertTrue(result.ok)
        self.assertEqual(result.details['removed'], [])
        self.assertTrue(os.path.exists(result.file))
        later = backup_online(self.path, self.bak, keep_daily=0, keep_weekly=0, now=datetime(2026, 12, 21, 3, 30))
        self.assertEqual(later.details['removed'], [result.file])
        self.assertEqual([p for _, p in list_backups(self.bak)], [later.file])

    def test_backup_rotates(self):
        os.makedirs(self.bak)
        old = [datetime(2026, 12, 1) + timedelta(days=d) for d in range(5)]
        for ts in old:
            open(os.path.join(self.bak, backup_name(ts)), 'w').close()
        result = backup_online(self.path, self.bak, keep_daily=2, keep_weekly=1, now=datetime(2026, 12, 20, 3, 30))
        self.assertTrue(result.ok)
        self.assertEqual(len(result.details['removed']), 4)
        self.assertEqual([ts.day for ts, _ in list_backups(self.bak)], [20, 5])


class TestOffline(_Case):

    def test_in_use_refused(self):
        self.assertFalse(db_in_use(self.path))
        self.popt_connection()
        self.assertTrue(db_in_use(self.path))
        before = rows(self.path)
        good = backup_online(self.path, self.bak)
        self.assertTrue(good.ok)                                     # online backup is fine meanwhile
        for result in (restore_offline(self.path, good.file, self.bak), vacuum_offline(self.path, force=True)):
            self.assertFalse(result.ok)
            self.assertEqual(result.reason, 'in_use')
        self.assertEqual(rows(self.path), before)
        self.assertEqual(list_backups(self.bak, 'before_restore'), [])

    def test_lock_held_during_operation(self):
        with exclusive_access(self.path):
            other = sqlite3.connect(self.path, timeout=0)
            with self.assertRaises(sqlite3.OperationalError):
                other.execute("SELECT COUNT(*) FROM UserDB").fetchone()
            other.close()
        self.assertFalse(db_in_use(self.path))

    def test_restore(self):
        good = backup_online(self.path, self.bak, now=datetime(2026, 12, 20, 3, 30))
        conn = sqlite3.connect(self.path)
        conn.execute("DELETE FROM PortStatistic WHERE port_id = 1")
        conn.commit()
        conn.close()
        changed = rows(self.path)
        result = restore_offline(self.path, good.file, self.bak, now=datetime(2026, 12, 20, 9, 0))
        self.assertTrue(result.ok, result)
        self.assertEqual(rows(self.path), 2000)
        self.assertTrue(check(self.path, full=True).ok)
        before = result.details['before_restore']
        self.assertEqual(os.path.basename(before), 'popt_db_before_restore_20261220-090000.sqlite')
        self.assertEqual(rows(before), changed)                       # the way back
        self.assertEqual(rotate_backups(self.bak, 0, 0), [])         # newest daily one stays (R17 D2)
        self.assertTrue(os.path.exists(good.file))
        self.assertTrue(os.path.exists(before))                       # rotation never touches it
        if os.name == 'posix':
            self.assertEqual(os.stat(before).st_mode & 0o777, 0o600)

    def test_restore_refuses_bad_source(self):
        bad = os.path.join(self.dir, 'bad.sqlite')
        with open(bad, 'wb') as f:
            f.write(b'not a database' * 500)
        result = restore_offline(self.path, bad, self.bak)
        self.assertFalse(result.ok)
        self.assertEqual(result.reason, 'check_failed')
        self.assertEqual(rows(self.path), 2000)
        self.assertFalse(os.path.exists(self.bak))
        self.assertEqual(restore_offline(self.path, os.path.join(self.dir, 'nothing'), self.bak).reason, 'not_found')

    def test_vacuum(self):
        self.assertEqual(vacuum_offline(self.path).reason, 'not_needed')
        conn = sqlite3.connect(self.path)
        conn.execute("DELETE FROM PortStatistic WHERE port_id <> 0")
        conn.commit()
        conn.execute("PRAGMA wal_checkpoint(TRUNCATE);")
        conn.close()
        size = os.path.getsize(self.path)
        result = vacuum_offline(self.path)
        self.assertTrue(result.ok, result)
        self.assertGreater(result.details['free_ratio'], 0.5)
        self.assertLess(os.path.getsize(self.path), size / 2)
        self.assertEqual(rows(self.path), 500)
        self.assertTrue(check(self.path).ok)
        self.assertTrue(vacuum_offline(self.path, force=True).ok)
        with mock.patch.object(db_maint.shutil, 'disk_usage', return_value=_Usage(10 ** 9, 10 ** 9, 1000)):
            self.assertEqual(vacuum_offline(self.path, force=True).reason, 'no_space')



class TestJob(_Case):
    """ S4: the tasker job of DEV-Core asks due() and calls run() in a worker; times are invented. """
    SUNDAY = datetime(2026, 12, 20, 3, 30)

    def job(self, **kw):
        return db_maint.DbMaintJob(self.path, self.bak, **kw)

    def test_off_by_default_check_weekly(self):
        job = self.job()
        self.assertEqual(job.due(self.SUNDAY - timedelta(minutes=1)), (False, False))
        self.assertEqual(job.due(self.SUNDAY), (False, True))
        self.assertEqual(job.due(self.SUNDAY - timedelta(days=1)), (False, False))     # Saturday
        results = job.run(self.SUNDAY + timedelta(minutes=5))
        self.assertEqual([(r.action, r.ok, r.level) for r in results], [('quick_check', True, 'info')])
        self.assertEqual(job.due(self.SUNDAY + timedelta(minutes=6)), (False, False))  # once a week
        self.assertEqual(job.run(self.SUNDAY + timedelta(minutes=6)), [])
        self.assertFalse(os.path.exists(self.bak))

    def test_backup_once_a_day_in_window(self):
        job = self.job(backup_enabled=True)
        monday = self.SUNDAY + timedelta(days=1)
        self.assertEqual(job.due(monday + timedelta(hours=4)), (False, False))         # window over
        self.assertEqual(job.due(monday), (True, False))
        results = job.run(monday)
        self.assertEqual([(r.action, r.ok) for r in results], [('backup', True)])
        self.assertEqual(job.due(monday + timedelta(minutes=1)), (False, False))
        for day in range(1, 6):
            for r in job.run(monday + timedelta(days=day)):
                self.assertTrue(r.ok, r)
        self.assertEqual([ts.day for ts, _ in list_backups(self.bak)], [26, 25, 24])  # 3 days, all in ISO week 52
        restarted = self.job(backup_enabled=True)                    # newest file: today is done
        self.assertEqual(restarted.due(monday + timedelta(days=5, minutes=30)), (False, False))

    def test_failure_once_not_repeated(self):
        job = self.job(backup_enabled=True)
        with mock.patch.object(db_maint, 'backup_online', side_effect=OSError('disk gone')):
            results = job.run(self.SUNDAY)
        self.assertEqual([(r.action, r.reason, r.level) for r in results],
                         [('backup', 'error', 'warn'), ('quick_check', '', 'info')])
        self.assertIn('disk gone', results[0].line())
        self.assertEqual(job.due(self.SUNDAY + timedelta(minutes=1)), (False, False))

    def test_damage_is_alarm(self):
        with mock.patch.object(db_maint, 'check', return_value=db_maint.MaintResult(False, 'quick_check',
                                                                                    'check_failed')):
            results = self.job().run(self.SUNDAY)
        self.assertEqual(results[0].level, 'alarm')

    def test_no_second_run_meanwhile(self):
        job = self.job(backup_enabled=True)
        with job._running:
            self.assertEqual(job.due(self.SUNDAY), (False, False))
            self.assertEqual(job.run(self.SUNDAY), [])
        self.assertEqual(job.due(self.SUNDAY), (True, True))


if __name__ == '__main__':
    unittest.main()
