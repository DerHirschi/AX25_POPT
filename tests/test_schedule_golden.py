import cli  # noqa: F401  (import order: avoids circular imports)
"""
DEV-Scheduler S0 (KOORDINATION, R28 candidate): characterization tests of the scheduler as it is
after the MUSS fixes (ai-dev 2.127.43). They change nothing; they pin today's behaviour, also the
odd parts (interval drift, offset not held, gated tasks do not advance), so that the planner core
(S1/S2) can prove it sends at the very same times. Matrix: DEV-Scheduler/berichte/TESTMATRIX_S0_S2.md
G-03, G-05..G-08, G-10..G-12, G-15.

The 48 h runs compare with tests/schedule_golden_48h.json. A deliberate change of the send times
writes a new snapshot (POPT_UPDATE_GOLDEN=1) in the same commit and names the reason.
Example data only: MD<n>XXX calls.
"""
import json
import os
import time
import unittest
from datetime import datetime
from unittest import mock

from cfg.constant import TASK_TYP_BEACON, TASK_TYP_FWD, TASK_TYP_MAIL
from schedule import popt_sched
from schedule import popt_sched_tasker
from schedule.popt_sched import PoPTSchedule, getNew_schedule_config as new_cfg

GOLDEN = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'schedule_golden_48h.json')
INF = float('inf')


class FakeTime:
    """ stands in for the module 'time' of popt_sched / popt_sched_tasker """

    def __init__(self, t):
        self.t = float(t)

    def time(self):
        return self.t


class BerlinTZ(unittest.TestCase):
    """ all dates are local wall time in Europe/Berlin (DST days included) """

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
    def ts(*args, frac=0.0):
        return datetime(*args).timestamp() + frac

    @staticmethod
    def fmt(t):
        return 'inf' if t == INF else datetime.fromtimestamp(t).strftime('%Y-%m-%d %H:%M:%S.%f')

    def make(self, conf, now):
        with mock.patch.object(popt_sched, 'time', FakeTime(now)):
            return PoPTSchedule(conf)

    def next_of(self, conf, now):
        return self.fmt(self.make(conf, now)._next_run)

    def fire(self, sched, now):
        """ is_schedule() at 'now' -> (result, next run) """
        with mock.patch.object(popt_sched, 'time', FakeTime(now)):
            res = sched.is_schedule()
        return res, self.fmt(sched._next_run)


class CalendarGoldenTest(BerlinTZ):
    NYE = (2026, 12, 31, 23, 59, 30)        # Thursday
    TUE = (2026, 12, 22, 10, 0, 5)          # Tuesday, + 0.25 s

    def test_g03_day_31_in_short_months(self):
        """ G-03: 31. in a month with 30 days never comes; with May it does """
        now = self.ts(*self.NYE)
        for m in (4, 6, 9, 11):
            with self.assertLogs('PoPT', 'WARNING'):
                self.assertEqual(self.next_of(new_cfg(month={m: True}, month_day={31: True}), now), 'inf', m)
        with self.assertLogs('PoPT', 'WARNING'):
            self.assertEqual(self.next_of(new_cfg(month={4: True, 6: True, 9: True, 11: True},
                                                  month_day={31: True}), now), 'inf')
        self.assertEqual(self.next_of(new_cfg(month={4: True, 5: True}, month_day={31: True}), now),
                         '2027-05-31 00:00:01.000000')

    def test_g05_year_wrap(self):
        now = self.ts(*self.NYE)
        self.assertEqual(self.next_of(new_cfg(hours={0: True}, minutes={0: True}), now),
                         '2027-01-01 00:00:01.000000')
        self.assertEqual(self.next_of(new_cfg(month={1: True}, month_day={1: True}), now),
                         '2027-01-01 00:00:01.000000')
        self.assertEqual(self.next_of(new_cfg(month={1: True}, month_day={1: True}), self.ts(*self.TUE, frac=.25)),
                         '2027-01-01 00:00:01.000000')

    def test_g06_week_days_only_runs_every_minute(self):
        """ G-06: only week days set -> from 00:00 every minute of that day (repeat_min sets the gap) """
        conf = new_cfg(week_days={'MO': True, 'DO': True})
        s = self.make(conf, self.ts(*self.TUE, frac=.25))
        self.assertEqual(self.fmt(s._next_run), '2026-12-24 00:00:01.000000')
        first = s._next_run
        self.assertEqual(self.fire(s, first), (True, '2026-12-24 00:01:01.000000'))
        s = self.make(conf, self.ts(*self.TUE, frac=.25))
        self.assertEqual(self.fire(s, first + 40), (True, '2026-12-24 00:01:01.000000'))
        s = self.make(new_cfg(intervall=60, week_days={'MO': True, 'DO': True}), self.ts(*self.TUE, frac=.25))
        self.assertEqual(self.fmt(s._next_run), '2026-12-24 00:00:01.000000')
        self.assertEqual(self.fire(s, s._next_run), (True, '2026-12-24 01:00:01.000000'))
        s = self.make(conf, self.ts(*self.NYE))
        self.assertEqual(self.fmt(s._next_run), '2027-01-04 00:00:01.000000')

    def test_g07_empty_plan_never_runs(self):
        for now in (self.ts(*self.NYE), self.ts(*self.TUE, frac=.25)):
            s = self.make(new_cfg(), now)
            self.assertEqual(s._next_run, INF)
            self.assertEqual(self.fire(s, now + 86400), (False, 'inf'))
            s = self.make(new_cfg(intervall=0, move_time=20, set_interval=False), now)
            self.assertEqual(s._next_run, INF)

    def test_g07_set_interval_has_no_effect_on_hour_plans(self):
        """ the first run of an hour plan is the next matching minute, with or without set_interval """
        now = self.ts(*self.TUE, frac=.25)
        for conf in (new_cfg(hours={3: True}, set_interval=False),
                     new_cfg(intervall=5, hours={3: True}, set_interval=True),
                     new_cfg(intervall=5, hours={3: True}, set_interval=False)):
            self.assertEqual(self.next_of(conf, now), '2026-12-23 03:00:01.000000')


class IntervalGoldenTest(BerlinTZ):
    """ G-08: pure interval. The gap counts from the moment the run was seen (drift), and the fraction of the
    start second stays. E13.05: an offset (move > 0) always lands on its second, counted from the planned run
    (before: only kept if the new second was below it). """
    NOW = (2026, 12, 22, 10, 0, 5)

    def test_first_run(self):
        now = self.ts(*self.NOW, frac=.25)
        self.assertEqual(self.next_of(new_cfg(intervall=10), now), '2026-12-22 10:10:05.250000')
        self.assertEqual(self.next_of(new_cfg(intervall=10, move_time=20), now), '2026-12-22 10:10:21.250000')
        nye = self.ts(2026, 12, 31, 23, 59, 30)
        self.assertEqual(self.next_of(new_cfg(intervall=10), nye), '2027-01-01 00:09:30.000000')
        self.assertEqual(self.next_of(new_cfg(intervall=10, move_time=20), nye), '2027-01-01 00:10:21.000000')
        self.assertEqual(self.next_of(new_cfg(intervall=10, set_interval=False), now), '2026-12-22 10:10:05.250000')

    def test_drift(self):
        cases = (
            (new_cfg(intervall=10), 0, '2026-12-22 10:20:05.250000'),
            (new_cfg(intervall=10), 1.2, '2026-12-22 10:20:06.450000'),
            (new_cfg(intervall=10), 40, '2026-12-22 10:20:45.250000'),
            (new_cfg(intervall=10, move_time=20), 0, '2026-12-22 10:20:21.250000'),
            (new_cfg(intervall=10, move_time=20), 1.2, '2026-12-22 10:20:21.250000'),   # E13.05: no drift
            (new_cfg(intervall=10, move_time=20), 40, '2026-12-22 10:20:21.250000'),
        )
        for conf, late, expect in cases:
            s = self.make(conf, self.ts(*self.NOW, frac=.25))
            self.assertEqual(self.fire(s, s._next_run + late), (True, expect), (conf['move'], late))

    def test_not_due_yet(self):
        s = self.make(new_cfg(intervall=10), self.ts(*self.NOW, frac=.25))
        nxt = self.fmt(s._next_run)
        self.assertEqual(self.fire(s, s._next_run - 0.5), (False, nxt))

    def test_manual_trigger_restarts_the_gap(self):
        s = self.make(new_cfg(intervall=10), self.ts(*self.NOW, frac=.25))
        with mock.patch.object(popt_sched, 'time', FakeTime(self.ts(2026, 12, 22, 10, 3, 0))):
            s.manual_trigger()
        self.assertEqual(self.fmt(s._next_run), '2026-12-22 10:13:01.000000')


class WindowGoldenTest(BerlinTZ):
    """ G-10: time window over midnight; outside it a due run is skipped, but the plan advances """

    def test_is_active(self):
        s = self.make(new_cfg(intervall=10), self.ts(2026, 12, 22, 10, 0, 0))
        s.conf.update(window_from='22:00', window_to='02:00')
        expect = {(21, 59): False, (22, 0): True, (23, 30): True, (0, 0): True, (1, 59): True, (2, 0): False}
        for (h, m), active in expect.items():
            self.assertEqual(s.is_active(datetime(2026, 12, 22, h, m)), active, (h, m))
        s.conf['window_days'] = [1]           # Tuesday: the part after midnight belongs to Tuesday
        self.assertTrue(s.is_active(datetime(2026, 12, 22, 23, 0)))
        self.assertTrue(s.is_active(datetime(2026, 12, 23, 1, 0)))
        self.assertFalse(s.is_active(datetime(2026, 12, 22, 1, 0)))

    def test_skipped_outside_but_advances(self):
        s = self.make(new_cfg(intervall=10), self.ts(2026, 12, 22, 10, 0, 0))
        s.conf.update(window_from='22:00', window_to='02:00')
        due = s._next_run
        with mock.patch.object(popt_sched, 'datetime', wraps=datetime) as dt:
            dt.now.return_value = datetime(2026, 12, 22, 10, 10, 1)
            dt.fromtimestamp.side_effect = datetime.fromtimestamp
            self.assertEqual(self.fire(s, due), (False, '2026-12-22 10:20:01.000000'))


class FakeCfg:
    def __init__(self, beacons=(), aprs=None, mails=(), beacon_switch=True):
        self.beacons, self.aprs, self.mails = list(beacons), dict(aprs or {}), list(mails)
        self.beacon_switch = beacon_switch

    def get_Beacon_tasks(self):
        return self.beacons

    def get_APRS_beacon_cfg(self):
        return self.aprs

    def get_BBS_AutoMail_cfg(self):
        return self.mails

    def get_guiPARM_main_param_by_key(self, key):
        return self.beacon_switch if key == 'gui_cfg_beacon' else None


def beacon(dest, sched, **kw):
    conf = {'task_typ': TASK_TYP_BEACON, 'port_id': 1, 'is_enabled': True, 'typ': 'Text',
            'own_call': 'MD1XXX', 'dest_call': dest, 'via_calls': [], 'text': 'x', 'scheduler_cfg': sched}
    conf.update(kw)
    return conf


def aprs_beacon(call, sched, **kw):
    conf = {'be_enabled': True, 'be_from': call, 'be_ports': [1, 3], 'be_scheduler_cfg': sched}
    conf.update(kw)
    return conf


def fwd(dest, sched, **kw):
    conf = {'task_typ': TASK_TYP_FWD, 'port_id': 2, 'own_call': 'MD1XXX', 'dest_call': dest,
            'via_calls': [], 'max_conn': 1}
    conf.update(kw)
    return conf, sched


def mail(subject, sched):
    return {'task_typ': TASK_TYP_MAIL, 'msg_conf': {'subject': subject, 'to': 'MD5XXX@MD2BBS'},
            'scheduler_cfg': sched}


class Recorder:
    """ the tasker with fake clock and fake task classes; records (time, kind, key) of each start """

    def __init__(self, cfg, start, fwds=()):
        self.clock = FakeTime(start)
        self.log = []
        self._patches = [
            mock.patch.object(popt_sched, 'time', self.clock),
            mock.patch.object(popt_sched_tasker, 'time', self.clock),
            mock.patch.object(popt_sched_tasker, 'POPT_CFG', cfg),
            mock.patch.object(popt_sched_tasker, 'BeaconTask', side_effect=self._beacon),
            mock.patch.object(popt_sched_tasker, 'APRSbeaconTask', side_effect=self._aprs),
            mock.patch.object(popt_sched_tasker, 'AutoConnTask', side_effect=self._conn),
        ]
        for p in self._patches:
            p.start()
        ph = mock.Mock()
        ph.get_bbs.return_value.send_scheduled_mail.side_effect = \
            lambda conf: self._rec('MAIL', conf['msg_conf']['subject'])
        self.tasker = popt_sched_tasker.PoPTSchedule_Tasker(ph)
        self.tasker.init_SchedMail_tasks()
        for conf, sched in fwds:
            self.tasker.insert_scheduler_Task(sched, conf)

    def stop(self):
        for p in reversed(self._patches):
            p.stop()

    def _rec(self, kind, key):
        self.log.append((self.clock.t, kind, key))

    def _beacon(self, ph, conf):
        m = mock.Mock()
        m.send_it.side_effect = lambda: self._rec('BEACON', conf['dest_call'])
        return m

    def _aprs(self, ph, conf):
        m = mock.Mock()
        m.send_it.side_effect = lambda: self._rec('APRS', conf['be_from'])
        return m

    def _conn(self, ph, conf):
        self._rec('FWD', conf['dest_call'])
        m = mock.Mock(state_id=1, e=False)
        m.crone.return_value = False            # connection ends at once
        return m

    def run(self, seconds, step=0.5):
        """ core tasker: tasker() every 0.5 s, like _Sched_task """
        start = self.clock.t
        for i in range(int(seconds / step) + 1):
            self.clock.t = start + i * step
            self.tasker.tasker()
        return self.log


def golden_configs():
    beacons = [
        beacon('BEACON', new_cfg(intervall=20)),
        beacon('INFO', new_cfg(intervall=10, move_time=20)),
        beacon('NEWS', new_cfg(intervall=0, move_time=5, hours={6: True, 12: True, 18: True},
                               minutes={0: True})),
        beacon('OFF', new_cfg(intervall=5), is_enabled=False),
    ]
    aprs = {'MD3XXX-10': aprs_beacon('MD3XXX-10', new_cfg(intervall=30, move_time=20))}
    mails = [
        mail('DAILY', new_cfg(intervall=0, hours={7: True}, minutes={30: True})),
        mail('HOURLY', new_cfg(intervall=60, minutes={15: True}, set_interval=False)),
    ]
    fwds = [fwd('MD2BBS', new_cfg(intervall=0, week_days={'MO': True, 'DO': True}, hours={3: True},
                                  minutes={0: True}))]
    return FakeCfg(beacons, aprs, mails), fwds


# 48 h runs: a normal weekend with a Monday, the spring and the autumn DST change (Europe/Berlin)
GOLDEN_RUNS = {
    'normal_2027-03-13': (2027, 3, 13, 12, 0, 0),
    'dst_spring_2027-03-27': (2027, 3, 27, 12, 0, 0),
    'dst_autumn_2027-10-30': (2027, 10, 30, 12, 0, 0),
}


class SendTimesGoldenTest(BerlinTZ):
    """ G-15 (+ F-07/F-08): send times of example configs over 48 h, fake clock, ticks of 0.5 s """

    def _run(self, start):
        cfg, fwds = golden_configs()
        rec = Recorder(cfg, self.ts(*start), fwds)
        try:
            log = rec.run(48 * 3600)
        finally:
            rec.stop()
        return [[datetime.fromtimestamp(t).strftime('%Y-%m-%d %H:%M:%S.%f'), kind, key] for t, kind, key in log]

    def test_send_times(self):
        got = {name: self._run(start) for name, start in GOLDEN_RUNS.items()}
        if os.environ.get('POPT_UPDATE_GOLDEN') == '1':
            with open(GOLDEN, 'w', encoding='utf-8') as f:
                json.dump(got, f, indent=0, sort_keys=True)
                f.write('\n')
        with open(GOLDEN, encoding='utf-8') as f:
            want = json.load(f)
        for name in GOLDEN_RUNS:
            self.assertEqual(got[name], want[name], name)

    def test_snapshot_is_plausible(self):
        """ the snapshot shows what it should: all kinds, the disabled beacon never, FWD on Monday """
        with open(GOLDEN, encoding='utf-8') as f:
            want = json.load(f)
        for name, rows in want.items():
            kinds = {(r[1], r[2]) for r in rows}
            self.assertTrue({('BEACON', 'BEACON'), ('BEACON', 'INFO'), ('BEACON', 'NEWS'), ('APRS', 'MD3XXX-10'),
                             ('MAIL', 'DAILY'), ('MAIL', 'HOURLY'), ('FWD', 'MD2BBS')} <= kinds, name)
            self.assertNotIn(('BEACON', 'OFF'), kinds, name)
            self.assertEqual([r[0][11:19] for r in rows if r[1] == 'FWD'], ['03:00:01'], name)
            self.assertEqual(sorted(r[0][11:19] for r in rows if r[2] == 'DAILY'), ['07:30:01', '07:30:01'], name)


class TaskerGateGoldenTest(BerlinTZ):
    """ G-11/G-12: gates are checked BEFORE is_schedule(): a closed gate does not advance the plan,
    so the task runs once right after the gate opens (catch-up: due 10:10:01, gate open at 11:00,
    sent at the next scheduler round 11:00:01.5), then on its interval again. The scheduler round
    runs every 1.5 s with ticks of 0.5 s (_1_sec_tasker: 'time > timer', timer = time + 1). """
    START = (2026, 12, 22, 10, 0, 0)

    def _rec(self, cfg, fwds=()):
        rec = Recorder(cfg, self.ts(*self.START), fwds)
        self.addCleanup(rec.stop)
        return rec

    def test_beacon_gates(self):
        gates = (
            ('switch', lambda cfg, b: setattr(cfg, 'beacon_switch', False), lambda cfg, b: setattr(cfg, 'beacon_switch', True)),
            ('enabled', lambda cfg, b: b.update(is_enabled=False), lambda cfg, b: b.update(is_enabled=True)),
            ('nocall', lambda cfg, b: b.update(own_call='NOCALL'), lambda cfg, b: b.update(own_call='MD1XXX')),
            ('no_dest', lambda cfg, b: b.update(dest_call=''), lambda cfg, b: b.update(dest_call='BEACON')),
        )
        for name, close, open_ in gates:
            with self.subTest(name):
                b = beacon('BEACON', new_cfg(intervall=10))
                cfg = FakeCfg([b])
                rec = self._rec(cfg)
                close(cfg, b)
                self.assertEqual(rec.run(3600), [])
                open_(cfg, b)
                log = rec.run(1500)
                self.assertEqual([self.fmt(t)[11:] for t, _, _ in log], ['11:00:01.500000', '11:10:01.500000', '11:20:01.500000'])

    def test_aprs_gates(self):
        for name, kw in (('enabled', {'be_enabled': False}), ('nocall', {'be_from': 'NOCALL'}),
                         ('no_ports', {'be_ports': []})):
            with self.subTest(name):
                a = aprs_beacon('MD3XXX-10', new_cfg(intervall=10), **kw)
                rec = self._rec(FakeCfg(aprs={'MD3XXX-10': a}))
                self.assertEqual(rec.run(3600), [])
                a.update(be_enabled=True, be_from='MD3XXX-10', be_ports=[1])
                log = rec.run(700)
                self.assertEqual([self.fmt(t)[11:] for t, _, _ in log], ['11:00:01.500000', '11:10:01.500000'])

    def test_fwd_running_and_max_conn(self):
        """ G-12: a forward that still runs blocks the next start; the plan does not advance meanwhile """
        conf, sched = fwd('MD2BBS', new_cfg(intervall=10))
        rec = self._rec(FakeCfg(), [(conf, sched)])
        busy = mock.Mock()
        busy.crone.return_value = True
        rec.tasker.auto_connections['MD2BBS'] = busy
        self.assertEqual(rec.run(3600), [])
        busy.crone.return_value = False
        log = rec.run(5)
        self.assertEqual([(self.fmt(t)[11:], k) for t, _, k in log], [('11:00:01.500000', 'MD2BBS')])

    def test_fwd_without_dest_never_starts(self):
        conf, sched = fwd('', new_cfg(intervall=10))
        rec = self._rec(FakeCfg(), [(conf, sched)])
        self.assertEqual(rec.run(3600), [])
        self.assertEqual(rec.tasker.auto_connections, {})

    def test_mail_has_no_gate(self):
        rec = self._rec(FakeCfg(mails=[mail('X', new_cfg(intervall=10))]))
        log = rec.run(1300)
        self.assertEqual([self.fmt(t)[11:] for t, _, _ in log], ['10:10:01.500000', '10:20:01.500000'])


class FakeDx:
    """ the query side of an older core/dx_mode.DxMode (DEV-Core aff4be46/60f55762): is_active(port), cfg() """

    def __init__(self, ports=(), beacons_off=True):
        self.ports, self.beacons_off = set(ports), beacons_off

    def is_active(self, port_id) -> bool:
        return port_id in self.ports

    def cfg(self) -> dict:
        return {'beacons_off': self.beacons_off}


class FakeDxQuiet(FakeDx):
    """ DEV-Core b761daf2: beacons_quiet(port), set only with beacons_off; is_active/cfg are not asked """

    def beacons_quiet(self, port_id) -> bool:
        return self.beacons_off and port_id in self.ports

    def is_active(self, port_id):
        raise AssertionError('beacons_quiet is there: is_active must not be asked')

    def cfg(self):
        raise AssertionError('beacons_quiet is there: cfg() must not be read in the tick')


class TaskerDxModeGoldenTest(BerlinTZ):
    """ E2 (PRIO 53 DX mode): a beacon on a DX port is skipped AFTER is_schedule(): the run is used up, so
    nothing is sent again when DX ends (no catch-up burst, unlike the gates above); the next run is on the
    old grid. Other ports are not touched; an APRS beacon goes out on its ports without DX (X4). """
    START = (2026, 12, 22, 10, 0, 0)

    def _rec(self, cfg, dx):
        rec = Recorder(cfg, self.ts(*self.START))
        rec.tasker._port_handler.api.get_dx_mode.return_value = dx
        self.addCleanup(rec.stop)
        return rec

    def test_beacon_skipped_on_dx_port_no_catch_up(self):
        for cls in (FakeDxQuiet, FakeDx):
            with self.subTest(core=cls.__name__):
                self._skipped_no_catch_up(cls(ports={1}))

    def _skipped_no_catch_up(self, dx):
        cfg = FakeCfg([beacon('DX1', new_cfg(intervall=10)), beacon('OTHER', new_cfg(intervall=10), port_id=2)])
        rec = self._rec(cfg, dx)
        rec.run(1500)                                            # 10:00 .. 10:25, DX on port 1
        dx.ports.clear()                                         # DX ends 10:25:00
        log = rec.run(1600)                                      # .. 10:51:40
        got = [(self.fmt(t)[11:19], key) for t, _, key in log]
        # a gate would send at 10:25:01.5 (catch-up); DX used the runs up: next one on the old grid
        self.assertEqual([g for g in got if g[1] == 'DX1'],
                         [('10:30:01', 'DX1'), ('10:40:01', 'DX1'), ('10:50:01', 'DX1')])
        self.assertEqual([g for g in got if g[1] == 'OTHER'],
                         [('10:10:01', 'OTHER'), ('10:20:01', 'OTHER'), ('10:30:01', 'OTHER'),
                          ('10:40:01', 'OTHER'), ('10:50:01', 'OTHER')])

    def test_beacons_off_false_and_no_dx_mode(self):
        for dx in (FakeDx(ports={1}, beacons_off=False), FakeDxQuiet(ports={1}, beacons_off=False), None):
            with self.subTest(dx=dx):
                rec = self._rec(FakeCfg([beacon('B', new_cfg(intervall=10))]), dx)
                self.assertEqual(len(rec.run(700)), 1)

    def test_aprs_only_on_ports_without_dx(self):
        dx = FakeDxQuiet(ports={1})
        a = aprs_beacon('MD3XXX-10', new_cfg(intervall=10))          # be_ports [1, 3]
        rec = self._rec(FakeCfg(aprs={'MD3XXX-10': a}), dx)
        sent = []
        popt_sched_tasker.APRSbeaconTask.side_effect = lambda ph, conf: (
            sent.append(list(conf['be_ports'])) or mock.Mock())
        rec.run(100)                    # N178/1: the first APRS beacon 1 min after the start
        self.assertEqual(sent, [[3]])
        self.assertEqual(a['be_ports'], [1, 3])                  # the scheduler's config is not changed
        dx.ports.update({3})
        rec.run(600)
        self.assertEqual(sent, [[3]])                            # all its ports DX: skipped

    def test_dx_query_error_sends_anyway(self):
        for name in ('beacons_quiet', 'is_active'):
            with self.subTest(query=name):
                dx = mock.Mock(spec=[name, 'cfg'])
                getattr(dx, name).side_effect = RuntimeError(f'dx broken {name}')
                rec = self._rec(FakeCfg([beacon('B', new_cfg(intervall=10))]), dx)
                with mock.patch.object(popt_sched_tasker, 'log_throttled') as log:
                    self.assertEqual(len(rec.run(700)), 1)          # sent anyway
                self.assertIn('dx broken', log.call_args[0][3])


if __name__ == '__main__':
    unittest.main()
