"""MH retention (ROADMAP_CLEANUP 13g, user decision 2026-12-18): MHList.trim_mh and the per-entry limits.

The MH kept every station ever heard, with every route and destination. Now:
  - at most MH_MAX_ENTRIES entries over all ports, the entries heard longest ago go first,
  - never removed: entries with an AXIP address (get_AXIP_fm_DB_MH falls back to them), own stations,
    calls of the DX alarm list,
  - per entry at most MH_MAX_ROUTES_PER_CALL routes and MH_MAX_TO_CALLS_PER_CALL destinations,
  - checked when loading, when saving and at most every MH_TRIM_EVERY_SEC in mh_task.
Synthetic calls MD<n>xxx; MH file in a temporary directory; USER_DB faked.
"""
import pickle
import tempfile
import time
import unittest
from datetime import datetime, timedelta
from types import SimpleNamespace
from unittest import mock

import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
from ax25.ax25_util import ax25MHList, ax25Statistics
from ax25.ax25_util.ax25MHList import MyHeard
from cfg.cfg_fnc import cleanup_obj_dict

T0 = datetime(2026, 12, 1, 12, 0, 0)


def _frame(fm, to='CQ', vias=(), rx_time=None, axip=('', 0)):
    return dict(from_call_str=fm, to_call_str=to, via_calls_str_c_bit=list(vias),
                ax25_raw=b'x' * 20, payload_len=5, ctl_flag='UI',
                rx_time=rx_time or datetime.now(), axip_add=axip, uid=f'{fm}:{to}')


def _ent(call, seen, port=0, axip=('', 0)):
    ent = MyHeard()
    ent.own_call, ent.port_id, ent.last_seen, ent.first_seen = call, port, seen, seen
    ent.axip_add = axip
    return ent


class _FakeUserDB:
    def get_entry(self, call, add_new=True):
        return SimpleNamespace(LOC='', Distance=-1)

    def set_typ(self, **kwargs):
        pass

    def get_AXIP(self, call):
        return '', 0


class _Case(unittest.TestCase):
    MH_LOAD = None      # content of the MH file before the MH starts

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.mh_file = self._tmp.name + '/mh.popt'
        if self.MH_LOAD is not None:
            data = {port: cleanup_obj_dict(calls) for port, calls in self.MH_LOAD().items()}
            with open(self.mh_file, 'wb') as f:
                pickle.dump(data, f)
        for target, name, value in ((ax25MHList, 'CFG_mh_data_file', self.mh_file),
                                    (ax25MHList, 'USER_DB', _FakeUserDB()),
                                    (ax25MHList, 'MH_MAX_ENTRIES', 10)):
            p = mock.patch.object(target, name, value)
            p.start()
            self.addCleanup(p.stop)
        self.mh = ax25Statistics.MH(SimpleNamespace(api=SimpleNamespace(set_dxAlarm=lambda: None)))
        self.mh._own_bases = (time.monotonic() + 3600, frozenset({'MD1OWN'}))

    def fill(self, n, port=0, start=T0, prefix='MD2'):
        db = self.mh._MH_db.setdefault(port, {})
        for i in range(n):
            call = f'{prefix}X{i:02d}'
            db[call] = _ent(call, start + timedelta(minutes=i), port)

    def calls(self):
        return {(p, c) for p, db in self.mh._MH_db.items() for c in db}

    def feed(self, frame, port=0):
        self.mh.mh_input(frame, port, tx=False)
        self.assertTrue(self.mh.mh_task())


class TestTrim(_Case):
    def test_under_the_limit_nothing_happens(self):
        self.fill(10)
        self.assertEqual(self.mh.trim_mh(), 0)
        self.assertEqual(len(self.calls()), 10)

    def test_longest_unheard_go_first_over_all_ports(self):
        self.fill(8, port=0, start=T0)                                  # MD2X00..07, oldest
        self.fill(8, port=1, start=T0 + timedelta(days=1), prefix='MD3')
        self.assertEqual(self.mh.trim_mh(), 6)
        self.assertEqual(len(self.calls()), 10)
        self.assertEqual(sorted(self.mh._MH_db[0]), ['MD2X06', 'MD2X07'])
        self.assertEqual(len(self.mh._MH_db[1]), 8)

    def test_entry_without_readable_time_goes_first(self):
        self.fill(10)
        broken = _ent('MD4BAD', None)
        self.mh._MH_db[0]['MD4BAD'] = broken
        self.mh.trim_mh()
        self.assertNotIn('MD4BAD', self.mh._MH_db[0])
        self.assertIn('MD2X00', self.mh._MH_db[0])

    def test_axip_own_and_dx_calls_are_kept(self):
        self.fill(12)
        db = self.mh._MH_db[0]
        db['MD2X00'].axip_add = ('192.0.2.7', 10093)
        db['MD1OWN-7'] = _ent('MD1OWN-7', T0 - timedelta(days=9))
        self.mh._dx_alarm_hist = ['MD2X01']
        self.mh.trim_mh()
        self.assertEqual(len(db), 10)
        for kept in ('MD2X00', 'MD2X01', 'MD1OWN-7'):
            self.assertIn(kept, db)
        for gone in ('MD2X02', 'MD2X03', 'MD2X04'):
            self.assertNotIn(gone, db)
        self.assertEqual(self.mh.get_AXIP_fm_DB_MH('MD2X00'), ('192.0.2.7', 10093))

    def test_protected_entries_may_stay_above_the_limit(self):
        self.fill(12)
        for ent in self.mh._MH_db[0].values():
            ent.axip_add = ('192.0.2.8', 10094)
        self.assertEqual(self.mh.trim_mh(), 0)
        self.assertEqual(len(self.mh._MH_db[0]), 12)

    def test_short_mh_and_ssid_index_follow(self):
        self.fill(12)
        old = self.mh._MH_db[0]['MD2X00']
        self.mh._short_MH.append(old)
        self.mh._ssid_calls(0, 'MD2X00')                # builds the index
        self.mh.trim_mh()
        self.assertNotIn(old, self.mh._short_MH)
        self.assertIsNone(self.mh._ssid_index)
        self.assertNotIn('MD2X00', self.mh._ssid_calls(0, 'MD2X00'))

    def test_removed_station_heard_again_is_new(self):
        self.fill(12)
        self.mh.trim_mh()
        self.feed(_frame('MD2X00', rx_time=T0 + timedelta(days=2)))
        ent = self.mh._MH_db[0]['MD2X00']
        self.assertEqual(ent.pac_n, 1)
        self.assertEqual(ent.first_seen, T0 + timedelta(days=2))


class TestPerEntryLimits(_Case):
    def test_routes_are_limited_newest_stay(self):
        n = ax25MHList.MH_MAX_ROUTES_PER_CALL + 5
        for i in range(n):
            self.feed(_frame('MD2RTE', vias=[(f'MD5D{i:02d}', True)], rx_time=T0 + timedelta(seconds=i)))
        routes = self.mh._MH_db[0]['MD2RTE'].all_routes
        self.assertEqual(len(routes), ax25MHList.MH_MAX_ROUTES_PER_CALL)
        self.assertEqual(routes[-1], [f'MD5D{n - 1:02d}'])
        self.assertNotIn(['MD5D00'], routes)

    def test_destinations_are_limited_newest_stay(self):
        n = ax25MHList.MH_MAX_TO_CALLS_PER_CALL + 5
        for i in range(n):
            self.feed(_frame('MD2DST', to=f'MD6T{i:02d}', rx_time=T0 + timedelta(seconds=i)))
        ent = self.mh._MH_db[0]['MD2DST']
        self.assertEqual(len(ent.to_calls), ax25MHList.MH_MAX_TO_CALLS_PER_CALL)
        self.assertIn(f'MD6T{n - 1:02d}', ent.to_calls)
        self.assertNotIn('MD6T00', ent.to_calls)
        self.assertEqual(ent.last_dest, f'MD6T{n - 1:02d}')

    def test_destination_heard_again_stays(self):
        n = ax25MHList.MH_MAX_TO_CALLS_PER_CALL
        for i in range(n):
            self.feed(_frame('MD2DST', to=f'MD6T{i:02d}', rx_time=T0 + timedelta(seconds=i)))
        self.feed(_frame('MD2DST', to='MD6T00', rx_time=T0 + timedelta(seconds=n)))     # oldest, heard again
        self.feed(_frame('MD2DST', to='MD6TNEW', rx_time=T0 + timedelta(seconds=n + 1)))
        to_calls = self.mh._MH_db[0]['MD2DST'].to_calls
        self.assertIn('MD6T00', to_calls)
        self.assertNotIn('MD6T01', to_calls)


def _big_file():
    db = {}
    for i in range(14):
        ent = _ent(f'MD2X{i:02d}', T0 + timedelta(minutes=i))
        ent.all_routes = [[f'MD5D{r:02d}'] for r in range(ax25MHList.MH_MAX_ROUTES_PER_CALL + 3)]
        ent.to_calls = {f'MD6T{t:02d}': {'': T0 + timedelta(seconds=t)}
                        for t in range(ax25MHList.MH_MAX_TO_CALLS_PER_CALL + 3)}
        db[ent.own_call] = ent
    return {0: db}


class TestLoadSave(_Case):
    MH_LOAD = staticmethod(_big_file)

    def test_old_large_file_is_trimmed_at_start(self):
        db = self.mh._MH_db[0]
        self.assertEqual(sorted(db), [f'MD2X{i:02d}' for i in range(4, 14)])
        ent = db['MD2X13']
        self.assertEqual(len(ent.all_routes), ax25MHList.MH_MAX_ROUTES_PER_CALL)
        self.assertEqual(ent.all_routes[-1], [f'MD5D{ax25MHList.MH_MAX_ROUTES_PER_CALL + 2:02d}'])
        self.assertEqual(len(ent.to_calls), ax25MHList.MH_MAX_TO_CALLS_PER_CALL)
        self.assertNotIn('MD6T00', ent.to_calls)
        self.assertEqual(len(self.mh._short_MH), 10)

    def test_save_writes_at_most_the_limit(self):
        self.fill(5, start=T0 + timedelta(days=3), prefix='MD7')
        self.mh.save_mh_data()
        with open(self.mh_file, 'rb') as f:
            saved = pickle.load(f)
        self.assertEqual(len(saved[0]), 10)
        self.assertEqual(sum(1 for c in saved[0] if c.startswith('MD7')), 5)


class TestTask(_Case):
    def test_task_trims_at_most_every_interval(self):
        clock = [1000.0]
        with mock.patch.object(ax25MHList.time, 'monotonic', lambda: clock[0]):
            self.mh._mh_trim_next = 0.0
            self.fill(12)
            self.feed(_frame('MD8NEW', rx_time=T0 + timedelta(days=5)))
            self.assertEqual(len(self.calls()), 10)
            self.fill(12, start=T0 - timedelta(days=1), prefix='MD9')       # older than all
            clock[0] += ax25MHList.MH_TRIM_EVERY_SEC - 1
            self.feed(_frame('MD8NEW', rx_time=T0 + timedelta(days=5, seconds=1)))
            self.assertEqual(len(self.calls()), 22)                          # not yet
            clock[0] += 2
            self.feed(_frame('MD8NEW', rx_time=T0 + timedelta(days=5, seconds=2)))
            self.assertEqual(len(self.calls()), 10)
            self.assertIn((0, 'MD8NEW'), self.calls())

    def test_task_without_init_attributes(self):
        """ test objects built with __new__ (other test modules) have no _mh_trim_next """
        mh = ax25MHList.MHList.__new__(ax25MHList.MHList)
        mh._MH_db = {0: {'MD2X00': _ent('MD2X00', T0)}}
        self.assertEqual(mh.mh_trim_task(), 0)


if __name__ == '__main__':
    unittest.main()
