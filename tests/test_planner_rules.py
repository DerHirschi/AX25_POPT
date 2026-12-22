import cli  # noqa: F401  (import order: avoids circular imports)
"""
PRIO 69 S1: time rules of the planner (schedule/plan_rules.py) and ids (schedule/plan_ids.py).
Matrix DEV-Scheduler/berichte/TESTMATRIX_S0_S2.md R-01..R-11, P-36. Dates in Europe/Berlin.
"""
import ast
import os
import random
import time
import unittest
from datetime import datetime

from schedule import plan_ids, plan_rules
from schedule.plan_rules import CalendarRule, DailyRule, IntervalRule, WindowRule
from schedule.popt_sched import PoPTSchedule, getNew_schedule_config as new_cfg

WD = ['MO', 'DI', 'MI', 'DO', 'FR', 'SA', 'SO']
HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)


class Clock:
    def __init__(self, t):
        self.t = float(t)

    def __call__(self):
        return self.t


class BerlinTZ(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not hasattr(time, 'tzset'):
            raise unittest.SkipTest('time.tzset() not available')
        cls._old_tz = os.environ.get('TZ')
        os.environ['TZ'] = 'Europe/Berlin'
        time.tzset()

    @classmethod
    def tearDownClass(cls):
        if cls._old_tz is None:
            os.environ.pop('TZ', None)
        else:
            os.environ['TZ'] = cls._old_tz
        time.tzset()

    @staticmethod
    def ts(*args):
        return datetime(*args).timestamp()


def random_plan(rng):
    conf = new_cfg(intervall=rng.choice([0, 0, 5, 30, 90]), move_time=rng.choice([0, 20, 58, 59]),
                   set_interval=rng.choice([True, False]))
    for key, values, k in (('minutes', list(range(60)), 4), ('hours', list(range(24)), 3), ('week_days', WD, 3),
                           ('month', list(range(1, 13)), 3), ('month_day', list(range(1, 32)), 3)):
        if rng.random() < 0.4:
            conf[key] = {v: True for v in rng.sample(values, rng.randint(1, k))}
    return conf


class CalendarRuleTest(BerlinTZ):
    def test_r01_same_dates_as_popt_schedule(self):
        """ R-01/R-05: the rule is PoPTSchedule with the planner's clock: same dates, also over runs """
        rng = random.Random(69)
        for _ in range(120):
            conf = random_plan(rng)
            start = self.ts(2027, rng.randint(1, 12), rng.randint(1, 28), rng.randint(0, 23), rng.randint(0, 59))
            clock = Clock(start)
            rule = CalendarRule(conf, clock)
            ref = PoPTSchedule(conf, clock=Clock(start))
            self.assertEqual(rule.next_due() or float('inf'), ref._next_run, conf)
            for _step in range(3):
                if rule.next_due() is None:
                    break
                clock.t = rule.next_due() + 0.7
                ref._clock = Clock(clock.t)
                self.assertEqual(rule.poll(clock.t), ref.is_schedule(), conf)
                self.assertEqual(rule.next_due() or float('inf'), ref._next_run, conf)

    def test_r02_impossible(self):
        rule = CalendarRule(new_cfg(month={2: True}, month_day={30: True}), Clock(self.ts(2027, 1, 1)))
        self.assertIsNone(rule.next_due())
        self.assertEqual(rule.next_kind(), plan_rules.KIND_IMPOSSIBLE)
        self.assertIsNone(rule.poll(self.ts(2030, 1, 1)))

    def test_not_due_and_window(self):
        clock = Clock(self.ts(2027, 3, 1, 10, 0, 0))
        rule = CalendarRule(new_cfg(intervall=10), clock)
        due = rule.next_due()
        clock.t = due - 1
        self.assertIsNone(rule.poll())
        rule.conf.update(window_from='22:00', window_to='02:00')
        clock.t = due
        self.assertIs(rule.poll(), False)                 # due, outside the window: skipped, moved on
        self.assertGreater(rule.next_due(), due)

    def test_float_repeat_min(self):
        """ the beacon settings write repeat_min as float """
        clock = Clock(self.ts(2027, 3, 1, 10, 0, 0))
        rule = CalendarRule(dict(new_cfg(), repeat_min=0.5), clock)
        self.assertEqual(rule.next_due(), self.ts(2027, 3, 1, 10, 0, 30))

    def test_restart(self):
        clock = Clock(self.ts(2027, 3, 1, 10, 0, 0))
        rule = CalendarRule(new_cfg(intervall=10), clock)
        clock.t = self.ts(2027, 3, 1, 10, 3, 0)
        rule.restart()
        self.assertEqual(rule.next_due(), self.ts(2027, 3, 1, 10, 13, 1))

    def test_r10_describe(self):
        c = Clock(self.ts(2027, 3, 1))
        self.assertEqual(CalendarRule(new_cfg(intervall=10, move_time=20), c).describe(), 'alle 10 min, +20 s')
        self.assertEqual(CalendarRule(new_cfg(week_days={'MO': True, 'DO': True}, hours={3: True},
                                              minutes={0: True}), c).describe(), 'Mo, Do, 03:00')
        self.assertEqual(CalendarRule(new_cfg(intervall=120), c).describe('en'), 'every 2 h')
        self.assertEqual(CalendarRule(new_cfg(), c).describe(), '–')


class IntervalRuleTest(BerlinTZ):
    def test_r06_grid_without_drift(self):
        start = self.ts(2027, 3, 1, 10, 0, 0)
        clock = Clock(start)
        rule = IntervalRule(600, clock, offset_s=20, anchor=start)
        self.assertEqual(rule.next_due(), start + 620)
        for k in range(1, 1001):
            due = rule.next_due()
            clock.t = due + 3                                  # late tick
            self.assertTrue(rule.poll())
            self.assertEqual(rule.next_due(), start + 20 + (k + 1) * 600)
        self.assertIsNone(rule.poll(rule.next_due() - 0.1))

    def test_r07_clock_jump(self):
        start = self.ts(2027, 3, 1, 10, 0, 0)
        rule = IntervalRule(600, Clock(start), anchor=start)
        self.assertTrue(rule.poll(start + 3600 * 2 + 5))       # 2 h later (sleep): once, then on the grid
        self.assertEqual(rule.next_due(), start + 3600 * 2 + 600)
        self.assertEqual(rule.describe(), 'alle 10 min')


class DailyWindowRuleTest(BerlinTZ):
    def test_r08_daily(self):
        rule = DailyRule('03:30', [0, 3], Clock(self.ts(2027, 3, 2, 12, 0)))       # Tuesday
        self.assertEqual(rule.next_due(), self.ts(2027, 3, 4, 3, 30))             # Thursday
        rule.advance(self.ts(2027, 3, 4, 3, 30))
        self.assertEqual(rule.next_due(), self.ts(2027, 3, 8, 3, 30))
        self.assertEqual(rule.describe(), 'Mo, Do 03:30')
        self.assertEqual(DailyRule('07:00', None, Clock(self.ts(2027, 3, 2))).describe(), 'täglich 07:00')

    def test_r08_dst(self):
        spring = DailyRule('02:30', None, Clock(self.ts(2027, 3, 27, 12, 0)))
        self.assertEqual(spring.next_due(), self.ts(2027, 3, 28, 3, 0))          # no 02:30: right after the gap (F4)
        spring.advance(spring.next_due())
        self.assertEqual(spring.next_due(), self.ts(2027, 3, 29, 2, 30))         # once that day, then as usual
        autumn = DailyRule('02:30', None, Clock(self.ts(2027, 10, 30, 12, 0)))
        first = autumn.next_due()
        self.assertEqual(datetime.fromtimestamp(first).strftime('%d %H:%M'), '31 02:30')
        autumn.advance(first)
        self.assertEqual(datetime.fromtimestamp(autumn.next_due()).strftime('%d %H:%M'), '01 02:30')

    def test_r08_bad_time(self):
        rule = DailyRule('25:99', None, Clock(self.ts(2027, 3, 2)))
        self.assertIsNone(rule.next_due())
        self.assertEqual(rule.next_kind(), plan_rules.KIND_IMPOSSIBLE)

    def test_r09_window(self):
        c = Clock(self.ts(2027, 3, 2, 12, 0))                                     # Tuesday 12:00
        self.assertEqual(WindowRule('22:00', '02:00', None, c).next_due(), self.ts(2027, 3, 2, 22, 0))
        c.t = self.ts(2027, 3, 3, 1, 0)                                           # open (started Tuesday)
        rule = WindowRule('22:00', '02:00', None, c)
        self.assertEqual(rule.next_due(), self.ts(2027, 3, 2, 22, 0))             # start of this window
        rule.advance(c.t + 600)
        self.assertEqual(rule.next_due(), self.ts(2027, 3, 2, 22, 0))             # stays while open
        rule.advance(self.ts(2027, 3, 3, 2, 0))                                   # closed at 02:00
        self.assertEqual(rule.next_due(), self.ts(2027, 3, 3, 22, 0))
        c.t = self.ts(2027, 3, 2, 23, 0)
        self.assertEqual(WindowRule('22:00', '02:00', None, c).next_due(), self.ts(2027, 3, 2, 22, 0))
        self.assertEqual(WindowRule('00:00', '00:00', [5], Clock(self.ts(2027, 3, 6, 12))).next_due(),
                         self.ts(2027, 3, 6, 0, 0))                               # whole Saturday, open
        self.assertEqual(WindowRule('22:00', '02:00', [4], Clock(self.ts(2027, 3, 2, 12))).next_due(),
                         self.ts(2027, 3, 5, 22, 0))                              # Friday
        self.assertEqual(WindowRule('00:00', '00:00', [5], Clock(self.ts(2027, 3, 2, 12))).next_due(),
                         self.ts(2027, 3, 6, 0, 0))                               # whole Saturday
        self.assertIsNone(WindowRule('x', '02:00', None, c).next_due())


class IdsTest(unittest.TestCase):
    def test_beacon_key_same_as_automation(self):
        from automation.manager import beacon_key
        conf = {'port_id': 2, 'own_call': 'md1xxx', 'dest_call': 'beacon'}
        self.assertEqual(plan_ids.beacon_key(conf), beacon_key(conf))
        self.assertEqual(plan_ids.beacon_eid(conf), 'beacon:2:MD1XXX>BEACON')

    def test_automail_eids_stable(self):
        tasks = [{'msg_conf': {'subject': 'Wetter'}}, {'msg_conf': {'subject': 'Info'}},
                 {'msg_conf': {'subject': 'Wetter'}}]
        eids = plan_ids.automail_eids(tasks)
        self.assertEqual(eids[2], eids[0] + '#2')
        self.assertEqual(plan_ids.automail_eids(tasks[1:2]), eids[1:2])            # no index in the id
        self.assertEqual(len(set(eids)), 3)

    def test_r11_conf_hash(self):
        a = {'hours': {3: True, 1: True}, 'repeat_min': 10}
        b = {'repeat_min': 10, 'hours': {1: True, 3: True}}
        self.assertEqual(plan_ids.conf_hash(a), plan_ids.conf_hash(b))
        self.assertNotEqual(plan_ids.conf_hash(a), plan_ids.conf_hash(dict(a, repeat_min=11)))
        self.assertEqual(plan_ids.conf_hash({1: 'x'}), plan_ids.conf_hash({'1': 'x'}))

    def test_p36_import_direction(self):
        """ plan_ids imports nothing from automation; automation.rules nothing from schedule """
        def imports(rel):
            with open(os.path.join(ROOT, rel), encoding='utf-8') as fh:
                tree = ast.parse(fh.read())
            names = set()
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    names.update(a.name for a in node.names)
                elif isinstance(node, ast.ImportFrom) and node.module:
                    names.add(node.module)
            return names
        self.assertFalse([n for n in imports('schedule/plan_ids.py') if n.startswith(('automation', 'schedule'))])
        self.assertFalse([n for n in imports('automation/rules.py') if n.startswith('schedule')])
        self.assertFalse([n for n in imports('schedule/plan_rules.py') if n.startswith('automation.manager')])


if __name__ == '__main__':
    unittest.main()
