"""DX alarm conditions in ax25MHList.MHList.process_frame (G7, user decision on question 10):
- new station (parm_new_call_alarm)
- station not heard for n days (parm_lastseen_alarm), measured against the previous rx_time,
  without a distance condition
- distant station (parm_distance_alarm), once: only when its distance was unknown before the frame
"""
import unittest
from collections import deque
from datetime import datetime, timedelta
from unittest.mock import MagicMock, patch

from ax25.ax25_util import ax25MHList
from ax25.ax25_util.ax25Statistics import MH

from stat_fake import frame

T0 = datetime(2026, 12, 1, 10, 0, 0)


def _db_entry(distance=-1.0, loc=''):
    ent = MagicMock()
    ent.Distance = distance
    ent.LOC = loc
    return ent


class _AlarmCase(unittest.TestCase):

    def setUp(self):
        self.user_db = MagicMock()
        self.user_db.get_entry.return_value = _db_entry()
        patcher = patch.object(ax25MHList, 'USER_DB', self.user_db)
        patcher.start()
        self.addCleanup(patcher.stop)
        mh = MH.__new__(MH)
        mh._MH_db = {}
        mh._short_MH = deque([], maxlen=40)
        mh.parm_new_call_alarm = False
        mh.parm_distance_alarm = 0
        mh.parm_lastseen_alarm = 0
        mh.parm_alarm_ports = [0]
        mh._set_dx_alarm = MagicMock()
        self.mh = mh

    def rx(self, when, call='MD1AAA'):
        f = frame(from_call=call)
        f['rx_time'] = when
        self.mh.process_frame({'port_id': 0, 'primary_port_id': -1, 'ax_frame': f})

    @property
    def alarms(self):
        return self.mh._set_dx_alarm.call_count

    @property
    def reasons(self):
        return [(c.kwargs.get('reason'), c.kwargs.get('unseen_days')) for c in self.mh._set_dx_alarm.call_args_list]


class TestNewCall(_AlarmCase):

    def test_new_station_alarm_only_when_enabled(self):
        self.rx(T0)
        self.assertEqual(self.alarms, 0)
        self.mh.parm_new_call_alarm = True
        self.rx(T0, call='MD2BBB')
        self.assertEqual(self.alarms, 1)
        self.rx(T0 + timedelta(minutes=1), call='MD2BBB')
        self.assertEqual(self.alarms, 1)
        self.assertEqual(self.reasons[0][0], 'new')


class TestLastSeen(_AlarmCase):

    def test_fires_after_gap_measured_on_rx_time(self):
        self.mh.parm_lastseen_alarm = 7
        self.rx(T0)
        self.rx(T0 + timedelta(days=10))
        self.assertEqual(self.reasons, [('lastseen', 10)])
        self.assertEqual(self.mh._MH_db[0]['MD1AAA'].last_seen, T0 + timedelta(days=10))

    def test_no_alarm_below_gap(self):
        self.mh.parm_lastseen_alarm = 7
        self.rx(T0)
        self.rx(T0 + timedelta(days=6, hours=23))
        self.assertEqual(self.alarms, 0)

    def test_no_continuous_alarm(self):
        self.mh.parm_lastseen_alarm = 7
        self.rx(T0)
        self.rx(T0 + timedelta(days=10))
        self.rx(T0 + timedelta(days=10, minutes=1))
        self.rx(T0 + timedelta(days=10, minutes=2))
        self.assertEqual(self.alarms, 1)

    def test_independent_of_distance(self):
        self.mh.parm_lastseen_alarm = 7
        self.mh.parm_distance_alarm = 500
        self.user_db.get_entry.return_value = _db_entry(distance=12.0)      # near, known
        self.rx(T0)
        self.rx(T0 + timedelta(days=10))
        self.assertEqual(self.alarms, 1)

    def test_disabled(self):
        self.rx(T0)
        self.rx(T0 + timedelta(days=100))
        self.assertEqual(self.alarms, 0)


class TestHistoryReason(_AlarmCase):

    def test_history_entry_has_reason(self):
        mh = self.mh
        del mh._set_dx_alarm                                               # real method, fake port handler
        mh._port_handler = MagicMock()
        mh._dx_alarm_hist = []
        mh.dx_alarm_perma_hist = {}
        mh.parm_lastseen_alarm = 7
        self.rx(T0)
        self.rx(T0 + timedelta(days=9))
        (entry,) = mh.dx_alarm_perma_hist.values()
        self.assertEqual((entry['typ'], entry['reason'], entry['unseen_days']), ('MHEARD', 'lastseen', 9))


class TestDistance(_AlarmCase):

    def test_distant_new_station_once(self):
        self.mh.parm_distance_alarm = 50
        self.user_db.get_entry.return_value = _db_entry(distance=320.0)
        self.rx(T0)
        self.rx(T0 + timedelta(minutes=1))
        self.rx(T0 + timedelta(minutes=2))
        self.assertEqual(self.reasons, [('dist', 0)])

    def test_distance_becomes_known_later(self):
        self.mh.parm_distance_alarm = 50
        self.rx(T0)                                                         # distance unknown
        self.assertEqual(self.alarms, 0)
        self.user_db.get_entry.return_value = _db_entry(distance=320.0)
        self.rx(T0 + timedelta(minutes=5))                                  # locator learnt meanwhile
        self.rx(T0 + timedelta(minutes=6))
        self.assertEqual(self.alarms, 1)

    def test_near_station_no_alarm(self):
        self.mh.parm_distance_alarm = 50
        self.user_db.get_entry.return_value = _db_entry(distance=20.0)
        self.rx(T0)
        self.assertEqual(self.alarms, 0)

    def test_disabled(self):
        self.user_db.get_entry.return_value = _db_entry(distance=9000.0)
        self.rx(T0)
        self.assertEqual(self.alarms, 0)


if __name__ == '__main__':
    unittest.main()
