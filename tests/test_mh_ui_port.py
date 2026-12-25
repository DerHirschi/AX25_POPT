""" ax25/ax25_util/mh_ui_port.py: the MH list through the S2 facade (Fern-S2 order 8 a-f/h). A real MHList without
its file (MHList.__new__) and stand-ins for UserDB and APRS; invented calls (MD<n>xxx) and RFC 5737 addresses. """
import threading
import unittest
from datetime import datetime, timedelta
from types import SimpleNamespace
from unittest import mock

import ax25.ax25_util.mh_ui_port as mp
from ax25.ax25_util.ax25MHList import MHList, MyHeard
from core.ui_port import QUERIES, LocalClient
from core.ui_port.areas import AREA_MODULES
from core.ui_port.queries import run_query
from test_ui_port_s2_facade import Rec, cid, fake_core
from ui_port_area_check import AreaContract

T0 = datetime(2026, 12, 24, 12, 0, 0)


def ent(call, port_id, minutes, route=(), axip=('', 0), pac=1):
    e = MyHeard()
    e.own_call, e.port_id, e.port = call, port_id, f'P{port_id}'
    e.first_seen = T0 - timedelta(minutes=minutes + 60)
    e.last_seen = T0 - timedelta(minutes=minutes)
    e.route, e.all_routes = list(route), [list(route)]
    e.axip_add, e.pac_n = axip, pac
    return e


class FakeMH:
    """ the methods of MHList the module calls, on a real _MH_db; MHList's own sort and DX flags """
    get_sort_mh_entry = MHList.get_sort_mh_entry
    _iter_entries = MHList._iter_entries
    mh_get_data_fm_call = MHList.mh_get_data_fm_call
    get_mh_db_by_port = MHList.get_mh_db_by_port
    proto_label = staticmethod(MHList.proto_label)
    proto_flags = staticmethod(MHList.proto_flags)

    def __init__(self, n=3):
        self._MH_db = {1: {}, 2: {}}
        for i in range(n):
            e = ent(f'MD{i % 9 + 1}AA{chr(65 + i % 26)}', 1 + i % 2, i, route=['MD9DIG'] if i % 2 else [],
                    axip=('192.0.2.7', 10093) if i == 0 else ('', 0), pac=i)
            self._MH_db[e.port_id][e.own_call] = e
        self._dx = {'MD1AAA'}
        self.resets = []
        self.cfg = {'parm_distance_alarm': 50, 'parm_alarm_ports': [1]}
        self.hist = [{'time': T0, 'call': f'MD{i}CON', 'rx': b'\x00'} for i in range(3)]

    @property
    def MH_db(self):
        return self._MH_db

    def output_sort_entr(self, n=0):                # mh_recent of core/ui_port (built in the tasker round)
        return []

    def is_dx_alarm_f_call(self, call):
        return call in self._dx

    def get_conn_hist_seq(self, seq=0):
        return 4, len(self.hist), self.hist[seq:]

    def conn_hist_store_state(self):
        return {'in_db': True, 'count': len(self.hist), 'limit': 0, 'dropped': 0, 'first_drop': None}

    def get_dx_alarm_perma_his(self):
        return {'2': {'ts': T0, 'call_str': 'MD1AAA', 'reason': 'dist'}, '1': {'ts': T0, 'call_str': 'MD2AAB'}}

    def get_alarm_cfg(self):
        return dict(self.cfg)

    def set_alarm_cfg(self, cfg):
        if cfg.get('parm_distance_alarm', 0) < 0:
            return False
        self.cfg.update(cfg)
        return True

    def reset_mainMH(self):
        self.resets.append('main')

    def reset_dxHistory(self):
        self.resets.append('dx_history')

    def reset_dx_alarm_his(self):
        self.resets.append('dx_alarm')

    def reset_conn_hist(self):
        self.resets.append('conn_hist')

    def get_netplan_data(self):
        return {1: {'MD5NOD': [['MD9DIG', 'MD5NOD'], 'bad']}, 2: {'MD6NOD': [('MD6NOD',)]}}


class FakeUserDB:
    def get_locator(self, call):
        return 'JO31AA' if call == 'MD1AAA' else ''

    def get_distance(self, call):
        return 12.5 if call == 'MD1AAA' else -1

    def get_qth(self, call):
        return 'Ort' if call == 'MD1AAA' else ''

    def get_typ(self, call):
        return 'BBS' if call == 'MD2AAB' else ''

    def get_location(self, call):              # UserDB: (0, 0, '') unknown
        return (50.5, 7.25, 'JO30AM') if call == 'MD1AAA' else (0, 0, '')


def mh_core(mh=None):
    core = fake_core()
    core.mh = mh if mh is not None else FakeMH()
    core.get_mh = lambda: core.mh
    core.get_userDB = lambda: FakeUserDB()
    core.get_aprs_ais = lambda: SimpleNamespace(get_symbol_fm_node_tab=lambda call: ('/', 'B'))
    return core


class TestMhUiPortContract(AreaContract, unittest.TestCase):
    MODULE = 'ax25.ax25_util.mh_ui_port'
    AREA = 'mh'
    SAMPLE_ARGS = {'call': 'MD1AAA', 'port_id': 1, 'what': 'dx_alarm', 'cfg': {'parm_distance_alarm': 40},
                   'since': 0, 'paths': {'MD5NOD': ['MD9DIG', 'MD5NOD']}}

    def make_core(self):
        return mh_core()


class Base(unittest.TestCase):
    def setUp(self):
        self.core = mh_core()
        self.addCleanup(self.core.ui_jobs.stop, 2.0)
        self.core.ui_tasker_thread = threading.current_thread()

    def q(self, name, role='operator', **args):
        return run_query(self.core, 'local', role, name, args, client=cid(self.core, 'local', role))

    def q_err(self, name, role='operator', **args):
        with self.assertRaises(Exception) as ctx:
            run_query(self.core, 'local', role, name, args, client=cid(self.core, 'local', role))
        return ctx.exception

    def cmd(self, name, role='admin', **args):
        client = LocalClient(self.core, role=role)
        rec = Rec()
        client.subscribe(rec, kinds={'job_done'})
        client.call(name, **args)
        self.core.ui_jobs.run_fast()
        self.core.ui_events.drain_owned()
        return [f for k, f in rec.got if k == 'job_done'][-1]


class TestList(Base):
    def test_registered_in_areas(self):
        self.assertIn('ax25.ax25_util.mh_ui_port', AREA_MODULES)

    def test_rows_with_userdb_aprs_and_dx(self):
        page = self.q('mh.list')
        self.assertEqual((page['total'], page['offset']), (3, 0))
        first = page['rows'][0]
        self.assertEqual(first['call'], 'MD1AAA')                 # heard last
        self.assertEqual((first['locator'], first['distance'], first['qth']), ('JO31AA', 12.5, 'Ort'))
        self.assertEqual(first['aprs_symbol'], ['/', 'B'])
        self.assertTrue(first['dx_alarm'])
        self.assertEqual(first['last_seen'], T0.timestamp())
        self.assertEqual(page['rows'][1]['typ'], 'BBS')
        self.assertNotIn('axip', str(page))                       # AXIP addresses only in mh.axip (admin)
        self.assertNotIn('192.0.2.7', str(page))

    def test_sort_port_filter_and_pages(self):
        core = mh_core(FakeMH(n=25))
        self.core = core
        self.addCleanup(core.ui_jobs.stop, 2.0)
        core.ui_tasker_thread = threading.current_thread()
        page = self.q('mh.list', sort='call', reverse=True, port_id=2, offset=2, limit=3)
        calls = [r['call'] for r in page['rows']]
        self.assertEqual(page['total'], 12)
        self.assertEqual(calls, sorted(calls))
        self.assertTrue(all(r['port_id'] == 2 for r in page['rows']))
        self.assertEqual(len(page['rows']), 3)

    def test_bad_arguments(self):
        self.q_err('mh.list', sort='nope')
        self.q_err('mh.list', limit=mp.LIST_MAX + 1)
        self.q_err('mh.list', offset=-1)
        self.q_err('mh.list', port_id=-2)

    def test_axip_admin_only(self):
        self.assertEqual(QUERIES['mh.axip'].role, 'admin')
        self.assertEqual(self.q('mh.axip', role='admin'),
                         [{'call': 'MD1AAA', 'port_id': 1, 'addr': ['192.0.2.7', 10093], 'fail': 0,
                           'direct': True, 'last_seen': T0.timestamp()}])

    def test_axip_direct_and_last_seen(self):
        # BBS-116 (AXIP proposal in the partner tab): heard over a digi is not direct; no time -> None
        e = ent('MD2AXB', 2, 5, route=['MD9DIG'], axip=('192.0.2.8', 10094))
        e.last_seen = None
        self.core.get_mh()._MH_db[2][e.own_call] = e
        rows = {r['call']: r for r in self.q('mh.axip', role='admin')}
        self.assertEqual((rows['MD2AXB']['direct'], rows['MD2AXB']['last_seen']), (False, None))
        self.assertEqual((rows['MD1AAA']['direct'], rows['MD1AAA']['last_seen']), (True, T0.timestamp()))
        self.assertEqual([r['call'] for r in self.q('mh.axip', role='admin', port_id=2)], ['MD2AXB'])
        self.q_err('mh.axip', role='operator')

    def test_no_mh(self):
        self.core.get_mh = lambda: None
        self.assertIn('no MH list', str(self.q_err('mh.list')))

    def test_broken_userdb_only_empties_columns(self):
        self.core.get_userDB = lambda: SimpleNamespace(get_locator=mock.Mock(side_effect=KeyError('x')))
        row = self.q('mh.list')['rows'][0]
        self.assertEqual((row['locator'], row['distance'], row['typ']), ('', -1, ''))


class TestHistoryAndStation(Base):
    def test_conn_hist_stream(self):
        got = self.q('mh.conn_hist')
        self.assertEqual((got['gen'], got['seq'], got['more']), (4, 3, False))
        self.assertEqual(got['entries'][0]['time'], {'__time__': T0.timestamp()})
        self.assertEqual(got['entries'][0]['rx'], {'__bytes__': '00'})
        self.assertTrue(got['store']['in_db'])
        self.assertEqual(self.q('mh.conn_hist', since=3)['entries'], [])
        self.q_err('mh.conn_hist', since=-1)

    def test_conn_hist_real_schema(self):
        """ an entry as the connection manager writes it (cfg/default_config): every field of the real schema """
        import inspect
        from cfg.default_config import getNew_ConnHistory_struc
        from core.ui_port.streams import unpack
        sample = {'ch_id': 1, 'port_id': 1, 'from_call': 'MD1AAA', 'own_call': 'MD2BBB', 'via': ['MD9DIG'],
                  'locator': 'JO31AA', 'distance': 12, 'typ': 'BBS', 'conn_incoming': True, 'time': T0,
                  'disco': True, 'inter_connect': False, 'duration': timedelta(minutes=2, seconds=3.5),
                  'tx_bytes_n': 10, 'rx_bytes_n': 20, 'tx_pack_n': 1, 'rx_pack_n': 2, 'image_typ': ''}
        params = list(inspect.signature(getNew_ConnHistory_struc).parameters)
        self.assertEqual(sorted(params), sorted(sample))      # a new field in the schema: extend this test
        self.core.mh.hist = [getNew_ConnHistory_struc(**sample)]
        got = self.q('mh.conn_hist')['entries'][0]
        self.assertEqual(got['duration'], 123.5)
        self.assertEqual(unpack(got)['time'], T0)
        self.assertEqual(sorted(got), sorted(sample))

    def test_conn_hist_in_pieces(self):
        self.core.mh.hist = [{'n': i} for i in range(mp.HIST_MAX + 20)]
        got = self.q('mh.conn_hist')
        self.assertEqual((len(got['entries']), got['seq'], got['more']), (mp.HIST_MAX, mp.HIST_MAX, True))
        rest = self.q('mh.conn_hist', since=got['seq'])
        self.assertEqual(([e['n'] for e in rest['entries']][0], rest['more']), (mp.HIST_MAX, False))

    def test_dx_history_sorted(self):
        hist = self.q('mh.dx_alarm_history')
        self.assertEqual([h['call_str'] for h in hist], ['MD2AAB', 'MD1AAA'])

    def test_station(self):
        st = self.q('mh.station', call='md1aaa')
        self.assertEqual((st['call'], st['dx_alarm'], st['all_routes']), ('MD1AAA', True, [[]]))
        self.assertIsNone(self.q('mh.station', call='MD9ZZZ'))
        self.q_err('mh.station', call='')


class TestAlarmAndReset(Base):
    def test_alarm_cfg_read_and_set(self):
        self.assertEqual(self.q('mh.alarm_cfg')['parm_distance_alarm'], 50)
        self.assertTrue(self.cmd('mh.set_alarm_cfg', cfg={'parm_distance_alarm': 80})['ok'])
        self.assertEqual(self.core.mh.cfg['parm_distance_alarm'], 80)
        self.assertEqual(self.cmd('mh.set_alarm_cfg', cfg={'parm_distance_alarm': -1})['error'],
                         'invalid alarm settings')

    def test_set_needs_admin(self):
        with self.assertRaises(Exception):
            self.cmd('mh.set_alarm_cfg', role='operator', cfg={'parm_distance_alarm': 80})
        self.assertEqual(self.core.mh.cfg['parm_distance_alarm'], 50)

    def test_reset_each_list(self):
        for what in mp.RESETS:
            self.assertTrue(self.cmd('mh.reset', what=what)['ok'], what)
        self.assertEqual(self.core.mh.resets, list(mp.RESETS))
        self.assertFalse(self.cmd('mh.reset', what='all')['ok'])
        self.assertEqual(len(self.core.mh.resets), len(mp.RESETS))


class NetplanMH:
    """ the real MH netplan methods (ax25Statistics.MH) on plain dicts """
    from ax25.ax25_util.ax25Statistics import MH as _MH
    add_netplan_paths = _MH.add_netplan_paths
    get_netplan_data = _MH.get_netplan_data

    def __init__(self):
        self._path_data = {}


class TestNetplanAdd(Base):
    """ KOORDINATION>STATISTIK-74/76: the pacman window (gui_pacman) feeds the netplan over the facade; one hop
        list per node with limits (review P1), invalid entries dropped one by one (P3) """

    def setUp(self):
        super().setUp()
        self.mh = NetplanMH()
        self.core.get_mh = lambda: self.mh

    def add(self, port_id=1, **paths):
        res = self.cmd('mh.netplan_add', role='operator', port_id=port_id, paths=paths)
        self.assertTrue(res['ok'], res)
        return res['result']

    def test_merged_into_one_list_per_node(self):
        self.assertEqual(self.add(md5nod=['MD9DIG', 'MD5NOD'], MD6NOD=['MD6NOD']), {'added': 3, 'dropped': 0})
        self.assertEqual(self.add(MD5NOD=['MD9DIG', 'MD5NOD']), {'added': 0, 'dropped': 0})      # again
        self.assertEqual(self.add(MD5NOD=['MD9DIG', 'MD5NOD', 'MD7XXX']), {'added': 1, 'dropped': 0})
        self.assertEqual(self.q('mh.netplan', port_id=1),
                         {1: {'MD5NOD': [['MD9DIG', 'MD5NOD', 'MD7XXX']], 'MD6NOD': [['MD6NOD']]}})

    def test_growing_list_stays_linear(self):
        # review P1: the GUI sends the growing union of a node's hops; before, each step was a list of its own
        for n in range(1, 201):
            self.add(MD5NOD=[f'MD{i % 9}X{i}' for i in range(max(0, n - 32), n)])
        lists = self.mh.get_netplan_data()[1]['MD5NOD']
        self.assertEqual(len(lists), 1)
        from ax25.ax25_util import ax25Statistics as st
        self.assertEqual(len(lists[0]), st.NETPLAN_HOPS_PER_NODE)
        self.assertEqual(lists[0][-1], 'MD1X199')                                         # the newest kept

    def test_node_limits(self):
        from ax25.ax25_util import ax25Statistics as st
        with mock.patch.object(st, 'NETPLAN_NODES_PER_PORT', 3), mock.patch.object(st, 'NETPLAN_NODES_TOTAL', 4):
            self.assertEqual(self.add(**{f'MD{i}AAA': ['MD9DIG'] for i in range(1, 6)}),
                             {'added': 3, 'dropped': 2})
            self.assertEqual(self.add(port_id=2, MD1BBB=['MD9DIG'], MD2BBB=['MD9DIG']),
                             {'added': 1, 'dropped': 1})                                  # total 4
            self.assertEqual(self.add(MD1AAA=['MD8DIG']), {'added': 1, 'dropped': 0})    # known node: merged

    def test_invalid_entries_dropped_one_by_one(self):
        # review P3: one bad name no longer costs the other nodes of the batch
        paths = {'MD5NOD': ['MD9DIG', 'MD 9', 'Ä1X', 5], 'MD5 NOD': ['MD9DIG'], '': ['MD9DIG'], 'X' * 17: [],
                 'MD6NOD': 'MD6NOD', 'MD7NOD': ['MD9DIG'] * 0 + [f'MD{i % 9}H{i}' for i in range(40)]}
        res = self.add(**paths)
        self.assertEqual(res['dropped'], 3 + 4 + 8)          # 3 hops, 4 nodes (bad name or no list), 8 over 32 hops
        data = self.mh.get_netplan_data()[1]
        self.assertEqual(sorted(data), ['MD5NOD', 'MD7NOD'])
        self.assertEqual(data['MD5NOD'], [['MD9DIG']])
        self.assertEqual(data['MD7NOD'][0][0], 'MD8H8')                                  # the newest 32

    def test_refused(self):
        from core.ui_port.commands import CommandRefused

        def refused(role='operator', **args):
            try:      # a wrong type or role is refused at once, a bad value in the job (job_done ok False)
                return not self.cmd('mh.netplan_add', role=role, **args)['ok']
            except CommandRefused:
                return True
        for args in (dict(port_id=-1, paths={}), dict(port_id='1', paths={}), dict(port_id=1, paths=[]),
                     dict(port_id=1, paths={f'MD{i}N': [] for i in range(mp.NETPLAN_NODES_MAX + 1)})):
            self.assertTrue(refused(**args), args)
        self.assertEqual(self.mh.get_netplan_data(), {})
        self.assertTrue(refused(role='viewer', port_id=1, paths={}))
        self.core.get_mh = lambda: None
        self.assertTrue(refused(port_id=1, paths={'MD5NOD': []}))


class TestNetplanLoad(unittest.TestCase):
    """ review P1: a netplan of an older version (one list per grown hop list) is merged and capped at loading """

    def test_old_pickle_merged_and_capped(self):
        from ax25.ax25_util import ax25Statistics as st
        grown = [[f'MD{i % 9}X{j}' for j in range(n)] for n in range(1, 101) for i in (n,)]
        old = {1: {'MD5NOD': grown, 'MD6NOD': [['MD6NOD'], ('MD9DIG', 'MD6NOD'), 'bad', [5, 'MD7DIG']],
                   'BAD': 'x'}, 2: 'x'}
        data, dropped = st.netplan_normalize(old)
        self.assertEqual(set(data), {1})
        self.assertEqual(len(data[1]['MD5NOD']), 1)
        self.assertEqual(len(data[1]['MD5NOD'][0]), st.NETPLAN_HOPS_PER_NODE)
        self.assertEqual(data[1]['MD6NOD'], [['MD6NOD', 'MD9DIG', 'MD7DIG']])
        self.assertNotIn('BAD', data[1])
        self.assertGreater(dropped, 0)
        with mock.patch.object(st, 'NETPLAN_NODES_TOTAL', 1):
            self.assertEqual(len(st.netplan_normalize(old)[0][1]), 1)

    def test_load_uses_it(self):
        from ax25.ax25_util import ax25Statistics as st
        mh = SimpleNamespace(_path_data={})
        with mock.patch.object(st.POPT_CFG, 'get_netplan_data',
                               return_value={1: {'MD5NOD': [['MD9DIG'], ['MD9DIG', 'MD5NOD']]}}):
            st.MH._load_path_data(mh)
        self.assertEqual(mh._path_data, {1: {'MD5NOD': [['MD9DIG', 'MD5NOD']]}})


class TestPlots(Base):
    def test_lat_lon(self):
        rows = {r['call']: r for r in self.q('mh.list', sort='call')['rows']}
        self.assertEqual((rows['MD1AAA']['lat'], rows['MD1AAA']['lon']), (50.5, 7.25))
        self.assertEqual((rows['MD3AAC']['lat'], rows['MD3AAC']['lon']), (None, None))
        by_port = {r['call']: r for r in self.q('mh.by_port', port_id=1)['rows']}
        self.assertEqual(by_port['MD1AAA']['lat'], 50.5)

    def test_by_port_destinations_capped(self):
        e = self.core.mh.MH_db[1]['MD1AAA']
        e.last_dest = 'MD5DST'
        e.to_calls = {f'MD{i % 9 + 1}D{i:02d}': {f'R{j}': T0 - timedelta(minutes=i * 100 + j) for j in range(25)}
                      for i in range(60)}
        e.to_calls['MD9BAD'] = 'odd'                          # not a dict: dropped
        got = {r['call']: r for r in self.q('mh.by_port', port_id=1)['rows']}['MD1AAA']
        self.assertEqual(got['last_dest'], 'MD5DST')
        dests = got['to_calls']
        self.assertEqual(len(dests), 50)                      # the newest 50 destinations
        self.assertIn('MD1D00', dests)
        self.assertNotIn('MD6D59', dests)
        self.assertEqual(len(dests['MD1D00']), 20)            # the newest 20 routes each
        self.assertIn('R0', dests['MD1D00'])
        self.assertNotIn('R24', dests['MD1D00'])
        self.assertEqual(dests['MD1D00']['R0'], (T0).timestamp())
        self.assertNotIn('to_calls', self.q('mh.list')['rows'][0])

    def test_by_port_newest_first(self):
        page = self.q('mh.by_port', port_id=1)
        self.assertEqual([r['call'] for r in page['rows']], ['MD1AAA', 'MD3AAC'])
        self.q_err('mh.by_port', port_id=-1)

    def test_paths_only_with_route_and_search(self):
        self.assertEqual(self.q('mh.paths')['rows'], [{'call': 'MD2AAB', 'port_id': 2, 'route': ['MD9DIG']}])
        self.assertEqual(self.q('mh.paths', search='md3')['rows'], [])

    def test_netplan_plain_and_filtered(self):
        self.assertEqual(self.q('mh.netplan'), {1: {'MD5NOD': [['MD9DIG', 'MD5NOD']]}, 2: {'MD6NOD': [['MD6NOD']]}})
        self.assertEqual(list(self.q('mh.netplan', port_id=2)), [2])

    def test_dama_masters(self):
        e = self.core.mh.MH_db[1]['MD1AAA']
        e.dama_master_seen = datetime.now()
        self.assertEqual(self.q('mh.dama_masters'), {1: ['MD1AAA']})


if __name__ == '__main__':
    unittest.main()
