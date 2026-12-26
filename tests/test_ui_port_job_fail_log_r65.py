"""
R65 live log: a UI query that always failed the same way (every 0.5 s) wrote ERROR with a full traceback each time.
Now the first one per (job name, exception class) in full, then one line without traceback per FAIL_REPEAT_S with a
count. The caller still gets the error (job_done ok False).
"""
import unittest
from unittest import mock

from cfg.logger_config import logger
from core.ui_port import jobs
from cfg import log_helpers
from cfg.log_helpers import Throttle


class Events:
    def __init__(self):
        self.done = []

    def publish(self, kind, **kw):
        self.done.append(kw)


def broken():
    raise TypeError('window() got an unexpected keyword')


class TestJobFailLog(unittest.TestCase):
    def setUp(self):
        self.now = [1000.0]
        clock = Throttle(600.0, clock=lambda: self.now[0])
        # create=True and the shared throttle too: the same test runs against the old code (counter-check)
        patches = [mock.patch.object(jobs, '_fail_seen', set(), create=True),
                   mock.patch.object(jobs, '_fail_throttle', clock, create=True),
                   mock.patch.object(log_helpers, '_THROTTLE', clock)]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        self.events = Events()
        self.runner = jobs.JobRunner(events=self.events)

    def run_jobs(self, n, name='zz.window', fnc=broken):
        with self.assertLogs(logger, level='ERROR') as cm:
            logger.error('marker')
            for _ in range(n):
                self.runner._run(name, fnc)
                self.now[0] += 0.5
        return [r for r in cm.records if r.getMessage() != 'marker']

    def test_first_full_then_quiet(self):
        records = self.run_jobs(175)
        self.assertEqual(len(records), 1)
        self.assertIsNotNone(records[0].exc_info)
        self.assertEqual(len(self.events.done), 175)                    # the caller still gets every error
        self.assertTrue(all(not d['ok'] and d['error'].startswith('TypeError') for d in self.events.done))

    def test_numbered_job_names_as_live(self):
        """ R66 live log: the real names carry a running number ('local1:?security.window:110') - the throttle
        keys on the name without it; another query or client still has its own key """
        with self.assertLogs(logger, level='ERROR') as cm:
            logger.error('marker')
            for i in range(175):
                self.runner._run(f'local1:?zz.window:{100 + i}', broken)
                self.runner._run(f'net2:?zz.window:a{i}', broken)
                self.now[0] += 0.5
        records = [r for r in cm.records if r.getMessage() != 'marker']
        self.assertEqual(len(records), 2)

    def test_later_lines_count_and_carry_no_traceback(self):
        self.run_jobs(3)
        self.now[0] += 600.0
        records = self.run_jobs(1)
        self.assertEqual(len(records), 1)
        self.assertIsNone(records[0].exc_info)
        self.assertIn('suppressed', records[0].getMessage())

    def test_other_class_or_name_gets_its_own_traceback(self):
        self.run_jobs(2)

        def other():
            raise KeyError('x')
        records = self.run_jobs(1, fnc=other) + self.run_jobs(1, name='zz.other')
        self.assertEqual(len(records), 2)
        self.assertTrue(all(r.exc_info is not None for r in records))


if __name__ == '__main__':
    unittest.main()
