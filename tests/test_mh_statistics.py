"""MH list / port statistics split (ax25MHList, ax25PortStatistic, ax25Statistics.MH facade)."""
import pickle
import tempfile
import threading
import unittest
from datetime import datetime, timedelta
from types import SimpleNamespace
from unittest import mock

import cli  # noqa: import order (circular imports in PoPT)
from ax25.ax25_util import ax25MHList, ax25Statistics
from ax25.ax25_util.ax25MHList import MyHeard, _repair_shared_containers
from ax25.ax25_util.ax25PortStatistic import PortStatistic, get_port_stat_struct
from cfg.cfg_fnc import cleanup_obj_dict


def _frame(fm='MD2SAW', to='CQ', vias=(), raw_len=20, payload_len=5, flag='UI', rx_time=None):
    return dict(from_call_str=fm, to_call_str=to, via_calls_str_c_bit=list(vias),
                ax25_raw=b'x' * raw_len, payload_len=payload_len, ctl_flag=flag,
                rx_time=rx_time or datetime.now(), axip_add=('', 0), uid=f'{fm}:{to}')


class _FakeUserDB:
    def __init__(self):
        self.calls = []

    def get_entry(self, call, add_new=True):
        self.calls.append(call)
        return SimpleNamespace(LOC=f'LOC-{call}', Distance=10.0)

    def set_typ(self, **kwargs):
        pass

    def get_AXIP(self, call):
        return '', 0


class _MHTestCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.mh_file = self._tmp.name + '/mh.popt'
        self.userdb = _FakeUserDB()
        for target, value in ((ax25MHList, 'CFG_mh_data_file'), ):
            p = mock.patch.object(target, value, self.mh_file)
            p.start()
            self.addCleanup(p.stop)
        p = mock.patch.object(ax25MHList, 'USER_DB', self.userdb)
        p.start()
        self.addCleanup(p.stop)
        self.mh = ax25Statistics.MH(SimpleNamespace(api=SimpleNamespace(set_dxAlarm=lambda: None)))

    def tearDown(self):
        self._tmp.cleanup()

    def _feed(self, frame, port=0):
        self.mh.mh_input(frame, port, tx=False)
        self.assertTrue(self.mh.mh_task())


class TestMyHeard(unittest.TestCase):
    def test_entries_do_not_share_containers(self):
        a, b = MyHeard(), MyHeard()
        self.assertIsNot(a.to_calls, b.to_calls)
        self.assertIsNot(a.all_routes, b.all_routes)
        self.assertIsNot(a.to_calls, MyHeard.to_calls)

    def test_repair_shared_containers(self):
        shared_routes, shared_to = [['X'], ['Y']], {'CQ': {}}
        db = {0: {}}
        for call in ('A', 'B'):
            ent = MyHeard()
            ent.own_call, ent.route, ent.last_dest = call, [f'D-{call}'], 'CQ'
            ent.all_routes, ent.to_calls = shared_routes, shared_to
            db[0][call] = ent
        own = MyHeard()
        own.all_routes = [['Z']]
        db[0]['C'] = own
        self.assertEqual(_repair_shared_containers(db), 2)
        self.assertEqual(db[0]['A'].all_routes, [['D-A']])
        self.assertEqual(list(db[0]['B'].to_calls['CQ']), ['D-B'])
        self.assertEqual(db[0]['C'].all_routes, [['Z']])


class TestMHList(_MHTestCase):
    def test_routes_are_per_station(self):
        """Regression: all_routes/to_calls were shared by all new entries."""
        self._feed(_frame('AAA', vias=[('DIGI1', True)]))
        self._feed(_frame('BBB', to='QST'))
        a = self.mh.mh_get_data_fm_call('AAA')
        b = self.mh.mh_get_data_fm_call('BBB')
        self.assertEqual(a.all_routes, [['DIGI1']])
        self.assertEqual(b.all_routes, [[]])
        self.assertEqual(list(b.to_calls), ['QST'])

    def test_port_group_copy_counts_channel_not_mh(self):
        """DEV-AX25 D0/B5: the second copy of a frame in a port group goes to the port statistic only."""
        frame = _frame('MD1AAA', flag='UI', raw_len=40)
        with mock.patch.object(self.mh.port_statistic, 'add_frame') as add:
            self._feed(frame, port=0)
            self.mh.mh_input(dict(frame), 1, tx=False, copy=True)
            self.assertTrue(self.mh.mh_task())
        self.assertEqual([c.args[0] for c in add.call_args_list], [0, 1])       # both channels counted
        ent = self.mh.mh_get_data_fm_call('MD1AAA')
        self.assertEqual((ent.pac_n, ent.port_id), (1, 0))                      # MH once, first port kept
        self.assertEqual(self.mh.get_port_byte_counters()[1][0], 40)             # rx bytes of port 1

    def test_first_seen_is_rx_time(self):
        rx = datetime.now() - timedelta(seconds=30)
        self._feed(_frame('AAA', rx_time=rx))
        self.assertEqual(self.mh.mh_get_data_fm_call('AAA').first_seen, rx)

    def test_userdb_lookup_uses_station_not_digi(self):
        self._feed(_frame('AAA', vias=[('DIGI1', True), ('DIGI2', False)]))
        self.assertEqual(self.mh.mh_get_data_fm_call('AAA').locator, 'LOC-AAA')
        # digi entry created by the recursive call
        self.assertEqual(self.mh.mh_get_data_fm_call('DIGI1').locator, 'LOC-DIGI1')

    def test_sorting_and_beacon(self):
        for call in ('AAA', 'BBB', 'CCC'):
            self._feed(_frame(call))
        self.assertEqual([e.own_call for e in self.mh.get_sort_mh_entry('call', True).values()],
                         ['AAA', 'BBB', 'CCC'])
        self.assertEqual([e.own_call for e in self.mh.get_sort_mh_entry('call', False).values()],
                         ['CCC', 'BBB', 'AAA'])
        self.assertEqual(self.mh.mh_out_beacon(), 'CCC BBB AAA ')

    def test_save_load_roundtrip(self):
        self._feed(_frame('AAA', vias=[('DIGI1', True)]))
        self.mh.save_mh_data()
        mh2 = ax25Statistics.MH(SimpleNamespace(api=None))
        ent = mh2.mh_get_data_fm_call('AAA')
        self.assertEqual(ent.all_routes, [['DIGI1']])

    def test_old_pickle_with_objects_loads(self):
        """Old files may contain pickled MyHeard objects of ax25.ax25_util.ax25Statistics."""
        ent = ax25Statistics.MyHeard()
        ent.own_call, ent.port_id = 'OLD', 0
        with open(self.mh_file, 'wb') as f:
            pickle.dump({0: {'OLD': ent}}, f)
        mh2 = ax25Statistics.MH(SimpleNamespace(api=None))
        self.assertEqual(mh2.mh_get_data_fm_call('OLD').own_call, 'OLD')

    def test_readers_while_tasker_writes(self):
        stop = threading.Event()
        errors = []

        def _reader():
            while not stop.is_set():
                try:
                    self.mh.get_sort_mh_entry('last', False)
                    self.mh.mh_get_data_fm_call('X', -1)
                except Exception as e:      # pragma: no cover
                    errors.append(e)
        th = threading.Thread(target=_reader)
        th.start()
        for i in range(300):
            self._feed(_frame(f'C{i}'), port=i % 3)
        stop.set()
        th.join(5)
        self.assertEqual(errors, [])

    def test_processing_error_does_not_lock_mh(self):
        with mock.patch.object(self.mh, 'process_frame', side_effect=ValueError('boom')):
            self._feed(_frame('AAA'))
        self._feed(_frame('BBB'))
        self.assertTrue(self.mh.mh_get_data_fm_call('BBB'))


class TestHeardCalls(_MHTestCase):
    """ MHList.heard_calls_since for the statistics KPI stations_heard (TESTMATRIX_PORT_KPIS T5, T9) """

    def test_repeating_digi_counts_as_station(self):
        start = datetime.now() - timedelta(minutes=1)
        self._feed(_frame('MD1AAA', vias=[('MD2DIG', True), ('MD3DIG', False)]))
        self.assertEqual(self.mh.heard_calls_since(start), {'MD1AAA', 'MD2DIG'})   # MD3DIG did not repeat yet

    def test_port_group_copy_is_not_heard(self):
        start = datetime.now() - timedelta(minutes=1)
        self.mh.mh_input(_frame('MD4CPY'), 0, tx=False, copy=True)
        self.mh.mh_task()
        self.assertEqual(self.mh.heard_calls_since(start), set())


class TestPortStatistic(unittest.TestCase):
    def test_minute_flush_and_struct(self):
        db = mock.Mock()
        stat = PortStatistic()
        stat.set_DB(db)
        stat.add_frame(1, _frame(flag='I', raw_len=30, payload_len=10))
        stat.add_frame(1, _frame(flag='RR', raw_len=15, payload_len=0))
        stat._stat_minute -= timedelta(hours=1)       # same minute() one hour earlier
        stat.add_frame(1, _frame(flag='UI'))
        stat.flush_pending()                          # the writer thread may not have run yet
        data = db.PortStat_insert_data.call_args[0][0]
        self.assertEqual((data['port_id'], data['N_pack'], data['n_I'], data['I'], data['DATA']),
                         (1, 2, 1, 30, 10))
        self.assertEqual(list(get_port_stat_struct()), list(data)[:-1])

    def test_bandwidth_buckets(self):
        stat = PortStatistic()
        t0 = datetime(2026, 1, 1, 12, 0, 5)
        stat.add_frame(0, _frame(raw_len=150, rx_time=t0))
        stat.add_frame(0, _frame(raw_len=150, rx_time=t0 + timedelta(seconds=10)))
        stat.add_frame(0, _frame(raw_len=150, rx_time=t0 + timedelta(days=2)))      # long pause
        stat._clock = lambda: (t0 + timedelta(days=2)).timestamp()
        bw = stat.get_bandwidth(0, baud=1200)       # 1500 bytes per 10 s = 100 %
        self.assertEqual(len(bw), 60)
        self.assertEqual(bw[0], 10.0)
        self.assertEqual(sum(bw), 10.0)

    def test_bandwidth_moves_on_without_traffic(self):
        """ PRIO 30 B1: no frames for a while - the old load moves out to the left and is gone """
        stat = PortStatistic()
        t0 = datetime(2026, 1, 1, 12, 0, 5)
        stat.add_frame(0, _frame(raw_len=150, rx_time=t0))
        now = [t0.timestamp()]
        stat._clock = lambda: now[0]
        self.assertEqual(stat.get_bandwidth(0, baud=1200)[0], 10.0)                    # newest first
        now[0] += 30                                                                    # 3 buckets later
        bw = stat.get_bandwidth(0, baud=1200)
        self.assertEqual((bw[0], bw[3]), (0.0, 10.0))
        gen, data = stat.get_bandwidth_all({0: 1200, 7: 9600})
        self.assertEqual((data[0][-1], data[0][-4]), (0.0, 10.0))                      # oldest first
        self.assertEqual(data[7], [0.0] * 60)                                           # port without frames
        self.assertEqual(stat.get_bandwidth_all({0: 1200})[0], gen)                     # nothing new: same gen
        now[0] += 10 * 60                                                               # 10 min quiet
        self.assertEqual(stat.get_bandwidth(0, baud=1200), [0.0] * 60)
        self.assertGreater(stat.get_bandwidth_all({0: 1200})[0], gen)
        stat.add_frame(0, _frame(raw_len=150, rx_time=datetime.fromtimestamp(now[0])))
        self.assertEqual(stat.get_bandwidth(0, baud=1200)[0], 10.0)

    def test_bandwidth_after_clock_set_back(self):
        """ Fehlerjagd 22.12.: after an NTP step back the history froze and all frames went into one bucket
        (shown as 100 %) until the clock caught up again """
        stat = PortStatistic()
        t0 = datetime(2026, 1, 1, 12, 0, 5)
        now = [t0.timestamp()]
        stat._clock = lambda: now[0]
        stat.add_frame(0, _frame(raw_len=150, rx_time=t0))
        now[0] -= 3600                                                                  # clock set back 1 h
        for sec in range(0, 60, 10):                                                    # one frame per bucket
            now[0] += 10
            stat.add_frame(0, _frame(raw_len=150, rx_time=datetime.fromtimestamp(now[0])))
        bw = stat.get_bandwidth(0, baud=1200)
        self.assertEqual(bw[:6], [10.0] * 6)                                            # newest first
        self.assertLess(max(bw), 100.0)
        now[0] += 30
        self.assertEqual(stat.get_bandwidth(0, baud=1200)[:4], [0.0, 0.0, 0.0, 10.0])   # moves on again

    def test_byte_counters(self):
        stat = PortStatistic()
        stat.count_port_bytes(2, 100, tx=True)
        stat.count_port_bytes(2, 50, tx=False)
        self.assertEqual(stat.get_port_byte_counters(), {2: (50, 100, 1, 1)})

    def test_saved_dict_has_no_shared_objects(self):
        db = {0: {'A': MyHeard(), 'B': MyHeard()}}
        out = cleanup_obj_dict(db[0])
        self.assertIsNot(out['A']['to_calls'], out['B']['to_calls'])


if __name__ == '__main__':
    unittest.main()
