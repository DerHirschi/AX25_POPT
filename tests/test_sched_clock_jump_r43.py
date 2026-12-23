"""Bug hunt R43 (KOORDINATION): the planner over a clock jump, through the real tasker (fake clock, 0.5 s ticks).
J-01 forward (NTP on a Pi without RTC, suspend > 10 min): no late burst, a date plan not twice, the plan goes on.
J-02 back 1 h: the tasker keeps ticking (before: nothing ran for an hour), the date that just ran is not repeated.
J-03 a run late by more than an interval (< 10 min): once, not again in the next minute.
J-04 small forward step (5 min): runs late once as before (counter-check).
J-05 connect script timers use the monotonic clock.
Live probe pi1 (R43):
J-06 an interval plan (IntervalRule, run by the planner): no late run after a jump forward, not silent for a
     day after a jump back.
J-07 a jump back leaves no false 'ok' record in the history (nothing was sent)."""
import inspect
import unittest

from schedule import planner as P
from schedule.plan_rules import IntervalRule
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

    def test_j07_back_jump_no_false_ok(self):
        rec = Recorder(FakeCfg([beacon('INT20', new_cfg(intervall=20))]), self.ts(2027, 3, 1, 9, 50))
        self.addCleanup(rec.stop)
        rec.run(60)
        rec.clock.t -= 90000
        with self.assertLogs('PoPT', 'WARNING'):
            rec.run(60)
        self.assertEqual(rec.log, [])
        self.assertEqual(rec.tasker.planner.history(), [])                # before: one 'ok' at the jump


class IntervalJumpTest(unittest.TestCase):
    def setUp(self):
        self.wall, self.mono = [1_800_000_000.0], [1000.0]
        self.pl = P.Planner(clock=lambda: self.wall[0], mono=lambda: self.mono[0])
        self.runs = []
        rule = IntervalRule(3600, lambda: self.wall[0])

        class Prov:
            source = 'grid'

            def entries(_s):
                return [dict(eid='grid:1', kind=P.KIND_BEACON, title='grid', rule=rule,
                             action=lambda spec, trig: self.runs.append(self.wall[0]) or (P.OK, ''))]
        self.rule = rule
        self.pl.register(Prov())
        self.pl.tick()

    def step(self, wall_by, n=1, mono_by=1.0):
        for _ in range(n):
            self.wall[0] += wall_by
            self.mono[0] += mono_by
            self.pl.tick()
            wall_by = 1.0

    def test_j06_forward_no_late_run(self):
        self.step(600)
        with self.assertLogs('PoPT', 'WARNING'):
            self.step(86400)
        self.step(1, n=5)
        self.assertEqual(self.runs, [])                                       # before: one at once
        self.assertAlmostEqual(self.rule.next_due() - self.wall[0], 3600 - 5, delta=2)

    def test_j06_back_not_silent(self):
        self.step(600)
        self.step(-90000)
        self.assertLess(self.rule.next_due() - self.wall[0], 3601)            # before: 26 h ahead
        self.step(3601, mono_by=3601)
        self.assertEqual(len(self.runs), 1)


if __name__ == '__main__':
    unittest.main()
