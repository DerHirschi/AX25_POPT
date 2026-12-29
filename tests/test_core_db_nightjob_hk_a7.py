"""Night job: the BBS housekeeping step (A7, bbs_housekeeping.md 1, BBS>CORE-35). Once per night, after the hold log
retention and before the backup, BBS.housekeeping_night(now, should_stop, pace) runs in the night job's worker
(pace: the WAL pause of the DB layer). Only with a BBS that has the step and a DB layer with DEV-DB's
bbs_hk_candidates (or BBS.housekeeping_possible()); else silent. Off/skipped (a forward ran): no line here, the BBS
logs itself; its 'error' is a warning and the backup still runs. Counter-check: do_hk not counted as done - the
'once a night' test is red.
"""
import unittest

import cli  # noqa: F401  (import order: avoids circular imports)
from core import db_nightjob as nj
from test_core_db_nightjob import SUNDAY_0331, _Clock, _Jobs, _Now


class _Db:
    def __init__(self, hk=True, order=None):
        self.order = order
        self.paced = 0
        if hk:
            self.bbs_hk_candidates = lambda **kw: []

    def bbs_hold_log_prune(self, keep_days, should_stop=None):
        if self.order is not None:
            self.order.append('hold')
        return 0

    def wal_pace(self, should_stop=None):
        assert callable(should_stop)
        self.paced += 1
        return 0.0


class _Bbs:
    def __init__(self, report=None, order=None, possible=None):
        self.report = {'dry_run': False, 'purged': 4} if report is None else report
        self.order = order
        self.calls = []
        if possible is not None:
            self.housekeeping_possible = lambda: possible

    def housekeeping_night(self, now=None, should_stop=None, pace=None):
        self.calls.append(now)
        assert callable(should_stop) and callable(pace)
        pace()
        if self.order is not None:
            self.order.append('hk')
        return self.report


def _job(cfg, db, bbs, jobs=None):
    clock = _Clock()
    job = nj.DbNightJob(get_cfg=lambda: cfg, jobs=jobs, now_fn=_Now(SUNDAY_0331), clock=clock, run_async=False,
                        get_db=lambda: db, wx_purge=False, conn_purge=False, inv_cutoffs=False,
                        get_bbs=lambda: bbs)
    clock.t = nj.STARTUP_GRACE_S + 1
    return job


OFF = {'check_on': False, 'conn_hist_keep_days': 0, 'bbs_hold_log_keep_days': 0}


class TestHousekeepingStep(unittest.TestCase):
    def test_once_a_night_after_hold_log_before_backup(self):
        order = []

        class _OrderJobs(_Jobs):
            def backup(self, cfg, now, should_stop):
                order.append('backup')
                return _Jobs.backup(self, cfg, now, should_stop)
        db, bbs = _Db(order=order), _Bbs(order=order)
        job = _job(dict(OFF, backup_on=True, bbs_hold_log_keep_days=30), db, bbs, jobs=_OrderJobs())
        job._run_hold_prune = lambda keep_days: order.append('hold')     # the hold log step itself is not ours here
        job.task()
        job.task()
        self.assertEqual(order, ['hold', 'hk', 'backup'])
        self.assertEqual(bbs.calls, [SUNDAY_0331])
        self.assertEqual(db.paced, 1)
        self.assertNotIn('bbs_housekeeping', job.get_status()['last'])     # ok: the BBS wrote its own line

    def test_silent_without_step_or_db_methods(self):
        for db, bbs in ((_Db(), None), (_Db(), object()), (_Db(hk=False), _Bbs()), (None, _Bbs()),
                        (_Db(hk=False), _Bbs(possible=False))):
            job = _job(dict(OFF), db, bbs)
            job.task()
            self.assertNotIn('bbs_housekeeping', job.get_status()['last'])
            self.assertEqual(getattr(bbs, 'calls', []), [])

    def test_possible_of_the_bbs_decides(self):
        bbs = _Bbs(possible=True)
        _job(dict(OFF), _Db(hk=False), bbs).task()
        self.assertEqual(len(bbs.calls), 1)

    def test_skipped_and_off_are_silent(self):
        for report in ({'skipped': True}, {'off': True}):
            job = _job(dict(OFF), _Db(), _Bbs(report=report))
            job.task()
            self.assertNotIn('bbs_housekeeping', job.get_status()['last'])

    def test_error_is_a_warning_and_backup_still_runs(self):
        jobs = _Jobs()
        job = _job(dict(OFF, backup_on=True), _Db(), _Bbs(report={'error': 'db gone\x1b[2J'}), jobs=jobs)
        with self.assertLogs(nj.logger, 'WARNING') as cm:
            job.task()
        last = job.get_status()['last']
        self.assertEqual(last['bbs_housekeeping']['level'], nj.LEVEL_WARN)
        self.assertIn('backup', last)
        self.assertNotIn('\x1b', '\n'.join(cm.output))

    def test_broken_bbs_never_stops_the_night(self):
        class _Bad(_Bbs):
            def housekeeping_night(self, now=None, should_stop=None, pace=None):
                raise RuntimeError('bug')
        job = _job(dict(OFF, backup_on=True), _Db(), _Bad(), jobs=_Jobs())
        with self.assertLogs(nj.logger, 'ERROR'):
            job.task()
        self.assertEqual(job.get_status()['last']['bbs_housekeeping']['level'], nj.LEVEL_ALARM)
        self.assertIn('backup', job.get_status()['last'])


if __name__ == '__main__':
    unittest.main()
