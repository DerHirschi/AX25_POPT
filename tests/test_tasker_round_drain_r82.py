"""
The shared test helper tasker_round (tests/test_ui_port_s2_facade.py) runs ui_task's three parts until nothing the
tasker owns is left (KOORDINATION>CORE-252, DEV-PRP finding from the PRP-136 work): one ui_task pass stops each part
after its budget, so on a slow host one pass may leave work - a test must not depend on the host's speed.
The budget is set to 0 here (one item per part and pass, the slowest host), no Tk. Calls invented (MD<n>xxx).
"""
import threading
import unittest
from unittest import mock

from core.ui_port import events as ev_mod
from core.ui_port import jobs as jobs_mod
from core.ui_port import queries as q_mod
from test_ui_port_s2_facade import TASKER_ROUNDS_MAX, _owned_work, fake_core, tasker_round


def _budget_zero():
    """ the budgets bound as defaults at def time: patch the methods' defaults, as a slow host would see them """
    return [mock.patch.object(jobs_mod.JobRunner.run_fast, '__defaults__', (0.0,)),
            mock.patch.object(ev_mod.UiEvents.drain_owned, '__defaults__', (0.0, ())),
            mock.patch.object(q_mod, 'REFRESH_BUDGET_S', 0.0)]


class TestTaskerRound(unittest.TestCase):
    def setUp(self):
        for p in _budget_zero():
            p.start()
            self.addCleanup(p.stop)
        self.core = fake_core()

    def test_all_fast_jobs_in_one_call(self):
        """ 30 fast jobs with budget 0: one ui_task pass runs one, tasker_round runs all and says how many passes """
        done = []
        for i in range(30):
            self.core.ui_jobs.submit(f'job{i}', (lambda i=i: done.append(i)))
        self.core.ui_tasker_thread = threading.current_thread()
        self.assertEqual(self.core.ui_jobs.run_fast(), 1)                  # guard: the budget is really 0
        n = tasker_round(self.core)
        self.assertEqual(sorted(done), list(range(30)))
        self.assertGreaterEqual(n, 29)
        self.assertEqual(_owned_work(self.core), {'events': 0, 'snapshots': 0, 'fast_jobs': 0})

    def test_events_of_owned_subscribers_all_delivered(self):
        got = []
        self.core.ui_tasker_thread = threading.current_thread()
        self.core.ui_events.subscribe(lambda kind, f: got.append(f['text']), name='t', kinds={'sysmsg'}, origin='local')
        th = threading.Thread(target=lambda: [self.core.ui_events.publish('sysmsg', text=f'm{i}', target='monitor')
                                              for i in range(20)])     # another thread: queued, not inline
        th.start()
        th.join()
        self.assertEqual(self.core.ui_events.drain_owned(), 1)              # guard: the budget is really 0
        tasker_round(self.core)
        self.assertEqual(got, [f'm{i}' for i in range(20)])

    def test_a_foreign_subscriber_is_not_waited_for(self):
        """ a collector owned by another thread (the GUI's) drains itself: tasker_round does not wait for it """
        box = {}
        th = threading.Thread(target=lambda: box.update(sub=self.core.ui_events.subscribe(
            lambda kind, f: None, name='gui', kinds={'sysmsg'}, origin='local')))
        th.start()
        th.join()
        tasker_round(self.core)                         # the first call builds every snapshot (one per pass here)
        self.core.ui_events.publish('sysmsg', text='x', target='monitor')
        self.assertLess(tasker_round(self.core), 3)
        self.assertTrue(box['sub'].has_work())

    def test_endless_work_is_a_clear_error(self):
        """ a job that submits itself again in every pass: an AssertionError with what is left, not a hang """
        def again():
            self.core.ui_jobs.submit('again', again)
        self.core.ui_jobs.submit('again', again)
        with self.assertRaises(AssertionError) as cm:
            tasker_round(self.core, max_rounds=7)
        self.assertIn('after 7 passes', str(cm.exception))
        self.assertIn("'fast_jobs': 1", str(cm.exception))
        self.assertGreaterEqual(TASKER_ROUNDS_MAX, 100)


if __name__ == '__main__':
    unittest.main()
