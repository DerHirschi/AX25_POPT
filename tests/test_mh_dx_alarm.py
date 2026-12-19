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
        mh.dx_alarm_trigger = False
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


class TestDistanceZeroIsUnknown(_AlarmCase):
    """UserDB creates entries with Distance 0 (-1 only without locator): 0 counts as unknown (X1)."""

    def test_zero_then_known_alarms_once(self):
        self.mh.parm_distance_alarm = 50
        self.user_db.get_entry.return_value = _db_entry(distance=0.0)
        self.rx(T0)
        self.assertEqual(self.alarms, 0)
        self.user_db.get_entry.return_value = _db_entry(distance=320.0)
        self.rx(T0 + timedelta(minutes=5))
        self.rx(T0 + timedelta(minutes=6))
        self.assertEqual(self.reasons, [('dist', 0)])

    def test_zero_never_alarms(self):
        self.mh.parm_distance_alarm = 50
        self.user_db.get_entry.return_value = _db_entry(distance=0.0)
        self.rx(T0)
        self.rx(T0 + timedelta(minutes=1))
        self.assertEqual(self.alarms, 0)


class _HistCase(_AlarmCase):
    def setUp(self):
        super().setUp()
        del self.mh._set_dx_alarm                                          # real alarm path
        self.mh._port_handler = MagicMock()
        self.mh._dx_alarm_hist = []
        self.mh.dx_alarm_perma_hist = {}
        self.mh.dx_alarm_trigger = False
        self.mh._dx_notified = 0.0
        self.mh.parm_new_call_alarm = True
        log = patch.object(ax25MHList, 'LOG_BOOK')
        log.start()
        self.addCleanup(log.stop)

    @property
    def notified(self):
        return self.mh._port_handler.api.set_dxAlarm.call_count


class TestHistoryBounds(_HistCase):

    def test_marked_calls_unique_and_bounded(self):
        with patch.object(ax25MHList, 'DX_HIST_MAX', 3):
            for i in range(5):
                self.rx(T0, call=f'MD{i}AAA')
            self.mh.parm_new_call_alarm = False
            self.mh.parm_lastseen_alarm = 1
            self.rx(T0 + timedelta(days=2), call='MD3AAA')                  # again: moves to the end
        self.assertEqual(self.mh._dx_alarm_hist, ['MD2AAA', 'MD4AAA', 'MD3AAA'])
        self.assertTrue(self.mh.is_dx_alarm_f_call('MD4AAA'))
        self.assertFalse(self.mh.is_dx_alarm_f_call('MD0AAA'))

    def test_perma_history_bounded_oldest_dropped(self):
        real_pack = ax25MHList.get_dx_tx_alarm_his_pack
        seq = iter(range(100))

        def pack(**kw):                                                     # ordered keys, same second
            entry = real_pack(**kw)
            entry['key'] = f'k{next(seq):03}'
            return entry

        with patch.object(ax25MHList, 'DX_HIST_MAX', 3), \
                patch.object(ax25MHList, 'get_dx_tx_alarm_his_pack', side_effect=pack):
            for i in range(5):
                self.rx(T0, call=f'MD{i}AAA')
        calls = [e['call_str'] for _, e in sorted(self.mh.dx_alarm_perma_hist.items())]
        self.assertEqual(calls, ['MD2AAA', 'MD3AAA', 'MD4AAA'])

    def test_load_dedupes_old_config(self):
        cfg = {'dx_alarm_hist': ['MD1AAA', 'MD2BBB', 'MD1AAA', 'MD3CCC'],
               'dx_alarm_perma_hist': {f'k{i:03}': {'call_str': f'MD{i}AAA'} for i in range(7)}}
        with patch.object(ax25MHList, 'POPT_CFG') as popt_cfg, patch.object(ax25MHList, 'DX_HIST_MAX', 5):
            popt_cfg.get_CFG_MH.return_value = cfg
            self.mh._load_fm_cfg()
        self.assertEqual(self.mh._dx_alarm_hist, ['MD2BBB', 'MD1AAA', 'MD3CCC'])
        self.assertEqual(sorted(self.mh.dx_alarm_perma_hist), ['k002', 'k003', 'k004', 'k005', 'k006'])


class TestFloodBrake(_HistCase):

    def test_burst_notifies_once_history_complete(self):
        with patch.object(ax25MHList.time, 'time', return_value=1000.0):
            for i in range(20):
                self.rx(T0, call=f'MD{i}XYZ')
        self.assertEqual(self.notified, 1)
        self.assertEqual(len(self.mh.dx_alarm_perma_hist), 20)

    def test_again_after_interval_or_reset(self):
        clock = [1000.0]
        with patch.object(ax25MHList.time, 'time', side_effect=lambda: clock[0]):
            self.rx(T0, call='MD1AAA')
            clock[0] += 2
            self.rx(T0, call='MD2AAA')                                      # within 5 s: no
            self.assertEqual(self.notified, 1)
            clock[0] += 4
            self.rx(T0, call='MD3AAA')                                      # 6 s after the first: yes
            self.assertEqual(self.notified, 2)
            self.mh.dx_alarm_trigger = False                                # user reset the alarm
            clock[0] += 1
            self.rx(T0, call='MD4AAA')                                      # alarm was off: at once
            self.assertEqual(self.notified, 3)


class TestAlarmCfg(_AlarmCase):

    def setUp(self):
        super().setUp()
        p = patch.object(ax25MHList, 'POPT_CFG')
        self.popt_cfg = p.start()
        self.addCleanup(p.stop)
        self.popt_cfg.get_CFG_MH.return_value = {'dx_alarm_hist': []}

    def test_get(self):
        self.assertEqual(self.mh.get_alarm_cfg(), {'parm_new_call_alarm': False, 'parm_distance_alarm': 0,
                                                   'parm_lastseen_alarm': 0, 'parm_alarm_ports': [0]})

    def test_set_valid_applies_and_saves(self):
        old_ports = self.mh.parm_alarm_ports
        self.assertTrue(self.mh.set_alarm_cfg({'parm_distance_alarm': '80', 'parm_alarm_ports': [3, 1, 3],
                                               'parm_new_call_alarm': 1}))
        self.assertEqual(self.mh.get_alarm_cfg(), {'parm_new_call_alarm': True, 'parm_distance_alarm': 80,
                                                   'parm_lastseen_alarm': 0, 'parm_alarm_ports': [1, 3]})
        self.assertIsNot(self.mh.parm_alarm_ports, old_ports)
        saved = self.popt_cfg.set_CFG_MH.call_args[0][0]
        self.assertEqual((saved['parm_distance_alarm'], saved['parm_alarm_ports'], saved['dx_alarm_hist']),
                         (80, [1, 3], []))

    def test_set_invalid_changes_nothing(self):
        for bad in ({'parm_distance_alarm': -1}, {'parm_lastseen_alarm': 'x'}, {'parm_alarm_ports': [10]},
                    {'parm_alarm_ports': [0, -1]}, {'parm_alarm_ports': None}):
            self.assertFalse(self.mh.set_alarm_cfg(dict(bad, parm_new_call_alarm=True)), bad)
        self.assertFalse(self.mh.parm_new_call_alarm)
        self.popt_cfg.set_CFG_MH.assert_not_called()


if __name__ == '__main__':
    unittest.main()
