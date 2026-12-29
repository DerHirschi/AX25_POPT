"""Night job: BBS forward paths retention (PRIO 164 S4, M8; KOORDINATION>CORE-235). Once per night, learnt
forward paths not seen for cfg/sd_mode fwd_paths_days (3650 from the factory, adjustable, always - not only in the
SD mode) go, through DEV-BBS's bbs_fwd_paths_delete_older(before, should_stop) (S6). Without the method or with the
DB off: silent; an error is an alarm and the backup still runs."""
import copy
import unittest
from datetime import timedelta

import cli  # noqa: F401  (import order: avoids circular imports)
from cfg import sd_mode
from core import db_nightjob as nj
from test_core_db_nightjob import SUNDAY_0331, _Clock, _Jobs, _Now


class _FwdDb:
    def __init__(self, result=3, order=None):
        self.calls, self.result, self.order = [], result, order

    def bbs_fwd_paths_delete_older(self, before, should_stop=None):
        self.calls.append(before)
        if self.order is not None:
            self.order.append('fwd')
        assert callable(should_stop)
        return self.result


def _job(cfg, db, jobs=None):
    clock = _Clock()
    job = nj.DbNightJob(get_cfg=lambda: cfg, jobs=jobs, now_fn=_Now(SUNDAY_0331), clock=clock,
                        run_async=False, get_db=lambda: db, wx_purge=False, conn_purge=False, inv_cutoffs=False)
    clock.t = nj.STARTUP_GRACE_S + 1
    return job


OFF = {'check_on': False, 'conn_hist_keep_days': 0, 'bbs_hold_log_keep_days': 0}


class TestFwdPathsRetention(unittest.TestCase):
    def setUp(self):
        saved = copy.deepcopy(sd_mode._state)
        self.addCleanup(lambda: sd_mode._state.update(saved))

    def test_once_per_night_3650_days_before_the_backup(self):
        order = []

        class _OrderJobs(_Jobs):
            def backup(self, cfg, now, should_stop):
                order.append('backup')
                return _Jobs.backup(self, cfg, now, should_stop)
        sd_mode.init({'mode': 'off'}, '/')
        db = _FwdDb(order=order)
        job = _job(dict(OFF, backup_on=True), db, jobs=_OrderJobs())
        with self.assertLogs(nj.logger, 'INFO') as cm:
            job.task()
        job.task()
        self.assertEqual(['fwd', 'backup'], order)
        self.assertEqual(db.calls, [SUNDAY_0331 - timedelta(days=3650)])
        self.assertIn('BBS forward paths retention: 3 rows deleted', '\n'.join(cm.output))

    def test_days_adjustable(self):
        sd_mode.init({'mode': 'off', 'fwd_paths_days': 400}, '/')
        db = _FwdDb()
        _job(dict(OFF), db).task()
        self.assertEqual(db.calls, [SUNDAY_0331 - timedelta(days=400)])

    def test_old_db_or_db_off_is_silent(self):
        for db in (object(), _FwdDb(result=None), None):
            job = _job(dict(OFF), db)
            job.task()
            self.assertNotIn('bbs_fwd_paths_purge', job.get_status()['last'])

    def test_error_is_alarm_and_backup_still_runs(self):
        class _Bad:
            def bbs_fwd_paths_delete_older(self, before, should_stop=None):
                raise RuntimeError('db gone')
        jobs = _Jobs()
        job = _job(dict(OFF, backup_on=True), _Bad(), jobs=jobs)
        with self.assertLogs(nj.logger, 'INFO'):
            job.task()
        self.assertEqual(job.get_status()['last']['bbs_fwd_paths_purge']['level'], nj.LEVEL_ALARM)
        self.assertEqual(len(jobs.backups), 1)


if __name__ == '__main__':
    unittest.main()
