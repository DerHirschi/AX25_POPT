"""Bug hunt R42, decision KOORDINATION>SCHEDULER-11 (like cron):
F2: the first run of a plan with a date condition is the next matching date, the interval counts from then on.
F4: a time that summer time skips runs once, at the first valid minute after the gap (02:30 -> 03:00), in
PoPTSchedule (beacons, ...) and DailyRule alike (the automation 'time' rule does the same since da846f94)."""
import os
import time
import unittest
from datetime import datetime
from unittest import mock

from schedule import popt_sched
from schedule.plan_rules import DailyRule
from schedule.popt_sched import PoPTSchedule, wall_ts
from tests.test_schedule_must_fixes import new_cfg


def ts(*a):
    return datetime(*a).timestamp()


def make(conf, now_t):
    with mock.patch.object(popt_sched.time, 'time', return_value=now_t):
        return PoPTSchedule(conf)


def hm(t):
    return datetime.fromtimestamp(t).strftime('%d.%m. %H:%M')


class _Clock:
    def __init__(self, t):
        self.t = t

    def __call__(self):
        return self.t


@unittest.skipUnless(hasattr(time, 'tzset'), 'needs time.tzset')
class F2F4Test(unittest.TestCase):
    def setUp(self):
        old = os.environ.get('TZ')
        os.environ['TZ'] = 'Europe/Berlin'
        time.tzset()

        def back():
            if old is None:
                os.environ.pop('TZ', None)
            else:
                os.environ['TZ'] = old
            time.tzset()
        self.addCleanup(back)

    def test_f2_first_run_next_matching_date(self):
        s = make(new_cfg(intervall=60, minutes={0: True}), ts(2027, 1, 12, 10, 5))
        self.assertEqual(hm(s._next_run), '12.01. 11:00')                       # was 12:00
        s = make(new_cfg(intervall=120, hours={h: True for h in range(8, 21)}), ts(2027, 1, 12, 7, 0, 30))
        self.assertEqual(hm(s._next_run), '12.01. 08:00')                       # was 09:00
        # counter-check: after a run the interval counts as before
        s._last_trigger = s._next_run
        with mock.patch.object(popt_sched.time, 'time', return_value=s._next_run + 5):
            s._calc_next_run()
        self.assertEqual(hm(s._next_run), '12.01. 10:00')
        # counter-check: a plan without a date condition keeps 'now + interval'
        s = make(new_cfg(intervall=30), ts(2027, 1, 12, 10, 5))
        self.assertEqual(hm(s._next_run), '12.01. 10:35')

    def test_f2_no_burst_inside_an_open_window(self):
        """ F2 limit: a restart inside an open hour window (no minute raster) keeps now + interval, else every
        restart sends at once; outside the window the first run is the window's start (counter-check) """
        hours = {h: True for h in range(8, 21)}
        s = make(new_cfg(intervall=120, hours=hours), ts(2027, 1, 12, 8, 5))
        self.assertEqual(hm(s._next_run), '12.01. 10:05')
        s = make(new_cfg(intervall=120, hours=hours), ts(2027, 1, 12, 21, 5))
        self.assertEqual(hm(s._next_run), '13.01. 08:00')
        s = make(new_cfg(intervall=60, minutes={0: True}, hours=hours), ts(2027, 1, 12, 8, 5))
        self.assertEqual(hm(s._next_run), '12.01. 09:00')                       # minute raster: next slot

    def test_f4_gap_runs_right_after(self):
        self.assertEqual(hm(wall_ts(datetime(2027, 3, 28, 2, 30, 7))), '28.03. 03:00')
        self.assertEqual(datetime.fromtimestamp(wall_ts(datetime(2027, 3, 28, 2, 30, 7))).second, 7)
        self.assertEqual(wall_ts(datetime(2027, 3, 29, 2, 30)), ts(2027, 3, 29, 2, 30))    # normal day unchanged
        s = make(new_cfg(hours={2: True}, minutes={30: True}), ts(2027, 3, 28, 1, 0))
        self.assertEqual(hm(s._next_run), '28.03. 03:00')                       # was 03:30
        s._last_trigger = s._next_run
        with mock.patch.object(popt_sched.time, 'time', return_value=s._next_run + 2):
            s._calc_next_run()
        self.assertEqual(hm(s._next_run), '29.03. 02:30')                       # once that day
        rule = DailyRule('02:30', None, _Clock(ts(2027, 3, 27, 12, 0)))
        self.assertEqual(hm(rule.next_due()), '28.03. 03:00')                   # was skipped (29.03.)

    def test_f3_autumn_hour_once(self):
        """ F3 stays (decision): the doubled 02:xx hour runs a daily 02:30 once, the first one """
        s = make(new_cfg(hours={2: True}, minutes={30: True}), ts(2027, 10, 31, 1, 0))
        first = s._next_run
        s._last_trigger = first
        with mock.patch.object(popt_sched.time, 'time', return_value=first + 2):
            s._calc_next_run()
        self.assertEqual((hm(first), hm(s._next_run)), ('31.10. 02:30', '01.11. 02:30'))


if __name__ == '__main__':
    unittest.main()
