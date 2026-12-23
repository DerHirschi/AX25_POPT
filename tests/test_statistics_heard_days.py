"""Statistics H2: stations heard in a past calendar month from the MH day masks
(ax25MHList.mark_heard_day / heard_calls_in_days, PortStatProvider stations_heard)."""
import os
import tempfile
import unittest
from datetime import datetime, timedelta
from types import SimpleNamespace
from unittest.mock import MagicMock

from ax25.ax25_util.ax25MHList import HEARD_DAYS, MHList, MyHeard, heard_in_days, mark_heard_day
from core.station_alarm import StationAlarm
from core.statistics.port_provider import PortStatProvider

from log_assert import assert_no_logs


def _midnight(days_ago: int) -> datetime:
    today = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)
    return today - timedelta(days=days_ago)


def _ent(*days_ago):
    ent = SimpleNamespace()
    for n in sorted(days_ago, reverse=True):            # oldest first, like the frames came in
        mark_heard_day(ent, _midnight(n) + timedelta(hours=12))
    return ent


def _mh(db, since_days_ago=40):
    mh = MHList.__new__(MHList)
    mh._MH_db = db
    mh.heard_days_since = _midnight(since_days_ago).toordinal()
    return mh


class TestDayMask(unittest.TestCase):

    def test_new_entry_has_no_mask(self):
        self.assertIsNone(MyHeard().heard_days)
        self.assertFalse(heard_in_days(MyHeard(), 0, 10 ** 6))

    def test_mark_and_query(self):
        ent = _ent(10, 3)
        today = _midnight(0).toordinal()
        self.assertTrue(heard_in_days(ent, today - 10, today - 10))
        self.assertFalse(heard_in_days(ent, today - 9, today - 4))
        self.assertTrue(heard_in_days(ent, today - 5, today))

    def test_same_day_twice_keeps_the_mask(self):
        ent = _ent(2)
        before = list(ent.heard_days)
        mark_heard_day(ent, _midnight(2) + timedelta(hours=20))
        self.assertEqual(ent.heard_days, before)

    def test_old_days_fall_out_of_the_window(self):
        ent = _ent(HEARD_DAYS + 5, 0)
        today = _midnight(0).toordinal()
        self.assertFalse(heard_in_days(ent, today - HEARD_DAYS - 10, today - HEARD_DAYS))
        self.assertTrue(heard_in_days(ent, today, today))

    def test_broken_mask_is_replaced(self):
        ent = SimpleNamespace(heard_days='x')
        mark_heard_day(ent, _midnight(1))
        self.assertEqual(ent.heard_days, [_midnight(1).toordinal(), 1])


class TestHeardCallsInDays(unittest.TestCase):

    def setUp(self):
        self.mh = _mh({0: {'MD1AAA': _ent(20), 'MD2BBB': _ent(5), 'MD3CCC': SimpleNamespace(heard_days=None)},
                       1: {'MD2BBB': _ent(12), 'MD4DDD-1': _ent(1)}})

    def test_whole_days(self):
        self.assertEqual(self.mh.heard_calls_in_days(_midnight(25), _midnight(10)),
                         {0: {'MD1AAA'}, 1: {'MD2BBB'}})
        self.assertEqual(self.mh.heard_calls_in_days(_midnight(5), _midnight(4)), {0: {'MD2BBB'}})
        self.assertEqual(self.mh.heard_calls_in_days(_midnight(30), _midnight(25)), {})

    def test_end_is_exclusive(self):
        self.assertEqual(self.mh.heard_calls_in_days(_midnight(4), _midnight(1)), {})

    def test_not_on_day_borders(self):
        self.assertIsNone(self.mh.heard_calls_in_days(_midnight(5) + timedelta(hours=1), _midnight(4)))
        self.assertIsNone(self.mh.heard_calls_in_days(_midnight(5), _midnight(4) + timedelta(minutes=1)))

    def test_before_the_masks_started(self):
        mh = _mh(self.mh._MH_db, since_days_ago=12)
        self.assertIsNone(mh.heard_calls_in_days(_midnight(12), _midnight(10)))     # first day is partial
        self.assertEqual(mh.heard_calls_in_days(_midnight(11), _midnight(10)), {})
        mh.heard_days_since = None
        self.assertIsNone(mh.heard_calls_in_days(_midnight(5), _midnight(4)))

    def test_older_than_the_window(self):
        mh = _mh(self.mh._MH_db, since_days_ago=HEARD_DAYS + 30)
        self.assertIsNone(mh.heard_calls_in_days(_midnight(HEARD_DAYS + 2), _midnight(HEARD_DAYS - 5)))
        self.assertIsNotNone(mh.heard_calls_in_days(_midnight(HEARD_DAYS - 2), _midnight(HEARD_DAYS - 5)))

    def test_empty_or_reversed_range(self):
        self.assertIsNone(self.mh.heard_calls_in_days(_midnight(4), _midnight(4)))
        self.assertIsNone(self.mh.heard_calls_in_days(_midnight(3), _midnight(4)))


class TestHeardDaysSinceSaved(unittest.TestCase):
    """ the first day of the masks is saved with the station alarm day masks (.alarm file) """

    def _mh(self, path):
        mh = MHList.__new__(MHList)
        mh._MH_db = {}
        mh.station_alarm = StationAlarm()
        mh._alarm_state_file = lambda: path
        mh._station_alarm = lambda: mh.station_alarm
        return mh

    def test_round_trip(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, 'mh.popt.alarm')
            mh = self._mh(path)
            mh.heard_days_since = 739000
            mh._save_alarm_state()
            mh2 = self._mh(path)
            with assert_no_logs(self, 'PoPT'):
                mh2._load_alarm_state()
            self.assertEqual(mh2.heard_days_since, 739000)

    def test_old_file_without_the_key(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, 'mh.popt.alarm')
            mh = self._mh(path)
            mh.heard_days_since = None
            mh._save_alarm_state()
            mh2 = self._mh(path)
            mh2.heard_days_since = 5
            mh2._load_alarm_state()
            self.assertIsNone(mh2.heard_days_since)      # _load_fm_cfg then starts today


class FakeMH:
    def __init__(self):
        self.port_statistic = MagicMock()
        self.port_statistic._db = object()

    @staticmethod
    def PortStat_get_data_by_port_range(port_id, since, to=None):
        return []


class TestProviderPastMonth(unittest.TestCase):

    def setUp(self):
        self.mh = FakeMH()
        self.mh.heard_calls_in_days = MagicMock(return_value={0: {'MD1AAA', 'MD2BBB'}, 1: {'MD2BBB', 'MD3CCC'}})
        self.start, self.end = _midnight(40).timestamp(), _midnight(10).timestamp()
        cfgs = {0: {'parm_baud': 1200, 'parm_PortTyp': 'KISSSER'}, 1: {'parm_baud': 9600, 'parm_PortTyp': 'AXIP'}}
        self.prov = PortStatProvider(lambda: self.mh, lambda: {0: MagicMock(), 1: MagicMock()},
                                     get_port_cfgs=lambda: cfgs, clock=time_now)

    def test_kpi(self):
        k = {k.id: k.value for k in self.prov.kpis(self.start, self.end)}
        self.assertEqual(k['stations_heard'], 3.0)
        self.mh.heard_calls_in_days.assert_called_once_with(datetime.fromtimestamp(self.start),
                                                            datetime.fromtimestamp(self.end))

    def test_port_kinds(self):
        tab = self.prov.table('port_kinds', self.start, self.end)
        self.assertEqual([r[5] for r in tab.rows] + [tab.total[5]], [2, 2, 3])

    def test_mh_cannot_answer(self):
        self.mh.heard_calls_in_days.return_value = None
        self.assertNotIn('stations_heard', {k.id for k in self.prov.kpis(self.start, self.end)})
        tab = self.prov.table('port_kinds', self.start, self.end)
        self.assertEqual([r[5] for r in tab.rows] + [tab.total[5]], [None, None, None])

    def test_nobody_heard(self):
        self.mh.heard_calls_in_days.return_value = {}
        k = {k.id: k.value for k in self.prov.kpis(self.start, self.end)}
        self.assertEqual(k['stations_heard'], 0.0)

    def test_asked_just_after_midnight(self):
        # Fehlerjagd 22.12.: within NOW_SLACK_S after the end the range counted as 'now' (last heard time,
        # also stations heard after the end)
        self.mh.heard_calls_since = MagicMock(return_value={'MD9ZZZ'})
        self.mh.heard_calls_by_port = MagicMock(return_value={0: {'MD9ZZZ'}})
        self.prov._clock = lambda: self.end + 60
        k = {k.id: k.value for k in self.prov.kpis(self.start, self.end)}
        self.assertEqual(k['stations_heard'], 3.0)
        tab = self.prov.table('port_kinds', self.start, self.end)
        self.assertEqual(tab.total[5], 3)
        self.mh.heard_calls_since.assert_not_called()
        self.mh.heard_calls_by_port.assert_not_called()


def time_now():
    return datetime.now().timestamp()


if __name__ == '__main__':
    unittest.main()
