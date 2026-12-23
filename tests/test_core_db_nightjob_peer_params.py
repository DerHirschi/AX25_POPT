"""Night job: peer station parameters retention (AX25_GEGENSTATION_PARAMETER.md spec 7, KOORDINATION R43) -
once per night after the network inventory and before the backup, DEV-DB's peer_params_purge; skipped silently
without the method or with the DB off; an error is an alarm and the backup still runs."""
import unittest

from core import db_nightjob as nj
from test_core_db_nightjob import SUNDAY_0331, _Clock, _Jobs, _Now


class _PeerDb:
    def __init__(self, result=4, order=None):
        self.calls, self.result, self.order = 0, result, order

    def peer_params_purge(self, now=None, keep_days=365):
        self.calls += 1
        if self.order is not None:
            self.order.append('peer')
        return self.result


def _job(cfg, db, jobs=None, mysql=False):
    clock = _Clock()
    job = nj.DbNightJob(get_cfg=lambda: cfg, jobs=jobs, is_mysql=mysql, now_fn=_Now(SUNDAY_0331), clock=clock,
                        run_async=False, get_db=lambda: db, wx_purge=False, conn_purge=False, inv_cutoffs=False)
    clock.t = nj.STARTUP_GRACE_S + 1
    return job


OFF = {'check_on': False, 'conn_hist_keep_days': 0, 'bbs_hold_log_keep_days': 0}


class TestPeerParamsRetention(unittest.TestCase):
    def test_once_per_night_before_the_backup(self):
        order = []

        class _OrderJobs(_Jobs):
            def backup(self, cfg, now, should_stop):
                order.append('backup')
                return _Jobs.backup(self, cfg, now, should_stop)
        db = _PeerDb(order=order)
        job = _job(dict(OFF, backup_on=True), db, jobs=_OrderJobs())
        with self.assertLogs(nj.logger, 'INFO') as cm:
            job.task()
        job.task()
        self.assertEqual(['peer', 'backup'], order)
        self.assertEqual(1, db.calls)
        self.assertIn('Peer params retention: 4 rows deleted', '\n'.join(cm.output))

    def test_old_db_or_db_off_is_silent(self):
        for db in (object(), _PeerDb(result=None), None):
            job = _job(dict(OFF), db)
            job.task()
            self.assertNotIn('peer_params_purge', job.get_status()['last'])

    def test_error_is_alarm_and_backup_still_runs(self):
        class _Bad:
            def peer_params_purge(self, now=None, keep_days=365):
                raise RuntimeError('db gone')
        jobs = _Jobs()
        job = _job(dict(OFF, backup_on=True), _Bad(), jobs=jobs)
        with self.assertLogs(nj.logger, 'INFO'):
            job.task()
        self.assertEqual(nj.LEVEL_ALARM, job.get_status()['last']['peer_params_purge']['level'])
        self.assertEqual(1, len(jobs.backups))

    def test_runs_on_mysql(self):
        db = _PeerDb()
        with self.assertLogs(nj.logger, 'INFO'):
            _job(dict(OFF), db, mysql=True).task()
        self.assertEqual(1, db.calls)


if __name__ == '__main__':
    unittest.main()
