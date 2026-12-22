"""DEV-Core S4: nightly DB job - when it runs, once per day/week, errors logged once, safe defaults."""
import types
import unittest
from datetime import datetime, timedelta

from core import db_nightjob as nj


class _Clock:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t


class _Now:
    def __init__(self, dt):
        self.dt = dt

    def __call__(self):
        return self.dt


def _res(ok=True, reason='', action='backup'):
    return types.SimpleNamespace(ok=ok, reason=reason, line=lambda: f"DB {action}: {'ok' if ok else reason}")


class _Jobs:
    def __init__(self, last_backup=None, backup_result=None, check_result=None, raise_backup=False):
        self.last_backup = last_backup
        self.backup_result = backup_result or _res()
        self.check_result = check_result or _res(action='quick_check')
        self.raise_backup = raise_backup
        self.backups = []
        self.checks = 0

    def last_backup_date(self, cfg):
        return self.last_backup

    def backup(self, cfg, now, should_stop):
        self.backups.append((dict(cfg), now, should_stop()))
        if self.raise_backup:
            raise OSError('disk gone')
        return self.backup_result

    def check(self, cfg):
        self.checks += 1
        return self.check_result


# 2026-12-20 is a Sunday (weekday 6)
SUNDAY_0300 = datetime(2026, 12, 20, 3, 0)
SUNDAY_0331 = datetime(2026, 12, 20, 3, 31)


def _job(cfg, jobs, now, mysql=False):
    clock = _Clock()
    job = nj.DbNightJob(get_cfg=lambda: cfg, jobs=jobs, is_mysql=mysql,
                        now_fn=now, clock=clock, run_async=False)
    clock.t = nj.STARTUP_GRACE_S + 1
    return job, clock


class TestDefaults(unittest.TestCase):

    def test_factory_default_safe(self):
        self.assertFalse(nj.DB_MAINT_DEFAULTS['backup_on'])
        self.assertTrue(nj.DB_MAINT_DEFAULTS['check_on'])
        self.assertEqual(nj.merged_cfg(None), nj.DB_MAINT_DEFAULTS)

    def test_merged_cfg_ignores_unknown(self):
        cfg = nj.merged_cfg({'backup_on': True, 'evil': 1})
        self.assertTrue(cfg['backup_on'])
        self.assertNotIn('evil', cfg)

    def test_clamped_values(self):
        # R17 C3: keep 0 would rotate away the new backup; import may hold anything
        cfg = nj.merged_cfg({'keep_daily': 0, 'keep_weekly': -3, 'check_weekday': 9, 'time': 'x',
                             'backup_dir': None, 'backup_on': 1})
        self.assertEqual((cfg['keep_daily'], cfg['keep_weekly']), (1, 1))
        self.assertEqual(cfg['check_weekday'], 6)
        self.assertEqual(cfg['time'], '03:30')
        self.assertEqual(cfg['backup_dir'], '')
        self.assertIs(cfg['backup_on'], True)
        self.assertEqual(nj.merged_cfg({'keep_daily': 'abc'})['keep_daily'], 3)

    def test_parse_hhmm(self):
        self.assertEqual(nj.parse_hhmm('04:05'), (4, 5))
        self.assertEqual(nj.parse_hhmm('25:00'), (3, 30))
        self.assertEqual(nj.parse_hhmm(None), (3, 30))

    def test_default_only_weekly_check(self):
        jobs = _Jobs()
        job, _c = _job(None, jobs, _Now(SUNDAY_0331))
        job.task()
        self.assertEqual(jobs.backups, [])
        self.assertEqual(jobs.checks, 1)


class TestSchedule(unittest.TestCase):

    def test_not_before_time(self):
        jobs = _Jobs()
        job, _c = _job({'backup_on': True}, jobs, _Now(SUNDAY_0300))
        job.task()
        self.assertEqual((jobs.backups, jobs.checks), ([], 0))

    def test_not_in_startup_grace(self):
        jobs = _Jobs()
        job, clock = _job({'backup_on': True}, jobs, _Now(SUNDAY_0331))
        clock.t = 10
        job.task()
        self.assertEqual(jobs.backups, [])

    def test_once_per_day(self):
        jobs = _Jobs()
        now = _Now(SUNDAY_0331)
        job, _c = _job({'backup_on': True, 'check_on': False}, jobs, now)
        for _ in range(5):
            job.task()
        self.assertEqual(len(jobs.backups), 1)
        now.dt = SUNDAY_0331 + timedelta(hours=10)
        job.task()
        self.assertEqual(len(jobs.backups), 1)
        now.dt = SUNDAY_0331 + timedelta(days=1)
        job.task()
        self.assertEqual(len(jobs.backups), 2)

    def test_backup_file_of_today_counts(self):
        # restart on the same day: the newest backup file is from today -> no second copy
        jobs = _Jobs(last_backup=SUNDAY_0331.date())
        job, _c = _job({'backup_on': True, 'check_on': False}, jobs, _Now(SUNDAY_0331))
        job.task()
        self.assertEqual(jobs.backups, [])

    def test_check_only_on_weekday(self):
        jobs = _Jobs()
        now = _Now(SUNDAY_0331 + timedelta(days=1))     # Monday
        job, _c = _job({'check_on': True}, jobs, now)
        job.task()
        self.assertEqual(jobs.checks, 0)
        now.dt = SUNDAY_0331 + timedelta(days=7)        # next Sunday
        job.task()
        job.task()
        self.assertEqual(jobs.checks, 1)

    def test_rotation_values_passed(self):
        jobs = _Jobs()
        job, _c = _job({'backup_on': True, 'keep_daily': 5, 'keep_weekly': 1}, jobs, _Now(SUNDAY_0331))
        job.task()
        cfg, now, stopped = jobs.backups[0]
        self.assertEqual((cfg['keep_daily'], cfg['keep_weekly']), (5, 1))
        self.assertEqual(now, SUNDAY_0331)
        self.assertFalse(stopped)

    def test_no_catch_up_outside_window(self):
        # R17 C2: start in the evening -> nothing during the day, next night in the window
        jobs = _Jobs()
        now = _Now(datetime(2026, 12, 20, 18, 0))
        job, _c = _job({'backup_on': True}, jobs, now)
        job.task()
        now.dt = datetime(2026, 12, 20, 7, 31)          # window 03:30-07:30 is over
        job.task()
        self.assertEqual((jobs.backups, jobs.checks), ([], 0))
        now.dt = datetime(2026, 12, 21, 7, 29)
        job.task()
        self.assertEqual(len(jobs.backups), 1)

    def test_window_past_midnight_counts_for_start_day(self):
        jobs = _Jobs()
        now = _Now(datetime(2026, 12, 20, 22, 30))
        job, _c = _job({'backup_on': True, 'check_on': False, 'time': '22:00'}, jobs, now)
        job.task()
        now.dt = datetime(2026, 12, 21, 1, 30)          # same window, next calendar day
        job.task()
        self.assertEqual(len(jobs.backups), 1)
        now.dt = datetime(2026, 12, 21, 2, 1)           # window over
        job.task()
        now.dt = datetime(2026, 12, 21, 22, 0)
        job.task()
        self.assertEqual(len(jobs.backups), 2)

    def test_check_once_per_iso_week(self):
        jobs = _Jobs()
        now = _Now(SUNDAY_0331)
        job, _c = _job({'check_on': True}, jobs, now)
        job.task()
        now.dt = SUNDAY_0331 + timedelta(hours=2)
        job.task()
        self.assertEqual(jobs.checks, 1)

    def test_mysql_never_runs(self):
        jobs = _Jobs()
        job, _c = _job({'backup_on': True}, jobs, _Now(SUNDAY_0331), mysql=True)
        with self.assertLogs(nj.logger, 'INFO'):
            job.task()
        job.task()
        self.assertEqual((jobs.backups, jobs.checks), ([], 0))
        self.assertTrue(job.get_status()['disabled'])

    def test_stop_requested(self):
        jobs = _Jobs()
        job, _c = _job({'backup_on': True}, jobs, _Now(SUNDAY_0331))
        job.shutdown_step.begin(port_id=None)
        job.task()
        self.assertEqual(jobs.backups, [])

    def test_port_reinit_does_not_stop(self):
        jobs = _Jobs()
        job, _c = _job({'backup_on': True, 'check_on': False}, jobs, _Now(SUNDAY_0331))
        job.shutdown_step.begin(port_id=1)
        self.assertEqual(job.shutdown_step.pending(port_id=1), [])
        job.task()
        self.assertEqual(len(jobs.backups), 1)


class TestResults(unittest.TestCase):

    def test_event_levels(self):
        stopped = _res(False, 'stopped')
        stopped.level = 'info'                           # MaintResult.level wins (one place for the rule)
        self.assertEqual(nj.result_level(stopped), nj.LEVEL_INFO)
        self.assertEqual(nj.result_level(_res()), nj.LEVEL_INFO)
        self.assertEqual(nj.result_level(_res(False, 'no_space')), nj.LEVEL_WARN)
        self.assertEqual(nj.result_level(_res(False, 'check_failed')), nj.LEVEL_ALARM)

    def test_listener_and_status(self):
        jobs = _Jobs(check_result=_res(False, 'check_failed', 'quick_check'))
        job, _c = _job({'backup_on': True}, jobs, _Now(SUNDAY_0331))
        events = []
        job.add_listener(events.append)
        with self.assertLogs(nj.logger, 'INFO') as logs:
            job.task()
        self.assertEqual([e['action'] for e in events], ['backup', 'quick_check'])
        self.assertEqual(events[1]['level'], nj.LEVEL_ALARM)
        self.assertEqual(sum('ERROR' in r for r in logs.output), 1)
        status = job.get_status()
        self.assertFalse(status['running'])
        self.assertFalse(status['last']['quick_check']['ok'])

    def test_exception_one_error_then_throttled(self):
        jobs = _Jobs(raise_backup=True)
        now = _Now(SUNDAY_0331 + timedelta(days=1))
        job, _c = _job({'backup_on': True, 'check_on': False}, jobs, now)
        with self.assertLogs(nj.logger, 'INFO') as logs:
            job.task()
            now.dt += timedelta(days=1)
            job.task()      # next day fails again: throttled, no second ERROR
            nj.logger.info('marker')
        self.assertEqual(len(jobs.backups), 2)
        self.assertEqual(sum('ERROR' in r for r in logs.output), 1)
        self.assertEqual(job.get_status()['last']['backup']['level'], nj.LEVEL_ALARM)

    def test_listener_error_does_not_break(self):
        jobs = _Jobs()
        job, _c = _job({'backup_on': True, 'check_on': False}, jobs, _Now(SUNDAY_0331))

        def bad(_e):
            raise RuntimeError('x')
        job.add_listener(bad)
        with self.assertLogs(nj.logger, 'INFO'):
            job.task()
        self.assertTrue(job.get_status()['last']['backup']['ok'])


class TestAsync(unittest.TestCase):

    def test_worker_thread_and_shutdown_pending(self):
        import threading
        gate = threading.Event()

        class _Slow(_Jobs):
            def backup(self, cfg, now, should_stop):
                gate.wait(10)
                return _res()
        jobs = _Slow()
        clock = _Clock()
        job = nj.DbNightJob(get_cfg=lambda: {'backup_on': True, 'check_on': False}, jobs=jobs,
                            now_fn=_Now(SUNDAY_0331), clock=clock)
        clock.t = nj.STARTUP_GRACE_S + 1
        job.task()
        self.assertTrue(job.is_running())
        self.assertEqual(job.shutdown_step.pending(port_id=None), ['DB-Backup'])
        job.task()                              # still running: no second worker
        gate.set()
        job._thread.join(10)
        self.assertFalse(job.is_running())
        self.assertEqual(job.shutdown_step.pending(port_id=None), [])


class TestDefaultAdapter(unittest.TestCase):

    def test_missing_module_disables(self):
        # R17b K1: independent of test order - even if sql_db.db_maint was imported by another test,
        # the job must neither use it nor touch data/ (no real backup from a test)
        import sys
        from unittest import mock
        real_import = nj.importlib.import_module

        def blocked(name, *a, **kw):
            if name == 'sql_db.db_maint':
                raise ImportError('blocked by test')
            return real_import(name, *a, **kw)
        with mock.patch.dict(sys.modules, {'sql_db.db_maint': None}), \
                mock.patch.object(nj.importlib, 'import_module', side_effect=blocked):
            job, _c = _job({'backup_on': True}, None, _Now(SUNDAY_0331))
            with self.assertLogs(nj.logger, 'INFO'):
                job.task()
        self.assertIn('db_maint', job.get_status()['disabled'])
        self.assertEqual(job.get_status()['last'], {})

    def test_sys_modules_none_blocks_adapter(self):
        import sys
        from unittest import mock
        with mock.patch.dict(sys.modules, {'sql_db.db_maint': None}):
            with self.assertRaises(ImportError):
                nj._DefaultJobs()


class TestOwnThrottle(unittest.TestCase):

    def test_errors_of_one_job_do_not_mute_another(self):
        for _ in range(2):
            jobs = _Jobs(raise_backup=True)
            job, _c = _job({'backup_on': True, 'check_on': False}, jobs, _Now(SUNDAY_0331))
            with self.assertLogs(nj.logger, 'ERROR') as logs:
                job.task()
            self.assertEqual(len(logs.output), 1)



class TestCfgSource(unittest.TestCase):

    def test_prefers_normalised_getter(self):
        from unittest import mock
        from cfg import popt_config
        with mock.patch.object(popt_config.POPT_CFG, 'get_db_maint_cfg', create=True,
                               return_value={'backup_on': True}):
            self.assertEqual(nj.DbNightJob._cfg_from_popt(), {'backup_on': True})

    def test_falls_back_to_key(self):
        from unittest import mock
        from cfg import popt_config
        if hasattr(popt_config.POPT_CFG, 'get_db_maint_cfg'):
            self.skipTest('getter present')
        with mock.patch.object(popt_config.POPT_CFG, 'get_CFG_by_key', return_value={'x': 1}) as get:
            self.assertEqual(nj.DbNightJob._cfg_from_popt(), {'x': 1})
        get.assert_called_once_with(nj.DB_MAINT_CFG_KEY)


class TestConnHistRetention(unittest.TestCase):
    """ Connection history retention (DB>CORE-3): once per night, after WX and before the backup, MySQL too """

    def _job(self, cfg, jobs, now, conn, wx=None, mysql=False):
        clock = _Clock()
        job = nj.DbNightJob(get_cfg=lambda: cfg, jobs=jobs, is_mysql=mysql, now_fn=now, clock=clock,
                            run_async=False, wx_purge=wx if wx is not None else False, conn_purge=conn)
        clock.t = nj.STARTUP_GRACE_S + 1
        return job

    def test_order_wx_conn_backup_once_per_night(self):
        order = []

        class _OrderJobs(_Jobs):
            def backup(self, cfg, now, should_stop):
                order.append('backup')
                return _Jobs.backup(self, cfg, now, should_stop)

        def conn(keep_days, should_stop):
            order.append(('conn', keep_days, should_stop()))
            return 4
        job = self._job({'backup_on': True, 'check_on': False}, _OrderJobs(), _Now(SUNDAY_0331), conn,
                        wx=lambda s: order.append('wx') or 0)
        with self.assertLogs(nj.logger, 'INFO') as cm:
            job.task()
        job.task()
        self.assertEqual(order, ['wx', ('conn', 365, False), 'backup'])
        self.assertIn('ConnHistory retention: 4 rows deleted', '\n'.join(cm.output))
        self.assertEqual(job.get_status()['last']['conn_hist_purge']['level'], nj.LEVEL_INFO)

    def test_keep_days_from_cfg_and_zero_is_never(self):
        seen = []
        job = self._job({'conn_hist_keep_days': 30, 'check_on': False}, None, _Now(SUNDAY_0331),
                        lambda d, s: seen.append(d) or 0)
        with self.assertLogs(nj.logger, 'INFO'):
            job.task()
        self.assertEqual(seen, [30])
        job = self._job({'conn_hist_keep_days': 0, 'check_on': False}, None, _Now(SUNDAY_0331),
                        lambda d, s: seen.append(d) or 0)
        job.task()
        self.assertEqual(seen, [30])

    def test_bad_value_clamped(self):
        self.assertEqual(nj.merged_cfg({'conn_hist_keep_days': 'x'})['conn_hist_keep_days'], 365)
        self.assertEqual(nj.merged_cfg({'conn_hist_keep_days': -5})['conn_hist_keep_days'], 365)
        self.assertEqual(nj.merged_cfg({'conn_hist_keep_days': 10 ** 9})['conn_hist_keep_days'],
                         nj.CONN_HIST_DAYS_MAX)

    def test_runs_on_mysql(self):
        jobs = _Jobs()
        calls = []
        job = self._job({'backup_on': True}, jobs, _Now(SUNDAY_0331), lambda d, s: calls.append(1) or 0,
                        mysql=True)
        with self.assertLogs(nj.logger, 'INFO'):
            job.task()
        self.assertEqual(calls, [1])
        self.assertEqual(jobs.backups, [])

    def test_error_is_alarm_and_backup_still_runs(self):
        jobs = _Jobs()

        def conn(keep_days, should_stop):
            raise RuntimeError('db gone')
        job = self._job({'backup_on': True, 'check_on': False}, jobs, _Now(SUNDAY_0331), conn)
        with self.assertLogs(nj.logger, 'INFO'):
            job.task()
        self.assertEqual(job.get_status()['last']['conn_hist_purge']['level'], nj.LEVEL_ALARM)
        self.assertEqual(len(jobs.backups), 1)

    def test_function_missing_means_off(self):
        import sys
        import types
        from unittest import mock
        mod = types.ModuleType('sql_db.db_conn_hist')        # module without conn_hist_purge_old (before feature/db)
        with mock.patch.dict(sys.modules, {'sql_db.db_conn_hist': mod}):
            job = nj.DbNightJob(get_cfg=lambda: {}, jobs=_Jobs(), now_fn=_Now(SUNDAY_0331),
                                clock=_Clock(), run_async=False, get_db=lambda: object())
            with self.assertLogs(nj.logger, 'INFO'):
                self.assertFalse(job._load_conn())

    def test_default_adapter_passes_db_days_and_stop(self):
        import sys
        import types
        from unittest import mock
        seen = []
        mod = types.ModuleType('sql_db.db_conn_hist')
        mod.conn_hist_purge_old = lambda db, keep_days=0, should_stop=None: seen.append(
            (db, keep_days, should_stop())) or 2
        db = object()
        with mock.patch.dict(sys.modules, {'sql_db.db_conn_hist': mod}):
            job = nj.DbNightJob(get_cfg=lambda: {'check_on': False, 'conn_hist_keep_days': 90}, jobs=_Jobs(),
                                now_fn=_Now(SUNDAY_0331), clock=_Clock(), run_async=False, get_db=lambda: db,
                                wx_purge=False)
            job._clock.t = nj.STARTUP_GRACE_S + 1
            with self.assertLogs(nj.logger, 'INFO'):
                job.task()
        self.assertEqual(seen, [(db, 90, False)])


if __name__ == '__main__':
    unittest.main()


class TestWxRetention(unittest.TestCase):
    """ APRS-WX retention (APRS>CORE-1, PRIO 23 F2): once per night, before the backup, also on MySQL """

    def _job(self, cfg, jobs, now, purge, mysql=False):
        clock = _Clock()
        job = nj.DbNightJob(get_cfg=lambda: cfg, jobs=jobs, is_mysql=mysql, now_fn=now, clock=clock,
                            run_async=False, wx_purge=purge)
        clock.t = nj.STARTUP_GRACE_S + 1
        return job

    def test_once_per_night_before_backup(self):
        order = []

        class _OrderJobs(_Jobs):
            def backup(self, cfg, now, should_stop):
                order.append('backup')
                return _Jobs.backup(self, cfg, now, should_stop)

        def purge(should_stop):
            order.append('purge')
            self.assertFalse(should_stop())
            return 7
        job = self._job({'backup_on': True, 'check_on': False}, _OrderJobs(), _Now(SUNDAY_0331), purge)
        with self.assertLogs(nj.logger, 'INFO') as cm:
            job.task()
        job.task()
        self.assertEqual(order, ['purge', 'backup'])
        self.assertIn('7 rows deleted', '\n'.join(cm.output))
        last = job.get_status()['last']['wx_purge']
        self.assertTrue(last['ok'])
        self.assertEqual(last['level'], nj.LEVEL_INFO)

    def test_outside_window_nothing(self):
        calls = []
        job = self._job({'check_on': False}, _Jobs(), _Now(datetime(2026, 12, 20, 12, 0)),
                        lambda s: calls.append(1) or 0)
        job.task()
        self.assertEqual(calls, [])

    def test_runs_on_mysql_without_backup(self):
        jobs = _Jobs()
        calls = []
        job = self._job({'backup_on': True}, jobs, _Now(SUNDAY_0331),
                        lambda s: calls.append(1) or 0, mysql=True)
        with self.assertLogs(nj.logger, 'INFO'):
            job.task()
        self.assertEqual(calls, [1])
        self.assertEqual((jobs.backups, jobs.checks), ([], 0))

    def test_runs_with_backup_and_check_off(self):
        calls = []
        job = self._job({'backup_on': False, 'check_on': False}, None, _Now(SUNDAY_0331),
                        lambda s: calls.append(1) or 0)
        with self.assertLogs(nj.logger, 'INFO'):
            job.task()
        self.assertEqual(calls, [1])

    def test_error_is_alarm_and_backup_still_runs(self):
        jobs = _Jobs()

        def purge(should_stop):
            raise RuntimeError('db gone')
        job = self._job({'backup_on': True, 'check_on': False}, jobs, _Now(SUNDAY_0331), purge)
        with self.assertLogs(nj.logger, 'INFO'):
            job.task()
        self.assertEqual(job.get_status()['last']['wx_purge']['level'], nj.LEVEL_ALARM)
        self.assertEqual(len(jobs.backups), 1)

    def test_no_db_getter_means_off(self):
        job = nj.DbNightJob(get_cfg=lambda: {'backup_on': False, 'check_on': False}, jobs=_Jobs(),
                            now_fn=_Now(SUNDAY_0331), clock=_Clock(), run_async=False)
        self.assertFalse(job._load_wx())

    def test_module_missing_means_off(self):
        import sys
        from unittest import mock
        with mock.patch.dict(sys.modules, {'ax25aprs.aprs_wx': None}):
            job = nj.DbNightJob(get_cfg=lambda: {}, jobs=_Jobs(), now_fn=_Now(SUNDAY_0331),
                                clock=_Clock(), run_async=False, get_db=lambda: object())
            with self.assertLogs(nj.logger, 'INFO'):
                self.assertFalse(job._load_wx())

    def test_default_adapter_passes_db_and_stop(self):
        import sys
        import types
        from unittest import mock
        seen = []
        mod = types.ModuleType('ax25aprs.aprs_wx')
        mod.wx_purge_old = lambda db, should_stop=None: seen.append((db, should_stop())) or 3
        db = object()
        with mock.patch.dict(sys.modules, {'ax25aprs.aprs_wx': mod}):
            job = nj.DbNightJob(get_cfg=lambda: {'check_on': False}, jobs=_Jobs(), now_fn=_Now(SUNDAY_0331),
                                clock=_Clock(), run_async=False, get_db=lambda: db)
            job._clock.t = nj.STARTUP_GRACE_S + 1
            with self.assertLogs(nj.logger, 'INFO'):
                job.task()
        self.assertEqual(seen, [(db, False)])


class _InvDb:
    """ stands in for DEV-DB's net_inventory_purge: records the call, deletes nothing """
    def __init__(self, result=None, stop_after=False):
        self.calls = []
        self.result = {'net_event': 1200, 'net_seen_day': 3, 'net_station': 0} if result is None else result
        self.stop_after = stop_after
        self.job = None

    def net_inventory_purge(self, cutoffs, should_stop=None):
        self.calls.append((dict(cutoffs), should_stop()))
        if self.stop_after:
            self.job.request_stop()
        return self.result


class TestNetInventoryRetention(unittest.TestCase):
    """ USERDB>KOORDINATION-55 6a: network inventory retention once per night, after the connection history and
        before the backup; cutoffs from DEV-UserDB, deleting in portions by DEV-DB; can be switched off """
    def _job(self, cfg, db, cutoffs, jobs=None, conn=False, mysql=False):
        clock = _Clock()
        job = nj.DbNightJob(get_cfg=lambda: cfg, jobs=jobs, is_mysql=mysql, now_fn=_Now(SUNDAY_0331), clock=clock,
                            run_async=False, get_db=lambda: db, wx_purge=False, conn_purge=conn,
                            inv_cutoffs=cutoffs)
        job._epoch = lambda: 1798000000.5
        clock.t = nj.STARTUP_GRACE_S + 1
        if hasattr(db, 'job'):
            db.job = job
        return job

    def test_order_counts_and_once_per_night(self):
        order = []

        class _OrderJobs(_Jobs):
            def backup(self, cfg, now, should_stop):
                order.append('backup')
                return _Jobs.backup(self, cfg, now, should_stop)
        db = _InvDb()
        seen_now = []

        def cutoffs(now):
            order.append('inv')
            seen_now.append(now)
            return {'net_event': now - 86400, 'net_seen_day': now - 86400 * 400}
        job = self._job({'backup_on': True, 'check_on': False}, db, cutoffs, jobs=_OrderJobs(),
                        conn=lambda d, s: order.append('conn') or 0)
        with self.assertLogs(nj.logger, 'INFO') as cm:
            job.task()
        job.task()                                                  # same night: not again
        self.assertEqual(order, ['conn', 'inv', 'backup'])
        self.assertEqual((seen_now, db.calls[0][1]), ([1798000000], False))
        self.assertEqual(len(db.calls), 1)
        out = '\n'.join(cm.output)
        self.assertIn('NetInventory retention: 1203 rows deleted (net_event 1200, net_seen_day 3)', out)
        self.assertEqual(job.get_status()['last']['net_inventory_purge']['level'], nj.LEVEL_INFO)

    def test_switched_off(self):
        db = _InvDb()
        job = self._job({'net_inventory_purge_on': False, 'check_on': False, 'conn_hist_keep_days': 0}, db,
                        lambda now: {'net_event': now})
        job.task()
        self.assertEqual(db.calls, [])
        self.assertIs(nj.merged_cfg({'net_inventory_purge_on': 0})['net_inventory_purge_on'], False)
        self.assertIs(nj.DB_MAINT_DEFAULTS['net_inventory_purge_on'], True)

    def test_no_cutoffs_or_no_tables_is_silent(self):
        db_off = _InvDb()
        db_off.result = None                                        # DB off
        db_unused = _InvDb(result={})                               # inventory never used on this DB
        for db, cutoffs in ((_InvDb(), lambda now: {}), (db_off, lambda now: {'net_event': now}),
                            (db_unused, lambda now: {'net_event': now})):
            job = self._job({'check_on': False, 'conn_hist_keep_days': 0}, db, cutoffs)
            job.task()                                              # no log line, no event
            self.assertNotIn('net_inventory_purge', job.get_status()['last'])

    def test_stop_between_portions_is_warn(self):
        db = _InvDb(stop_after=True)
        job = self._job({'check_on': False, 'conn_hist_keep_days': 0}, db, lambda now: {'net_event': now})
        with self.assertLogs(nj.logger, 'WARNING') as cm:
            job.task()
        self.assertIn('stopped', '\n'.join(cm.output))
        self.assertEqual(job.get_status()['last']['net_inventory_purge']['level'], nj.LEVEL_WARN)

    def test_error_is_alarm_and_backup_still_runs(self):
        jobs = _Jobs()

        def cutoffs(now):
            raise ValueError('bad cfg')
        job = self._job({'backup_on': True, 'check_on': False, 'conn_hist_keep_days': 0}, _InvDb(), cutoffs,
                        jobs=jobs)
        with self.assertLogs(nj.logger, 'INFO'):
            job.task()
        self.assertEqual(job.get_status()['last']['net_inventory_purge']['level'], nj.LEVEL_ALARM)
        self.assertEqual(len(jobs.backups), 1)

    def test_runs_on_mysql(self):
        db = _InvDb()
        job = self._job({'check_on': False, 'conn_hist_keep_days': 0}, db, lambda now: {'net_event': now},
                        mysql=True)
        with self.assertLogs(nj.logger, 'INFO'):
            job.task()
        self.assertEqual(len(db.calls), 1)

    def test_module_missing_means_off(self):
        import sys
        import types
        from unittest import mock
        mod = types.ModuleType('core.net_inventory.retention')     # before DEV-UserDB's purge_cutoffs
        with mock.patch.dict(sys.modules, {'core.net_inventory.retention': mod}):
            job = nj.DbNightJob(get_cfg=lambda: {}, jobs=_Jobs(), now_fn=_Now(SUNDAY_0331), clock=_Clock(),
                                run_async=False, get_db=lambda: object())
            with self.assertLogs(nj.logger, 'INFO'):
                self.assertFalse(job._load_inv())

    def test_default_adapter_passes_inventory_cfg_and_now(self):
        import sys
        import types
        from unittest import mock
        seen = []
        mod = types.ModuleType('core.net_inventory.retention')
        mod.purge_cutoffs = lambda cfg, now: seen.append((sorted(cfg)[:1], now)) or {'net_event': now}
        fake_cfg = types.SimpleNamespace(get_net_inventory_cfg=lambda: {'enabled': False})
        db = _InvDb()
        with mock.patch.dict(sys.modules, {'core.net_inventory.retention': mod}), \
                mock.patch('cfg.popt_config.POPT_CFG', fake_cfg):
            job = nj.DbNightJob(get_cfg=lambda: {'check_on': False, 'conn_hist_keep_days': 0}, jobs=_Jobs(),
                                now_fn=_Now(SUNDAY_0331), clock=_Clock(), run_async=False, get_db=lambda: db,
                                wx_purge=False)
            job._epoch = lambda: 1798000000.0
            job._clock.t = nj.STARTUP_GRACE_S + 1
            with self.assertLogs(nj.logger, 'INFO'):
                job.task()
        self.assertEqual(seen, [(['enabled'], 1798000000)])
        self.assertEqual(db.calls, [({'net_event': 1798000000}, False)])


class TestNetInventoryRetentionRealDb(unittest.TestCase):
    """ with DEV-DB's real net_inventory_purge on an in-memory SQLite DB """
    def test_old_rows_go_new_rows_stay(self):
        import sys
        import os
        sys.path.insert(0, os.path.dirname(__file__))
        from db_fixtures import make_memory_db
        db = make_memory_db()
        t0 = 1798000000
        db.net_event_add([dict(ts=t0 - 10 - i, callsign='MD1OLD', kind='typ_change') for i in range(30)] +
                         [dict(ts=t0 + 5, callsign='MD3NEW', kind='new_station')])
        clock = _Clock()
        job = nj.DbNightJob(get_cfg=lambda: {'check_on': False, 'conn_hist_keep_days': 0}, now_fn=_Now(SUNDAY_0331),
                            clock=clock, run_async=False, get_db=lambda: db, wx_purge=False,
                            inv_cutoffs=lambda now: {'net_event': t0})
        clock.t = nj.STARTUP_GRACE_S + 1
        with self.assertLogs(nj.logger, 'INFO') as cm:
            job.task()
        self.assertIn('NetInventory retention: 30 rows deleted (net_event 30)', '\n'.join(cm.output))
        self.assertEqual(int(db._run("SELECT COUNT(*) FROM net_event;")[0][0]), 1)


class _HoldDb:
    """ stands in for DEV-DB's bbs_hold_log_prune (R41) """
    def __init__(self, result=7):
        self.calls, self.result = [], result

    def bbs_hold_log_prune(self, days, should_stop=None):
        self.calls.append((days, should_stop()))
        return self.result


class TestBbsHoldLogRetention(unittest.TestCase):
    """ DB>CORE-8 (R41): log of held BBS mails, once per night after the connection history, 0 = never """
    def _job(self, cfg, db, jobs=None, conn=False, mysql=False):
        clock = _Clock()
        job = nj.DbNightJob(get_cfg=lambda: cfg, jobs=jobs, is_mysql=mysql, now_fn=_Now(SUNDAY_0331), clock=clock,
                            run_async=False, get_db=lambda: db, wx_purge=False, conn_purge=conn,
                            inv_cutoffs=False)
        clock.t = nj.STARTUP_GRACE_S + 1
        return job

    def test_order_days_and_once_per_night(self):
        order = []

        class _OrderJobs(_Jobs):
            def backup(self, cfg, now, should_stop):
                order.append('backup')
                return _Jobs.backup(self, cfg, now, should_stop)

        class _Db(_HoldDb):
            def bbs_hold_log_prune(self, days, should_stop=None):
                order.append('hold')
                return _HoldDb.bbs_hold_log_prune(self, days, should_stop)
        db = _Db()
        job = self._job({'backup_on': True, 'check_on': False}, db, jobs=_OrderJobs(),
                        conn=lambda d, s: order.append('conn') or 0)
        with self.assertLogs(nj.logger, 'INFO') as cm:
            job.task()
        job.task()
        self.assertEqual(order, ['conn', 'hold', 'backup'])
        self.assertEqual(db.calls, [(90, False)])
        self.assertIn('BBS hold log retention: 7 rows deleted', '\n'.join(cm.output))

    def test_days_from_cfg_zero_is_never_and_clamped(self):
        db = _HoldDb()
        job = self._job({'bbs_hold_log_keep_days': 30, 'check_on': False, 'conn_hist_keep_days': 0}, db)
        with self.assertLogs(nj.logger, 'INFO'):
            job.task()
        self.assertEqual(db.calls, [(30, False)])
        db = _HoldDb()
        self._job({'bbs_hold_log_keep_days': 0, 'check_on': False, 'conn_hist_keep_days': 0}, db).task()
        self.assertEqual(db.calls, [])
        self.assertEqual(nj.merged_cfg({'bbs_hold_log_keep_days': -1})['bbs_hold_log_keep_days'], 90)
        self.assertEqual(nj.merged_cfg({'bbs_hold_log_keep_days': 'x'})['bbs_hold_log_keep_days'], 90)
        self.assertEqual(nj.merged_cfg({'bbs_hold_log_keep_days': 10 ** 6})['bbs_hold_log_keep_days'],
                         nj.HOLD_LOG_DAYS_MAX)

    def test_db_off_or_old_db_is_silent(self):
        for db in (_HoldDb(result=None), object()):
            job = self._job({'check_on': False, 'conn_hist_keep_days': 0}, db)
            job.task()
            self.assertNotIn('bbs_hold_log_prune', job.get_status()['last'])

    def test_error_is_alarm_and_backup_still_runs(self):
        class _Bad:
            def bbs_hold_log_prune(self, days, should_stop=None):
                raise RuntimeError('db gone')
        jobs = _Jobs()
        job = self._job({'backup_on': True, 'check_on': False, 'conn_hist_keep_days': 0}, _Bad(), jobs=jobs)
        with self.assertLogs(nj.logger, 'INFO'):
            job.task()
        self.assertEqual(job.get_status()['last']['bbs_hold_log_prune']['level'], nj.LEVEL_ALARM)
        self.assertEqual(len(jobs.backups), 1)

    def test_runs_on_mysql(self):
        db = _HoldDb()
        with self.assertLogs(nj.logger, 'INFO'):
            self._job({'check_on': False, 'conn_hist_keep_days': 0}, db, mysql=True).task()
        self.assertEqual(len(db.calls), 1)
