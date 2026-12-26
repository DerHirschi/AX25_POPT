"""F6 burst_spread_s (R43, KOORDINATION): planned radio sends on the same port come at least burst_spread_s
apart, so beacons, APRS beacons and forwards of one channel do not collide.
SP-01 tasker (real start functions, fake clock): beacon and APRS beacon due at once on port 1 -> 60 s apart.
SP-02 0 = off: both at once, as before.
SP-03 another port does not wait.
SP-04 planner-polled entries (CalendarRule) wait the same way; a run by hand is not held back.
SP-05 options: the dialog value goes into planner_cfg, clamped; a bad number keeps the old one."""
import unittest
from unittest import mock

from schedule import plan_view as M
from schedule import popt_sched_tasker
from schedule import planner as P
from schedule.plan_rules import CalendarRule
from schedule.popt_sched import getNew_schedule_config as new_cfg
from tests.test_schedule_golden import BerlinTZ, FakeCfg, Recorder, aprs_beacon, beacon


class TaskerSpreadTest(BerlinTZ):
    def run_plan(self, spread, aprs_ports=(1, 3)):
        conf = FakeCfg([beacon('BEACON', new_cfg(intervall=10))],
                       {'MD3XXX-10': aprs_beacon('MD3XXX-10', new_cfg(intervall=10), be_ports=list(aprs_ports))})
        # N178/1: the first APRS beacon goes 1 min after the start - here it is due with the beacon (one interval),
        # as before, since these tests are about the spread of two beacons due at once
        first = mock.patch.object(popt_sched_tasker, 'APRS_FIRST_BEACON_S', 600)
        first.start()
        self.addCleanup(first.stop)
        rec = Recorder(conf, self.ts(2027, 3, 1, 9, 55))
        self.addCleanup(rec.stop)
        pl = rec.tasker.planner
        pl._mono = lambda: rec.clock.t              # the fake clock also for the gap (the real one stands still)
        pl.set_cfg({'burst_spread_s': spread})
        rec.run(16 * 60)
        first = {}
        for t, kind, _key in rec.log:
            first.setdefault(kind, t)
        return first, rec

    def test_sp01_same_port_spread(self):
        first, _rec = self.run_plan(60)
        self.assertEqual(set(first), {'BEACON', 'APRS'})
        self.assertGreaterEqual(abs(first['APRS'] - first['BEACON']), 60)
        self.assertLess(abs(first['APRS'] - first['BEACON']), 63)

    def test_sp02_off_as_before(self):
        first, _rec = self.run_plan(0)
        self.assertLess(abs(first['APRS'] - first['BEACON']), 1.5)

    def test_sp03_other_port_does_not_wait(self):
        first, _rec = self.run_plan(60, aprs_ports=(3,))
        self.assertLess(abs(first['APRS'] - first['BEACON']), 1.5)


class Clock:
    def __init__(self, t):
        self.t = float(t)

    def __call__(self):
        return self.t


class PlannerSpreadTest(unittest.TestCase):
    def setUp(self):
        self.clock = Clock(1_800_000_000.0)
        self.pl = P.Planner(cfg={'burst_spread_s': 120}, clock=self.clock)
        self.calls = []

        def entry(eid, port):
            return dict(eid=eid, kind=P.KIND_BEACON, title=eid, port_ids=(port,),
                        rule=CalendarRule(new_cfg(intervall=10), self.clock),
                        action=lambda spec, trig: self.calls.append((self.clock.t, spec['eid'], trig)))

        class Prov:
            source = 'test'

            def entries(_s):
                return [entry('a', 1), entry('b', 1), entry('c', 2)]
        self.pl.register(Prov())

    def run_until(self, t, step=1.5):
        while self.clock.t < t:
            self.clock.t = min(t, self.clock.t + step)
            self.pl.tick()

    def test_sp04_planner_polled_wait(self):
        self.run_until(self.clock.t + 900)
        firsts = {}
        for t, eid, _trig in self.calls:
            firsts.setdefault(eid, t)
        self.assertGreaterEqual(firsts['b'] - firsts['a'], 120)       # same port: waits
        self.assertLess(abs(firsts['c'] - firsts['a']), 2)            # other port: no wait

    def test_sp04_gate_advances_waits_too(self):
        self.pl.set_cfg({'burst_spread_s': 120, 'gate_advances': True})
        self.run_until(self.clock.t + 900)
        firsts = {}
        for t, eid, _trig in self.calls:
            firsts.setdefault(eid, t)
        self.assertGreaterEqual(firsts['b'] - firsts['a'], 120)

    def test_sp04_by_hand_not_held(self):
        self.run_until(self.clock.t + 610)                            # 'a' ran just now on port 1
        n = len(self.calls)
        ok, _reason = self.pl.trigger_now('b', by='gui')
        self.assertTrue(ok)
        self.assertEqual(self.calls[n:][0][1:], ('b', 'manual:gui'))


class OptionsSpreadTest(unittest.TestCase):
    def test_sp05_options(self):
        self.assertEqual(M.options_from_cfg({'burst_spread_s': 45})['burst_spread_s'], 45)
        self.assertEqual(M.cfg_with_options({}, {'burst_spread_s': '90'})['burst_spread_s'], 90)
        self.assertEqual(M.cfg_with_options({}, {'burst_spread_s': 999})['burst_spread_s'], 300)
        self.assertEqual(M.cfg_with_options({'burst_spread_s': 30}, {'burst_spread_s': 'x'})['burst_spread_s'], 30)


if __name__ == '__main__':
    unittest.main()
