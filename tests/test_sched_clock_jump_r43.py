"""Bug hunt R43 (KOORDINATION): the planner over a clock jump, through the real tasker (fake clock, 0.5 s ticks).
J-01 forward (NTP on a Pi without RTC, suspend > 10 min): no late burst, a date plan not twice, the plan goes on.
J-02 back 1 h: the tasker keeps ticking (before: nothing ran for an hour), the date that just ran is not repeated.
J-03 a run late by more than an interval (< 10 min): once, not again in the next minute.
J-04 small forward step (5 min): runs late once as before (counter-check).
J-05 connect script timers use the monotonic clock."""
import inspect
import unittest

from schedule.popt_sched import getNew_schedule_config as new_cfg
from schedule.tasks import AutoConnTask
from tests.test_schedule_golden import BerlinTZ, FakeCfg, Recorder, beacon


def cfg():
    return FakeCfg([beacon('HOURLY', new_cfg(intervall=0, minutes={0: True})),
                    beacon('INT20', new_cfg(intervall=20)),
                    beacon('WIN', new_cfg(intervall=120, hours={h: True for h in range(8, 21)}))])


class ClockJumpTest(BerlinTZ):
    def jump(self, start, before_s, by, after_s, conf=None):
        rec = Recorder(conf or cfg(), start)
        self.addCleanup(rec.stop)
        rec.run(before_s)
        n0 = len(rec.log)
        rec.clock.t += by
        jumped = rec.clock.t
        with self.assertLogs('PoPT', 'WARNING'):
            rec.run(after_s)
        return [(round(t - jumped), key) for t, _k, key in rec.log[n0:]], jumped

    def test_j01_forward_no_burst_no_double(self):
        for by in (86400, self.ts(2027, 3, 12, 10, 5) - self.ts(2027, 3, 1, 10, 30)):     # 1 day; Pi: 11 days
            runs, jumped = self.jump(self.ts(2027, 3, 1, 9, 50), 40 * 60, by, 60 * 60)
            self.assertNotIn(0, [t for t, _k in runs[:1]], runs)                   # nothing sent at the jump
            self.assertEqual(len([k for _t, k in runs if k == 'WIN']), len(set(t for t, k in runs if k == 'WIN')))
            self.assertIn('INT20', [k for _t, k in runs])                           # the plan goes on (20 min)
            self.assertIn('HOURLY', [k for _t, k in runs])                          # next full hour

    def test_j02_back_keeps_ticking_no_repeat(self):
        runs, jumped = self.jump(self.ts(2027, 3, 1, 9, 50), 40 * 60, -3600, 100 * 60)
        int20 = [t for t, k in runs if k == 'INT20']
        self.assertTrue(int20 and int20[0] <= 21 * 60, runs)                       # before: first at +60 min
        hourly = [t for t, k in runs if k == 'HOURLY']
        self.assertEqual(len(hourly), 1, runs)                                      # 10:00 ran: not again
        self.assertLess(abs(hourly[0] - (self.ts(2027, 3, 1, 11, 0, 1) - jumped)), 2)

    def test_j03_late_more_than_an_interval_runs_once(self):
        conf = FakeCfg([beacon('W2', new_cfg(intervall=2, hours={h: True for h in range(8, 21)}))])
        rec = Recorder(conf, self.ts(2027, 3, 1, 9, 50))
        self.addCleanup(rec.stop)
        rec.run(300)
        n0 = len(rec.log)
        rec.clock.t += 6 * 60                                                       # 6 min stall
        rec.run(90)
        self.assertEqual(len(rec.log) - n0, 1, rec.log[n0:])                       # before: 2 (next minute)

    def test_j04_small_step_runs_late_once(self):
        rec = Recorder(cfg(), self.ts(2027, 3, 1, 9, 50))
        self.addCleanup(rec.stop)
        rec.run(40 * 60 - 60)                                                       # 10:29
        n0 = len(rec.log)
        rec.clock.t += 5 * 60                                                       # 10:34: INT20 (10:30) late
        rec.run(60)
        self.assertEqual([k for _t, _x, k in rec.log[n0:]], ['INT20'])

    def test_j05_connect_script_monotonic(self):
        src = inspect.getsource(AutoConnTask)
        self.assertNotIn('time.time()', src)
        self.assertIn('time.monotonic()', src)


if __name__ == '__main__':
    unittest.main()
