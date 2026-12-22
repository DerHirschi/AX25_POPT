"""Hunt R42: a wall clock jump back (NTP, a Pi without RTC) recalculates the plan; before, a beacon stayed silent
as long as the jump. Small steps (< CLOCK_BACK_SLACK_S) change nothing."""
import cli  # noqa: F401  (import order: avoids circular imports)
import unittest

from schedule import popt_sched
from schedule.plan_rules import CalendarRule
from schedule.popt_sched import getNew_schedule_config as new_cfg
from tests.log_assert import assert_no_logs
from tests.test_planner_core import T0, _Base


class ClockBackTest(_Base):
    def _runs(self, conf, jump_at, jump, until):
        self.prov.add('a', plan=conf)
        self.pl.register(self.prov)
        self.run_until(T0 + jump_at)
        self.clock.t += jump
        with self.assertLogs('PoPT', 'WARNING'):
            self.run_until(self.clock.t + until)
        return [t for t, _eid, _trig in self.prov.calls]

    def test_cj01_interval_one_day_back(self):
        runs = self._runs(new_cfg(intervall=10), 25 * 60, -86400, 30 * 60)
        after = [t for t in runs if t < T0]
        self.assertGreaterEqual(len(after), 2)               # every 10 min again at once, not after one day
        self.assertLess(after[0] - (T0 + 25 * 60 - 86400), 11 * 60)

    def test_cj02_planner_tick_path(self):
        """ the planner reads next_due before poll: the check runs in the tick """
        runs = self._runs(new_cfg(intervall=10), 25 * 60, -3600, 20 * 60)
        self.assertGreaterEqual(len([t for t in runs if t < T0 + 25 * 60 - 1]), 2 + 1)   # before: 2 only

    def test_cj03_small_step_and_forward_unchanged(self):
        t = [T0]
        rule = CalendarRule(new_cfg(intervall=10), lambda: t[0])
        due = rule.next_due()
        t[0] -= popt_sched.CLOCK_BACK_SLACK_S - 1
        with assert_no_logs(self, 'PoPT', 'WARNING'):
            self.assertFalse(rule.check_clock())
        t[0] += 3600
        self.assertFalse(rule.check_clock())
        self.assertEqual(rule.next_due(), due)


if __name__ == '__main__':
    unittest.main()
