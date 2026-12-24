"""
S2b (R43): the night job runs DEV-Statistik's port statistics roll-up (core.statistics.compaction.compact) once
per night after the peer_params retention and before the backup, also on MySQL, with should_stop = the job's stop
request. Without the module, with the DB off or an old DB (empty counters) it is skipped without a line.
"""
import unittest
from unittest import mock

from core import db_nightjob as nj
from tests.log_assert import assert_no_logs
from tests.test_core_db_nightjob import SUNDAY_0331, _Clock, _Jobs, _Now
from tests.test_core_db_nightjob import _HoldDb


class _PeerDb(_HoldDb):
    """ DB with hold log and peer_params retention that notes the order of the night's steps (the helper of the
    old R43 peer test, kept here: on r50 that test is test_core_db_nightjob_peer_params with its own helper) """
    def __init__(self, result=4, peer=3):
        super().__init__(result)
        self.peer, self.peer_calls, self.order = peer, 0, []

    def bbs_hold_log_prune(self, days, should_stop=None):
        self.order.append('hold')
        return super().bbs_hold_log_prune(days, should_stop)

    def peer_params_purge(self, now=None, keep_days=365):
        self.peer_calls += 1
        self.order.append('peer')
        if isinstance(self.peer, Exception):
            raise self.peer
        return self.peer


class _StatDb(_PeerDb):
    def stat_roll_up(self, *args, **kwargs):     # only its presence counts here
        raise AssertionError('the fake compact does not call it')


class _Compact:
    def __init__(self, db, result=None):
        self.db, self.calls = db, []
        self.result = {'chunks': 2, 'minutes': 120, 'hours': 7, 'stopped': False} if result is None else result

    def __call__(self, db, should_stop, now=None):
        self.calls.append((db, should_stop, now))
        self.db.order.append('stat')
        if isinstance(self.result, Exception):
            raise self.result
        return self.result


class TestStatCompaction(unittest.TestCase):

    def _job(self, cfg, db, compact, jobs=None, mysql=False):
        clock = _Clock()
        job = nj.DbNightJob(get_cfg=lambda: cfg, jobs=jobs, is_mysql=mysql, now_fn=_Now(SUNDAY_0331), clock=clock,
                            run_async=False, get_db=lambda: db, wx_purge=False, conn_purge=False,
                            inv_cutoffs=False, stat_compact=compact)
        clock.t = nj.STARTUP_GRACE_S + 1
        return job

    def _order_jobs(self, db):
        class _OrderJobs(_Jobs):
            def backup(self, cfg, now, should_stop):
                db.order.append('backup')
                return _Jobs.backup(self, cfg, now, should_stop)
        return _OrderJobs()

    def test_after_peer_before_backup_once_per_night(self):
        db = _StatDb()
        compact = _Compact(db)
        job = self._job({'backup_on': True, 'check_on': False}, db, compact, jobs=self._order_jobs(db))
        with self.assertLogs(nj.logger, 'INFO') as cm:
            job.task()
        job.task()
        self.assertEqual(db.order, ['hold', 'peer', 'stat', 'backup'])
        self.assertEqual(len(compact.calls), 1)
        self.assertIs(compact.calls[0][0], db)
        self.assertEqual(compact.calls[0][2], SUNDAY_0331)     # the night's time, not the wall clock
        self.assertIn('Port statistics roll-up: 127 rows rolled up', '\n'.join(cm.output))
        self.assertTrue(job.get_status()['last']['stat_compaction']['ok'])

    def test_should_stop_is_the_job_stop(self):
        db = _StatDb()
        seen = {}

        def compact(db_, should_stop, now=None):
            seen['before'] = should_stop()
            job._stop.set()
            seen['after'] = should_stop()
            db_.order.append('stat')
            return {'minutes': 5, 'hours': 0, 'stopped': True}
        job = self._job({'backup_on': True, 'check_on': False}, db, compact, jobs=self._order_jobs(db))
        with self.assertLogs(nj.logger, 'INFO') as cm:
            job.task()
        self.assertEqual(seen, {'before': False, 'after': True})
        self.assertIn('(stopped, rest next night)', '\n'.join(cm.output))
        self.assertNotIn('backup', db.order)          # stop request: nothing after the roll-up

    def test_old_db_db_off_or_no_module_silent(self):
        cfg = {'check_on': False, 'conn_hist_keep_days': 0, 'bbs_hold_log_keep_days': 0}
        for name, db, compact in (('empty counters', _StatDb(peer=None), {}),
                                  ('old DB layer', _PeerDb(peer=None), {'chunks': 0, 'minutes': 0, 'hours': 0}),
                                  ('db off', None, {'minutes': 1}),
                                  ('no module', _StatDb(peer=None), False)):
            with self.subTest(name):
                fnc = compact if compact is False else _Compact(db or _StatDb(), compact)
                job = self._job(cfg, db, fnc)
                with assert_no_logs(self, nj.logger, 'INFO'):
                    job.task()
                self.assertNotIn('stat_compaction', job.get_status()['last'])

    def test_error_is_alarm_and_backup_still_runs(self):
        db = _StatDb()
        jobs = _Jobs()
        job = self._job({'backup_on': True, 'check_on': False}, db, _Compact(db, RuntimeError('locked')), jobs=jobs)
        with self.assertLogs(nj.logger, 'INFO'):
            job.task()
        self.assertEqual(job.get_status()['last']['stat_compaction']['level'], nj.LEVEL_ALARM)
        self.assertEqual(len(jobs.backups), 1)

    def test_runs_on_mysql(self):
        db = _StatDb()
        compact = _Compact(db)
        with self.assertLogs(nj.logger, 'INFO'):
            self._job({'check_on': False}, db, compact, mysql=True).task()
        self.assertEqual(len(compact.calls), 1)

    def test_default_loader(self):
        # counter-check: the default looks the module up once; missing (before R43 merge) = False, no error
        job = nj.DbNightJob(get_cfg=lambda: {}, run_async=False, get_db=lambda: None)
        try:
            import core.statistics.compaction as mod      # noqa: F401
            have = True
        except ImportError:
            have = False
        self.assertEqual(job._load_stat(), have)
        self.assertEqual(job._load_stat(), have)


class TestRealDb(unittest.TestCase):
    """ counter-check with DEV-Statistik's compaction and DEV-DB's SQLite tables (from the R43 merge on) """

    def setUp(self):
        try:
            from core.statistics import compaction      # noqa: F401
            from tests.db_fixtures import make_memory_db
        except ImportError as ex:
            self.skipTest(f'before the R43 merge ({ex})')
        self.db = make_memory_db(with_data=False)
        self.db.check_tables_exists('port_stat')

    def _minute(self, t):
        self.db._run("INSERT INTO PortStatistic (time, port_id, N_pack, I, n_I, DATA, DATA_W_HEADER) "
                     "VALUES (%s, %s, %s, %s, %s, %s, %s);",
                     (t.strftime('%Y-%m-%d %H:%M:%S'), 1, 2, 100, 2, 80, 120), commit=True)

    def _count(self):
        return self.db._run("SELECT COUNT(*) FROM PortStatistic;")[0][0]

    def test_old_minutes_rolled_up_new_ones_stay(self):
        from datetime import timedelta
        now = SUNDAY_0331
        for back in (60, 61):
            for m in range(3):
                self._minute((now - timedelta(days=back)).replace(hour=10, minute=m))
        for m in range(3):
            self._minute((now - timedelta(days=1)).replace(hour=10, minute=m))
        clock = _Clock()
        job = nj.DbNightJob(get_cfg=lambda: {'check_on': False, 'bbs_hold_log_keep_days': 0}, run_async=False,
                            now_fn=_Now(now), clock=clock, get_db=lambda: self.db, wx_purge=False,
                            conn_purge=False, inv_cutoffs=False)
        clock.t = nj.STARTUP_GRACE_S + 1
        with mock.patch('cfg.popt_config.POPT_CFG.get_CFG_by_key', return_value={}):
            with self.assertLogs(nj.logger, 'INFO') as cm:
                job.task()
        self.assertTrue(job.get_status()['last']['stat_compaction']['ok'], cm.output)
        self.assertEqual(self._count(), 3)                  # only the recent minutes stay in the minute table
        self.assertRegex('\n'.join(cm.output), r'Port statistics roll-up: [1-9]\d* rows rolled up')


if __name__ == '__main__':
    unittest.main()
