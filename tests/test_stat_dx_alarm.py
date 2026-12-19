import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""DX alarm in MHList.process_frame (G7, test: DEV-GUI; core fix: DEV-Statistik).

Before the fix the "not heard for n days" alarm never fired (the gap was measured after last_seen was set to
the reception time) and the distance alarm only came together with it. After the fix (question 10 of the
GUI analysis, answered by the user as recommended):
  a) new station: as before (parm_new_call_alarm)
  b) last seen: gap between two receptions >= parm_lastseen_alarm days -> alarm, without distance condition
  c) distance: distance >= parm_distance_alarm and not known before this frame -> one alarm
and never an alarm for every frame.
Synthetic frames with rx_time; the module clock (datetime.now) is set to the rx_time of each frame, as in
real operation, so the result does not depend on the date the test runs. USER_DB and LOG_BOOK mocked;
no files, no ports.
"""
import unittest
from collections import deque
from datetime import datetime, timedelta
from types import SimpleNamespace
from unittest import mock

from ax25.ax25_util import ax25MHList as mhl

T0 = datetime(2026, 12, 1, 12, 0, 0)
_real_datetime = datetime


class _ClockMeta(type):
    def __instancecheck__(cls, obj):          # real datetime values stay datetime for the module
        return isinstance(obj, _real_datetime)


class _Clock(datetime, metaclass=_ClockMeta):
    """datetime for the module under test: now() is the reception time of the current frame."""
    current = T0

    @classmethod
    def now(cls, tz=None):
        return cls.current


def frame(t, call='MD1TES', port=0):
    return {'port_id': port, 'primary_port_id': -1,
            'ax_frame': {'rx_time': t, 'from_call_str': call, 'to_call_str': 'TEST01',
                         'via_calls_str_c_bit': [], 'payload_len': 0, 'ax25_raw': b'', 'ctl_flag': 'I'}}


class MHCase(unittest.TestCase):
    def setUp(self):
        self.distances = {}
        user_db = SimpleNamespace(
            get_entry=lambda call, add_new=True: SimpleNamespace(LOC='JO00AA', Distance=self.distances.get(call, -1)),
            set_typ=lambda **kw: None)
        self._patches = [mock.patch.object(mhl, 'USER_DB', user_db), mock.patch.object(mhl, 'LOG_BOOK'),
                         mock.patch.object(mhl, 'datetime', _Clock)]
        for p in self._patches:
            p.start()
        mh = mhl.MHList.__new__(mhl.MHList)          # no MH file
        mh._port_handler = mock.Mock()
        mh.dx_alarm_trigger = False
        mh.last_dx_alarm = 0
        mh._MH_db = {}
        mh._short_MH = deque([], maxlen=mhl.SHORT_MH_LEN)
        mh._dx_alarm_hist = []
        mh.dx_alarm_perma_hist = {}
        mh.parm_new_call_alarm = False
        mh.parm_distance_alarm = 0
        mh.parm_lastseen_alarm = 0
        mh.parm_alarm_ports = [0]
        self.mh = mh

    def tearDown(self):
        for p in self._patches:
            p.stop()

    def alarms(self):
        return list(self.mh.dx_alarm_perma_hist.values())

    def feed(self, *times, call='MD1TES'):
        for t in times:
            _Clock.current = t
            self.mh.process_frame(frame(t, call))


class TestLastSeen(MHCase):
    def test_fires_after_gap(self):
        self.mh.parm_lastseen_alarm = 7
        self.feed(T0, T0 + timedelta(days=10))
        self.assertEqual(len(self.alarms()), 1)            # before the fix: 0

    def test_not_before_gap(self):
        self.mh.parm_lastseen_alarm = 7
        self.feed(T0, T0 + timedelta(days=6, hours=23))
        self.assertEqual(self.alarms(), [])

    def test_no_alarm_for_every_frame(self):
        self.mh.parm_lastseen_alarm = 1
        self.feed(*[T0 + timedelta(minutes=m) for m in range(0, 50, 5)])
        self.assertEqual(self.alarms(), [])
        self.feed(T0 + timedelta(days=3), T0 + timedelta(days=3, minutes=1))
        self.assertEqual(len(self.alarms()), 1)            # once after the gap, not again a minute later

    def test_independent_of_distance(self):
        self.mh.parm_lastseen_alarm = 7
        self.mh.parm_distance_alarm = 50
        self.distances['MD1TES'] = 10                      # near station
        self.feed(T0, T0 + timedelta(days=10))
        self.assertEqual(len(self.alarms()), 1)


class TestDistance(MHCase):
    def test_far_station_once(self):
        self.mh.parm_distance_alarm = 50
        self.distances['MD1TES'] = 120
        self.feed(T0, T0 + timedelta(minutes=1), T0 + timedelta(hours=2))
        self.assertEqual(len(self.alarms()), 1)            # before the fix: 0 (only with last seen)

    def test_near_station_none(self):
        self.mh.parm_distance_alarm = 50
        self.distances['MD1TES'] = 49
        self.feed(T0, T0 + timedelta(days=30))
        self.assertEqual(self.alarms(), [])

    def test_distance_becomes_known(self):
        self.mh.parm_distance_alarm = 50
        self.feed(T0)                                      # distance unknown (-1)
        self.assertEqual(self.alarms(), [])
        self.distances['MD1TES'] = 300
        self.feed(T0 + timedelta(minutes=5), T0 + timedelta(minutes=6))
        self.assertEqual(len(self.alarms()), 1)


class TestNewStationAndPorts(MHCase):
    def test_new_station_once(self):
        self.mh.parm_new_call_alarm = True
        self.feed(T0, T0 + timedelta(minutes=1))
        self.feed(T0, call='MD2XYZ')
        self.assertEqual(len(self.alarms()), 2)

    def test_only_alarm_ports(self):
        self.mh.parm_new_call_alarm = True
        self.mh.parm_alarm_ports = [1]
        self.feed(T0)
        self.assertEqual(self.alarms(), [])


class TestReasonField(MHCase):
    """Proposed by DEV-GUI (GUI>STATISTIK-4): history entries carry 'reason' and 'unseen_days' for the MH
    window (gui/guiMH/dx_alarm_model.py); typ stays 'MHEARD' (CLI DX list)."""
    def test_reasons(self):
        self.mh.parm_new_call_alarm = True
        self.mh.parm_lastseen_alarm = 7
        self.feed(T0, T0 + timedelta(days=12))
        self.mh.parm_new_call_alarm = False
        self.mh.parm_distance_alarm = 50
        self.distances['MD2XYZ'] = 200
        self.feed(T0 + timedelta(days=12), call='MD2XYZ')
        got = [(a.get('call_str'), a.get('reason'), a.get('unseen_days', 0), a.get('typ')) for a in self.alarms()]
        self.assertEqual(got, [('MD1TES', 'new', 0, 'MHEARD'), ('MD1TES', 'lastseen', 12, 'MHEARD'),
                               ('MD2XYZ', 'dist', 0, 'MHEARD')])


if __name__ == '__main__':
    unittest.main()
