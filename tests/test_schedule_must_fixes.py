import cli  # noqa: F401  (import order: avoids circular imports)
"""
DEV-Scheduler, MUSS fixes (KOORDINATION>SCHEDULER-1):
S-01 task queue under a lock, run on a copy; S-02 calendar search without the minute loop (same
dates as before, impossible plans end with a log); S-03 offset 59 runs at second 59; S-04 manual
start runs the task of its own type.
"""
import os
import random
import threading
import time
import unittest
from datetime import datetime, timedelta
from unittest import mock

from cfg.constant import TASK_TYP_BEACON, TASK_TYP_FWD, TASK_TYP_MAIL, TASK_TYP_APRS_BEACON
from fnc.str_fnc import get_weekDay_fm_dt
from schedule import popt_sched
from schedule.popt_sched import PoPTSchedule, getNew_schedule_config as new_cfg
from schedule import popt_sched_tasker

WD = ['MO', 'DI', 'MI', 'DO', 'FR', 'SA', 'SO']


def ts(*args):
    return datetime(*args).timestamp()


def ref_wall_ts(cand: datetime) -> float:
    """ reference of F4 (hunt R42, KOORDINATION>SCHEDULER-11): a wall time in the summer time gap is due at the
    first minute after the gap that exists (minute by minute, independent of popt_sched.wall_ts) """
    probe = cand
    while True:
        back = datetime.fromtimestamp(probe.timestamp())
        if (back.hour, back.minute) == (probe.hour, probe.minute):
            return probe.timestamp() if probe is cand else probe.replace(second=0).timestamp() + cand.second
        probe = probe.replace(second=0) + timedelta(minutes=1)


def ref_in_window(sched, dt) -> bool:
    c = sched.conf
    return not ((sched._month_en and not c['month'].get(dt.month, False))
                or (sched._month_day_en and not c['month_day'].get(dt.day, False))
                or (sched._weekDay_en and not c['week_days'].get(get_weekDay_fm_dt(dt.weekday()), False))
                or (sched._hour_en and not c['hours'].get(dt.hour, False)))


def old_next_run(sched: PoPTSchedule, now_t: float, initial=True):
    """ reference: the calendar part of _calc_next_run before the fix (minute by minute). Since the bug hunt R42
    (KOORDINATION>SCHEDULER-11) with two decided changes: F2, the first run is the next matching date (no
    'now + interval' first); F4, a time in the summer time gap is due right after the gap (ref_wall_ts). """
    rep_min = sched.conf.get('repeat_min', 0)
    target_sec = sched.conf.get('move', 0) + 1
    if sched._last_trigger > 0.0:
        earliest = max(now_t, sched._last_trigger + rep_min * 60)
        next_min_ts = (datetime.fromtimestamp(sched._last_trigger)
                       .replace(second=0, microsecond=0) + timedelta(minutes=1)).timestamp()
        earliest = max(earliest, next_min_ts)
    elif initial and not sched._min_en and ref_in_window(sched, datetime.fromtimestamp(now_t)):
        earliest = now_t + max(rep_min * 60, 0)                 # F2 limit: inside an open window as before
    else:
        earliest = now_t
    dt = datetime.fromtimestamp(earliest).replace(second=0, microsecond=0)
    for _ in range(1051200):
        if sched._month_en and not sched.conf['month'].get(dt.month, False):
            dt += timedelta(minutes=1)
            continue
        if sched._month_day_en and not sched.conf['month_day'].get(dt.day, False):
            dt += timedelta(minutes=1)
            continue
        if sched._weekDay_en and not sched.conf['week_days'].get(get_weekDay_fm_dt(dt.weekday()), False):
            dt += timedelta(minutes=1)
            continue
        if sched._hour_en and not sched.conf['hours'].get(dt.hour, False):
            dt += timedelta(minutes=1)
            continue
        if sched._min_en and not sched.conf['minutes'].get(dt.minute, False):
            dt += timedelta(minutes=1)
            continue
        cand_ts = ref_wall_ts(dt.replace(second=target_sec))
        if cand_ts >= earliest:
            return cand_ts
        dt += timedelta(minutes=1)
    return float('inf')


def make(conf, now_t):
    with mock.patch.object(popt_sched.time, 'time', return_value=now_t):
        return PoPTSchedule(conf)


def pick(rng, values, k_max):
    return {v: True for v in rng.sample(values, rng.randint(1, k_max))}


class CalendarSearchTest(unittest.TestCase):
    """ S-02 """

    def test_same_dates_as_before(self):
        rng = random.Random(4711)
        start = ts(2026, 1, 1)
        for i in range(150):
            kw = {'move_time': rng.choice([0, 5, 30, 57])}
            if rng.random() < 0.3:
                kw['intervall'] = rng.choice([1, 10, 60])
            if rng.random() < 0.5:
                kw['minutes'] = pick(rng, list(range(0, 60, 5)), 4)
            if rng.random() < 0.5:
                kw['hours'] = pick(rng, list(range(24)), 5)
            if rng.random() < 0.4:
                kw['week_days'] = pick(rng, WD, 3)
            if rng.random() < 0.3:
                kw['month'] = pick(rng, list(range(1, 13)), 6)
            if rng.random() < 0.3:
                kw['month_day'] = pick(rng, list(range(1, 29)), 8)
            if not set(kw) & {'minutes', 'hours', 'week_days', 'month', 'month_day'}:
                kw['hours'] = {3: True}             # the reference covers the calendar part
            now_t = start + rng.randint(0, 365 * 86400) + rng.random()
            s = make(new_cfg(**kw), now_t)
            self.assertEqual(s._next_run, old_next_run(s, now_t), (i, kw, now_t))
            # after a trigger: next date from the last one
            s._last_trigger = s._next_run
            later = s._next_run + rng.randint(0, 120)
            with mock.patch.object(popt_sched.time, 'time', return_value=later):
                s._calc_next_run()
            self.assertEqual(s._next_run, old_next_run(s, later), (i, kw, 'after trigger'))

    @unittest.skipUnless(hasattr(time, 'tzset'), 'needs time.tzset')
    def test_same_dates_on_dst_days(self):
        old_tz = os.environ.get('TZ')
        os.environ['TZ'] = 'Europe/Berlin'
        time.tzset()
        try:
            confs = [new_cfg(hours={2: True}, minutes={30: True}),
                     new_cfg(minutes={0: True, 30: True}),
                     new_cfg(hours={1: True, 2: True, 3: True}),
                     new_cfg(intervall=10, hours={2: True})]
            for day in ((2026, 3, 29), (2026, 10, 25)):
                for h in range(0, 4):
                    for m in (0, 29, 45):
                        now_t = ts(*day, h, m) if (day[1], h) != (3, 2) else ts(*day, 1, 59)
                        for conf in confs:
                            s = make(dict(conf), now_t)
                            self.assertEqual(s._next_run, old_next_run(s, now_t), (day, h, m, conf))
            # second pass of the repeated hour (fold) in autumn
            now_t = ts(2026, 10, 25, 0, 0) + 3 * 3600 + 15 * 60     # 02:15 CET (second 02:15)
            s = make(new_cfg(minutes={30: True}), now_t)
            self.assertEqual(s._next_run, old_next_run(s, now_t))
        finally:
            if old_tz is None:
                del os.environ['TZ']
            else:
                os.environ['TZ'] = old_tz
            time.tzset()

    def test_impossible_date_is_fast_and_logged(self):
        with self.assertLogs(popt_sched.logger, 'WARNING') as log:
            t0 = time.perf_counter()
            s = make(new_cfg(month={2: True}, month_day={30: True, 31: True}), ts(2026, 12, 21, 1, 0))
            self.assertLess(time.perf_counter() - t0, 0.05)
        self.assertEqual(s._next_run, float('inf'))
        self.assertFalse(s.is_schedule())
        self.assertIn('never meet', log.output[0])

    def test_leap_day(self):
        t0 = time.perf_counter()
        s = make(new_cfg(month={2: True}, month_day={29: True}, hours={0: True}, minutes={0: True}),
                 ts(2028, 3, 1, 0, 0))
        self.assertLess(time.perf_counter() - t0, 0.05)
        self.assertEqual(s._next_run, ts(2032, 2, 29, 0, 0, 1))     # before: beyond 2 years -> never

    def test_leap_day_on_a_week_day(self):
        s = make(new_cfg(month={2: True}, month_day={29: True}, week_days={'MO': True}, hours={0: True},
                         minutes={0: True}), ts(2026, 12, 21, 1, 0))
        self.assertEqual(datetime.fromtimestamp(s._next_run), datetime(2044, 2, 29, 0, 0, 1))

    def test_no_date_cond_unchanged(self):
        now_t = ts(2026, 12, 21, 1, 0, 30)
        s = make(new_cfg(intervall=10, move_time=20), now_t)
        self.assertEqual(s._next_run, ts(2026, 12, 21, 1, 11, 21))  # E13.05: second 30 > 21 -> the next :21
        self.assertEqual(make(new_cfg(), now_t)._next_run, float('inf'))


class OffsetTest(unittest.TestCase):
    """ S-03 """

    def test_target_second(self):
        self.assertEqual([PoPTSchedule._target_second(m) for m in (0, 20, 57, 58, 59, 99, -3, 'x')],
                         [1, 21, 58, 59, 59, 59, 1, 1])

    def test_offset_59_runs(self):
        now_t = ts(2026, 12, 21, 1, 0, 0)
        s = make(new_cfg(move_time=59, minutes={5: True}), now_t)
        self.assertEqual(s._next_run, ts(2026, 12, 21, 1, 5, 59))
        s = make(new_cfg(intervall=10, move_time=59), now_t)
        self.assertEqual(s._next_run, ts(2026, 12, 21, 1, 10, 59))


class FakeCfg:
    def __init__(self, beacons=None):
        self.beacons = beacons or []

    def get_Beacon_tasks(self):
        return list(self.beacons)

    def get_APRS_beacon_cfg(self):
        return {}

    def get_BBS_AutoMail_cfg(self):
        return []

    def get_guiPARM_main_param_by_key(self, key):
        return True


def beacon(n):
    return {'task_typ': TASK_TYP_BEACON, 'port_id': 0, 'is_enabled': True, 'typ': 'Text',
            'own_call': 'MD1XXX', 'dest_call': f'BEACON{n}', 'via_calls': [], 'text': 'x',
            'scheduler_cfg': new_cfg(intervall=10)}


class _TaskerBase(unittest.TestCase):
    def setUp(self):
        self.cfg = FakeCfg([beacon(i) for i in range(5)])
        p = mock.patch.object(popt_sched_tasker, 'POPT_CFG', self.cfg)
        p.start()
        self.addCleanup(p.stop)
        self.tasker = popt_sched_tasker.PoPTSchedule_Tasker(mock.Mock())


class TaskerTest(_TaskerBase):
    def test_queue_change_while_running(self):
        """ S-01: a reinit (other thread) during a run does not make the run skip tasks """
        seen = []

        def run(conf, sched=None):
            seen.append(conf['dest_call'])
            if len(seen) == 1:
                self.tasker.reinit_beacon_tasks()

        self.tasker._scheduled_tasks[TASK_TYP_BEACON] = run
        self.tasker._scheduler_task()
        self.assertEqual(seen, [f'BEACON{i}' for i in range(5)])
        self.assertEqual(len(self.tasker._tasks_snapshot()), 5)

    def test_reinit_from_threads(self):
        """ S-01: many reinits from other threads while the core runs the queue """
        errors, stop = [], threading.Event()
        self.tasker._scheduled_tasks[TASK_TYP_BEACON] = lambda conf, sched=None: None

        def other():
            try:
                while not stop.is_set():
                    self.tasker.reinit_beacon_tasks()
            except Exception as ex:             # pragma: no cover - the failure we test for
                errors.append(ex)

        threads = [threading.Thread(target=other) for _ in range(3)]
        for th in threads:
            th.start()
        try:
            for _ in range(300):
                self.tasker._scheduler_task()
                self.assertEqual(len(self.tasker._tasks_snapshot()), 5)
        finally:
            stop.set()
            for th in threads:
                th.join(5)
        self.assertEqual(errors, [])

    def test_del_by_typ_without_typ(self):
        self.tasker.insert_scheduler_Task(new_cfg(), {'dest_call': 'X'})
        self.tasker.del_scheduler_Task_by_Typ(TASK_TYP_BEACON)
        self.assertEqual(len(self.tasker._tasks_snapshot()), 1)


class ManualStartTest(_TaskerBase):
    """ S-04 """

    def test_manual_start_runs_own_type(self):
        calls = []
        for typ in (TASK_TYP_BEACON, TASK_TYP_FWD, TASK_TYP_MAIL, TASK_TYP_APRS_BEACON):
            self.tasker._scheduled_tasks[typ] = (lambda t: lambda conf, sched=None: calls.append(t) or t)(typ)
        fwd = {'task_typ': TASK_TYP_FWD, 'dest_call': 'MD2BBS'}
        mail = {'task_typ': TASK_TYP_MAIL, 'msg_conf': {'subject': 'x'}}
        self.tasker.insert_scheduler_Task(new_cfg(), fwd)
        self.tasker.insert_scheduler_Task(new_cfg(), mail)
        self.assertEqual(self.tasker.start_scheduler_Task_manual(dict(self.cfg.beacons[2])), TASK_TYP_BEACON)
        self.assertEqual(self.tasker.start_scheduler_Task_manual(dict(fwd)), TASK_TYP_FWD)
        self.assertEqual(self.tasker.start_scheduler_Task_manual(dict(mail)), TASK_TYP_MAIL)
        self.assertEqual(calls, [TASK_TYP_BEACON, TASK_TYP_FWD, TASK_TYP_MAIL])
        self.assertIsNone(self.tasker.start_scheduler_Task_manual({'task_typ': TASK_TYP_FWD, 'dest_call': 'NO'}))

    def test_manual_fwd_starts_autoconn(self):
        fwd = {'task_typ': TASK_TYP_FWD, 'dest_call': 'MD2BBS', 'max_conn': 1}
        self.tasker.insert_scheduler_Task(new_cfg(), fwd)
        with mock.patch.object(popt_sched_tasker, 'AutoConnTask') as act:
            act.return_value.state_id, act.return_value.e = 1, False
            self.assertIs(self.tasker.start_scheduler_Task_manual(dict(fwd)), act.return_value)
        self.assertIn('MD2BBS', self.tasker.auto_connections)

    def test_manual_beacon_sends_beacon_not_connect(self):
        with mock.patch.object(popt_sched_tasker, 'AutoConnTask') as act, \
                mock.patch.object(popt_sched_tasker, 'BeaconTask') as bt:
            self.tasker.start_scheduler_Task_manual(dict(self.cfg.beacons[0]))
        act.assert_not_called()
        bt.return_value.send_it.assert_called_once()


if __name__ == '__main__':
    unittest.main()
