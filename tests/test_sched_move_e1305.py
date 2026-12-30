"""
E13.05 (blackbox B13): the offset ('move', second of the minute) of an interval beacon only worked when the plan
was made before that second - offset 0 and 30 sent in the same second. Now every run of a plain interval with an
offset is at offset + 1 (schedule/popt_sched._target_second), counted from the planned run (a round late keeps the
second). Offset 0 stays as it was (the gap from the moment the run was seen, tests/test_schedule_golden G-08).
"""
import unittest
from datetime import datetime

from schedule.popt_sched import PoPTSchedule
from schedule.sched_defaults import getNew_schedule_config


class Clock:
    def __init__(self, t):
        self.t = float(t)

    def __call__(self):
        return self.t


def _sec(ts):
    return datetime.fromtimestamp(ts).second


class MoveTest(unittest.TestCase):
    def plan(self, move, clock, minutes=10):
        conf = getNew_schedule_config(intervall=minutes, move_time=move)
        return PoPTSchedule(conf, clock=clock)

    def start(self, second):
        base = datetime(2026, 12, 30, 10, 0, 0).timestamp()
        return Clock(base + second)

    def test_offset_after_its_second(self):
        clock = self.start(45)                          # the plan is made at :45, after both targets
        a, b = self.plan(10, clock), self.plan(30, clock)
        self.assertEqual((_sec(a._next_run), _sec(b._next_run)), (11, 31))
        self.assertNotEqual(a._next_run, b._next_run)
        for plan in (a, b):
            self.assertGreaterEqual(plan._next_run - clock.t, 600)
            self.assertLess(plan._next_run - clock.t, 660)

    def test_runs_keep_the_second(self):
        clock = self.start(45)
        plan = self.plan(30, clock)
        for _ in range(5):
            clock.t = plan._next_run + 1.4              # a round a little late
            self.assertTrue(plan.is_schedule())
            self.assertEqual(_sec(plan._next_run), 31)
            self.assertAlmostEqual(plan._next_run - plan._last_trigger, 600, delta=0.01)

    def test_offset_0_as_before(self):
        """ no offset: the gap from the moment the run was seen, no second of its own (golden G-08) """
        clock = self.start(45)
        plan = self.plan(0, clock)
        self.assertEqual(plan._next_run - clock.t, 600)
        clock.t = plan._next_run + 1.4
        self.assertTrue(plan.is_schedule())
        self.assertAlmostEqual(plan._next_run - clock.t, 600, delta=0.01)

    def test_before_its_second_as_before(self):
        clock = self.start(5)
        plan = self.plan(30, clock)
        self.assertEqual(_sec(plan._next_run), 31)
        self.assertLess(plan._next_run - clock.t, 627)

    def test_first_run_at(self):
        clock = self.start(50)
        plan = self.plan(30, clock)
        self.assertTrue(plan.first_run_at(clock.t + 60))
        self.assertEqual(_sec(plan._next_run), 31)
        self.assertGreaterEqual(plan._next_run, clock.t + 60)

    def test_late_a_whole_interval_counts_from_now(self):
        clock = self.start(45)
        plan = self.plan(30, clock)
        clock.t = plan._next_run + 700
        self.assertTrue(plan.is_schedule())
        self.assertGreaterEqual(plan._next_run, clock.t + 600)
        self.assertEqual(_sec(plan._next_run), 31)


if __name__ == '__main__':
    unittest.main()
