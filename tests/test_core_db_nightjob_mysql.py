"""
DEV-Core S7d (DB>CORE-10, R42): the night job backs up and checks MySQL with DEV-DB's mysql_export/mysql_check
(own second connection, MaintResult, never throws) under the same switches as SQLite; and truncates the
SQLite WAL once a night after the other jobs (wal_checkpoint('TRUNCATE'), when the DB layer has it).
"""
import os
import sys
import tempfile
import types
import unittest
from datetime import datetime
from unittest import mock

from core import db_nightjob as nj

SUNDAY_0331 = datetime(2026, 12, 20, 3, 31)        # 2026-12-20 is a Sunday (weekday 6)


def _res(ok=True, reason='', level=None, action='export'):
    return types.SimpleNamespace(ok=ok, reason=reason, level=level or ('info' if ok else 'warn'),
                                 line=lambda: f"DB {action}: {'ok' if ok else reason}")


class _MysqlDb:
    MYSQL = True

    def __init__(self, export=None, check=None):
        self.exports, self.checks = [], 0
        self._export, self._check = export or _res(), check or _res(action='check_mysql')

    def mysql_export(self, target_dir, now=None, should_stop=None, keep_daily=3, keep_weekly=2, pause=0.0):
        self.exports.append(dict(target_dir=target_dir, now=now, stop=should_stop(), keep_daily=keep_daily,
                                 keep_weekly=keep_weekly))
        return self._export

    def mysql_check(self):
        self.checks += 1
        return self._check


class _WalDb:
    def __init__(self, result=None):
        self.calls = []
        self._result = result or _res(action='wal_checkpoint')

    def wal_checkpoint(self, mode):
        self.calls.append(mode)
        return self._result


class _Clock:
    """ 0 at the job's start, past the start grace afterwards """
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        t, self.t = self.t, nj.STARTUP_GRACE_S + 1
        return t


def _job(cfg, db, mysql=True, now=SUNDAY_0331):
    return nj.DbNightJob(get_cfg=lambda: cfg, is_mysql=mysql, now_fn=lambda: now, clock=_Clock(),
                         run_async=False, get_db=lambda: db, wx_purge=False, conn_purge=False, inv_cutoffs=False)


class TestMysql(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = tmp.name + '/'
        self.cfg = {'backup_on': True, 'check_on': True, 'check_weekday': 6, 'backup_dir': self.dir,
                    'keep_daily': 4, 'keep_weekly': 3, 'conn_hist_keep_days': 0, 'bbs_hold_log_keep_days': 0,
                    'net_inventory_purge_on': False}

    def test_export_and_check_once(self):
        db = _MysqlDb()
        job = _job(self.cfg, db)
        with self.assertLogs(nj.logger, 'INFO') as cm:
            job.task()
            job.task()                                      # same night: nothing again
        self.assertEqual(len(db.exports), 1)
        self.assertEqual(db.exports[0]['target_dir'], self.dir)
        self.assertEqual((db.exports[0]['keep_daily'], db.exports[0]['keep_weekly']), (4, 3))
        self.assertFalse(db.exports[0]['stop'])
        self.assertEqual(db.exports[0]['now'], SUNDAY_0331)
        self.assertEqual(db.checks, 1)
        self.assertEqual(job.get_status()['disabled'], '')
        self.assertEqual(set(job.get_status()['last']), {'backup', 'quick_check'})
        self.assertIn('DB export: ok', '\n'.join(cm.output))

    def test_switches_off(self):
        db = _MysqlDb()
        cfg = dict(self.cfg, backup_on=False, check_on=False)
        _job(cfg, db).task()
        self.assertEqual((db.exports, db.checks), ([], 0))

    def test_check_only_on_its_weekday(self):
        db = _MysqlDb()
        _job(dict(self.cfg, check_weekday=2), db).task()
        self.assertEqual((len(db.exports), db.checks), (1, 0))

    def test_old_db_layer_turns_off_with_reason(self):
        db = types.SimpleNamespace(MYSQL=True)
        job = _job(self.cfg, db)
        with self.assertLogs(nj.logger, 'INFO') as cm:
            job.task()
        self.assertIn('without mysql_export', job.get_status()['disabled'])
        self.assertIn('off - MySQL', cm.output[0])

    def test_warn_result_is_warning_event(self):
        db = _MysqlDb(export=_res(ok=False, reason='not_innodb', level='warn'))
        job = _job(dict(self.cfg, check_on=False), db)
        events = []
        job.add_listener(events.append)
        with self.assertLogs(nj.logger, 'WARNING') as cm:
            job.task()
        self.assertEqual(events[0]['level'], 'warn')
        self.assertEqual(events[0]['reason'], 'not_innodb')
        self.assertIn('not_innodb', cm.output[0])

    def test_alarm_on_failed_check(self):
        db = _MysqlDb(check=_res(ok=False, reason='check_failed', level='alarm', action='check_mysql'))
        job = _job(dict(self.cfg, backup_on=False), db)
        events = []
        job.add_listener(events.append)
        with self.assertLogs(nj.logger, 'ERROR'):
            job.task()
        self.assertEqual((events[0]['action'], events[0]['level']), ('quick_check', 'alarm'))

    def test_export_today_already_there(self):
        """ restart on the same day: the newest export folder counts as today's backup """
        mod = types.ModuleType('sql_db.db_export')
        mod.list_exports = lambda d: [(datetime(2026, 12, 20, 3, 0), d + 'popt_db_export_x')]
        db = _MysqlDb()
        with mock.patch.dict(sys.modules, {'sql_db.db_export': mod}):
            _job(dict(self.cfg, check_on=False), db).task()
        self.assertEqual(db.exports, [])

    def test_real_list_exports_on_empty_dir(self):
        db = _MysqlDb()
        _job(dict(self.cfg, check_on=False), db).task()
        self.assertEqual(len(db.exports), 1)
        self.assertTrue(os.path.isdir(self.dir))

    def test_db_off_no_line_no_event(self):
        state = {'db': _MysqlDb()}
        job = nj.DbNightJob(get_cfg=lambda: dict(self.cfg, check_on=False), is_mysql=True,
                            now_fn=lambda: SUNDAY_0331, clock=_Clock(), run_async=False,
                            get_db=lambda: state['db'], wx_purge=False, conn_purge=False, inv_cutoffs=False)
        self.assertTrue(job._maint_possible())              # adapter made while the DB is there
        state['db'] = None                                  # then switched off
        job.task()
        self.assertEqual(job.get_status()['last'], {})

    def test_no_wal_truncation_on_mysql(self):
        db = _MysqlDb()
        db.wal_checkpoint = mock.Mock()
        _job(self.cfg, db).task()
        db.wal_checkpoint.assert_not_called()


class TestWalTruncate(unittest.TestCase):
    CFG = {'backup_on': False, 'check_on': False, 'conn_hist_keep_days': 0, 'bbs_hold_log_keep_days': 0,
           'net_inventory_purge_on': False}

    def test_once_a_night(self):
        db = _WalDb()
        job = _job(self.CFG, db, mysql=False)
        with self.assertLogs(nj.logger, 'INFO'):
            job.task()
        job.task()
        self.assertEqual(db.calls, ['TRUNCATE'])
        self.assertEqual(job.get_status()['last']['wal_checkpoint']['level'], 'info')

    def test_after_backup_and_check(self):
        order = []

        class _Jobs:
            def last_backup_date(self, cfg):
                return None

            def backup(self, cfg, now, should_stop):
                order.append('backup')
                return _res()

            def check(self, cfg):
                order.append('check')
                return _res(action='quick_check')
        db = _WalDb()
        db.wal_checkpoint = lambda mode: order.append('wal') or _res(action='wal')
        job = nj.DbNightJob(get_cfg=lambda: dict(self.CFG, backup_on=True, check_on=True, check_weekday=6),
                            jobs=_Jobs(), now_fn=lambda: SUNDAY_0331, clock=_Clock(),
                            run_async=False, get_db=lambda: db, wx_purge=False, conn_purge=False, inv_cutoffs=False)
        with self.assertLogs(nj.logger, 'INFO'):
            job.task()
        self.assertEqual(order, ['backup', 'check', 'wal'])

    def test_older_db_layer_nothing(self):
        job = _job(self.CFG, object(), mysql=False)
        job.task()
        self.assertEqual(job.get_status()['last'], {})

    def test_outside_window_nothing(self):
        db = _WalDb()
        _job(self.CFG, db, mysql=False, now=datetime(2026, 12, 20, 12, 0)).task()
        self.assertEqual(db.calls, [])

    def test_stop_requested(self):
        db = _WalDb()
        job = _job(self.CFG, db, mysql=False)
        job.request_stop()
        job.task()
        self.assertEqual(db.calls, [])


if __name__ == '__main__':
    unittest.main()
