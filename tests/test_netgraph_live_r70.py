"""PRIO 101 stage 2 (D1-D4): live paths in the core (doc/protokolle/NETZ_LAGEBILD.md §4, §10 points 7, 8, 12).

- the typed livepath event: digis and station of an accepted connection proven, an onward connect unproven with
  the kind of §3.3, 'reconnected to' goes back without a new edge;
- the path per channel (snapshot channels: path), emptied on disconnect;
- the edge list: limits, an unproven edge pushed out first (Security SHOULD 3), storage checked field by field;
- the one-time takeover of gui_pacman / netplan (HOME -> own call);
- the area net_live_edges is never exported and stays local on import (Security SHOULD 2), PRP does not hand it on;
- the picture: live edges in net.graph and net.nr_route, snapshot net.live_edges.
Calls made up (MD<n>xxx)."""
import cli  # noqa: F401  (import order)
import threading
import unittest
from types import SimpleNamespace
from unittest import mock

from cfg import cfg_transfer as T
from cfg.popt_config import Main_CFG
from cfg_tmpdir import TmpDataDirMixin
from core.netgraph import live
from core.netgraph.live import LiveEdges

NOW = 1_800_000_000.0


def accept_hops(digis, dest, proven=True):
    return [[d, 'digi', True, ''] for d in digis] + [[dest, 'dest', proven, '']]


class TestLearn(unittest.TestCase):
    def test_accept_then_onward(self):
        s = LiveEdges()
        self.assertEqual(s.learn(3, 1, 'MD1NOD', accept_hops(['MD9DIG'], 'MD2NBA'), now=NOW, reset=True), 2)
        s.learn(3, 1, 'MD1NOD', [['MD4DST', 'netrom', False, 'DST4']], now=NOW + 5)
        rows = {(r[0], r[1], r[3]): r for r in s.rows()}
        self.assertTrue(rows[('MD1NOD', 'MD9DIG', 'digi')][7])
        self.assertTrue(rows[('MD9DIG', 'MD2NBA', 'dest')][7])
        onward = rows[('MD2NBA', 'MD4DST', 'netrom')]
        self.assertFalse(onward[7])
        self.assertEqual(onward[2], 1)                               # the port of this connection (F5)
        self.assertEqual([h['call'] for h in s.path(3)], ['MD9DIG', 'MD2NBA', 'MD4DST'])
        self.assertEqual(s.path(3)[-1]['kind'], 'netrom')

    def test_reconnected_back_no_edge(self):
        s = LiveEdges()
        s.learn(2, 0, 'MD1NOD', accept_hops([], 'MD2NBA'), now=NOW, reset=True)
        s.learn(2, 0, 'MD1NOD', [['MD5USR', 'uncertain', False, '']], now=NOW + 1)
        n = len(s)
        self.assertEqual(s.learn(2, 0, 'MD1NOD', [['MD2NBA', 'uncertain', False, '']], now=NOW + 2), 0)
        self.assertEqual(len(s), n)
        self.assertEqual([h['call'] for h in s.path(2)], ['MD2NBA'])

    def test_reset_and_new_connection(self):
        s = LiveEdges()
        s.learn(2, 0, 'MD1NOD', accept_hops([], 'MD2NBA'), now=NOW, reset=True)
        s.reset(2)
        self.assertEqual(s.path(2), [])
        s.learn(2, 0, 'MD1NOD', accept_hops([], 'MD3NBB'), now=NOW, reset=True)
        self.assertEqual([h['call'] for h in s.path(2)], ['MD3NBB'])

    def test_channel_zero_keeps_no_path(self):
        s = LiveEdges()
        self.assertEqual(s.learn(0, 0, 'MD1NOD', accept_hops([], 'MD2NBA'), now=NOW, reset=True), 1)
        self.assertEqual(s.path(0), [])
        self.assertEqual(s.learn(0, 0, 'MD1NOD', [['MD4DST', 'uncertain', False, '']], now=NOW), 0)

    def test_bad_names_refused(self):
        s = LiveEdges()
        hops = [['HOME', 'digi', True, ''], ['', 'dest', True, ''], ['MD2NBA', 'radio', True, ''],
                ['TOO-LONG-NAME', 'dest', True, ''], ['MD2\x07', 'dest', True, ''], 'MD2NBA', ['MD2NBA', 'dest', 1, '']]
        s.learn(1, 0, 'MD1NOD', hops, now=NOW, reset=True)
        self.assertEqual(s.refused, 6)
        self.assertEqual(s.rows()[0][7], False)                     # proven only with True itself
        self.assertEqual(len(s), 1)

    def test_path_limit(self):
        s = LiveEdges()
        s.learn(1, 0, 'MD1NOD', [['MD%04d' % i, 'uncertain', False, ''] for i in range(40)], now=NOW, reset=True)
        self.assertEqual(len(s.path(1)), 32)
        self.assertEqual(s.path(1)[-1]['call'], 'MD0039')

    def test_proven_sticks(self):
        s = LiveEdges()
        s.learn(1, 0, 'MD1NOD', accept_hops([], 'MD2NBA'), now=NOW, reset=True)
        s.learn(1, 0, 'MD1NOD', accept_hops([], 'MD2NBA', proven=False), now=NOW + 9, reset=True)
        self.assertEqual(len(s), 1)
        self.assertEqual(s.rows()[0][6:], [2, True])


class TestLimits(unittest.TestCase):
    def test_unproven_goes_first_successors(self):
        s = LiveEdges(next_max=3)
        s.learn(1, 0, 'MD1NOD', accept_hops([], 'MD2AAA'), now=NOW, reset=True)            # proven, oldest
        for i, call in enumerate(('MD2BBB', 'MD2CCC', 'MD2DDD')):
            s.learn(1, 0, 'MD1NOD', [[call, 'uncertain', False, '']], now=NOW + 10 + i, reset=True)
        targets = {r[1] for r in s.rows()}
        self.assertIn('MD2AAA', targets)                            # proven: kept although oldest
        self.assertNotIn('MD2BBB', targets)                         # the oldest unproven one went
        self.assertEqual(len(s), 3)

    def test_flood_of_node_texts_keeps_proven(self):
        s = LiveEdges(edges_max=50, port_max=50, next_max=64)
        for i in range(10):
            s.learn(1, 0, 'MD1NOD', accept_hops([], 'MD3%03d' % i), now=NOW + i, reset=True)
        for i in range(500):
            s.learn(2, 0, 'MD1NOD', [['MD4%03d' % i, 'uncertain', False, '']], now=NOW + 100 + i, reset=True)
        rows = s.rows()
        self.assertEqual(len(rows), 50)
        self.assertEqual(sum(1 for r in rows if r[7]), 10)

    def test_only_proven_left_the_oldest_goes(self):
        s = LiveEdges(edges_max=3)
        for i in range(4):
            s.learn(1, i, 'MD1NOD', accept_hops([], 'MD3%03d' % i), now=NOW + i, reset=True)
        self.assertEqual({r[1] for r in s.rows()}, {'MD3001', 'MD3002', 'MD3003'})

    def test_per_port(self):
        s = LiveEdges(port_max=2)
        for i in range(3):
            s.learn(1, 5, 'MD%dAAA' % i, accept_hops([], 'MD%dBBB' % i), now=NOW + i, reset=True)
        s.learn(1, 6, 'MD9AAA', accept_hops([], 'MD9BBB'), now=NOW, reset=True)
        self.assertEqual(sorted(r[2] for r in s.rows()), [5, 5, 6])

    def test_trim_scans_only_on_overflow(self):
        """ Security KANN 2 (SECURITY>CORE-65): below every limit the edge list is not scanned; the counters
        follow deletions, so a limit is hit again exactly when it is passed """
        class Counted(dict):
            scans = 0

            def __iter__(self):
                Counted.scans += 1
                return super().__iter__()

        s = LiveEdges(edges_max=4, port_max=4, next_max=4)
        s._edges = Counted()
        for i in range(4):
            s.learn(1, 5, 'MD1NOD', accept_hops([], 'MD3%03d' % i), now=NOW + i, reset=True)
        self.assertEqual(Counted.scans, 0)
        s.learn(1, 5, 'MD1NOD', accept_hops([], 'MD3004'), now=NOW + 4, reset=True)
        self.assertGreater(Counted.scans, 0)
        for i in range(5, 10):
            s.learn(1, 5, 'MD1NOD', accept_hops([], 'MD3%03d' % i), now=NOW + i, reset=True)
        self.assertEqual(len(s.rows()), 4)
        self.assertEqual(s._n_from, {'MD1NOD': 4})
        self.assertEqual(s._n_port, {5: 4})


class TestStorage(unittest.TestCase):
    def test_round_trip(self):
        s = LiveEdges()
        s.learn(1, 2, 'MD1NOD', accept_hops(['MD9DIG'], 'MD2NBA'), now=NOW, reset=True)
        s.migrated = True
        area = s.dump()
        self.assertFalse(s.dirty)
        t = LiveEdges()
        self.assertEqual(t.load(area), 2)
        self.assertEqual(t.rows(), s.rows())
        self.assertTrue(t.migrated)
        self.assertEqual(area['version'], 1)

    def test_broken_entries_counted(self):
        good = ['MD1NOD', 'MD2NBA', 1, 'dest', NOW, NOW, 3, True]
        broken = [['MD1NOD', 'MD2NBA', 1, 'radio', NOW, NOW, 1, True], ['MD1NOD', 'MD1NOD', 1, 'dest', NOW, NOW, 1, True],
                  ['MD1NOD', 'HOME', 1, 'dest', NOW, NOW, 1, True], ['MD1NOD', 'MD2NBA', '1', 'dest', NOW, NOW, 1, True],
                  ['MD1NOD', 'MD2NBA', 300, 'dest', NOW, NOW, 1, True], ['MD1NOD', 'MD2NBA', 1, 'dest', NOW, NOW, 0, True],
                  ['MD1NOD', 'MD2NBA', 1, 'dest', NOW, NOW - 5, 1, True], ['MD1NOD', 'MD2NBA', 1, 'dest', NOW, NOW, 1, 1],
                  ['MD1NOD', 'MD2NBA', 1, 'dest', 'x', NOW, 1, True], ['MD1NOD'], None, 'text']
        s = LiveEdges()
        self.assertEqual(s.load({'version': 1, 'migrated': True, 'edges': [good] + broken}), 1)
        self.assertEqual(s.refused, len(broken))
        for area in (None, [], 'x', {'edges': 'x'}, {'edges': None}):
            self.assertEqual(LiveEdges().load(area), 0)

    def test_load_keeps_limits(self):
        rows = [['MD1NOD', 'MD2%03d' % i, 1, 'uncertain', NOW + i, NOW + i, 1, False] for i in range(100)]
        rows.append(['MD1NOD', 'MD3AAA', 1, 'dest', NOW - 999, NOW - 999, 1, True])
        s = LiveEdges(next_max=10)
        self.assertEqual(s.load({'edges': rows}), 10)
        targets = {r[1] for r in s.rows()}
        self.assertIn('MD3AAA', targets)
        self.assertIn('MD2099', targets)


class TestMigrate(unittest.TestCase):
    PACMAN = {3: ({'HOME': ['MD9DIG'], 'MD9DIG': ['MD2NBA', 'HOME', 'bad name']}, 'MD2NBA', 42)}
    NETPLAN = {1: {'HOME': [['MD2NBA', 'MD3NBB']], 'MD2NBA': [['MD4DST']]}, 'x': {}}

    def test_once_and_uncertain(self):
        s = LiveEdges()
        n = s.migrate(self.PACMAN, self.NETPLAN, lambda port: 'MD1NOD', now=NOW)
        self.assertEqual(n, 6)
        rows = {(r[0], r[1], r[2]) for r in s.rows()}
        self.assertEqual(rows, {('MD1NOD', 'MD9DIG', -1), ('MD9DIG', 'MD2NBA', -1), ('MD9DIG', 'MD1NOD', -1),
                                ('MD1NOD', 'MD2NBA', 1), ('MD1NOD', 'MD3NBB', 1), ('MD2NBA', 'MD4DST', 1)})
        self.assertTrue(all(r[3] == 'uncertain' and r[7] is False and r[6] == 1 for r in s.rows()))
        self.assertTrue(s.migrated)
        self.assertEqual(s.refused, 2)                               # 'bad name', port 'x'
        self.assertEqual(s.migrate(self.PACMAN, self.NETPLAN, lambda port: 'MD1NOD', now=NOW), 0)

    def test_home_without_own_call_refused(self):
        s = LiveEdges()
        s.migrate({}, {1: {'HOME': [['MD2NBA']]}}, lambda port: '', now=NOW)
        self.assertEqual(len(s), 0)
        self.assertEqual(s.refused, 1)

    def test_home_for_port(self):
        cfg = SimpleNamespace(get_stationCalls_fm_port=lambda p: {1: ['MD5ABC'], 2: ['MD5ABC', 'MD6ABC']}.get(p, []),
                              get_stat_CFG_keys=lambda: ['MD7MAI', 'MD5ABC'])
        self.assertEqual(live._home(cfg, 1), 'MD5ABC')
        self.assertEqual(live._home(cfg, 2), 'MD7MAI')
        self.assertEqual(live._home(cfg, -1), 'MD7MAI')

    def test_start_store_takes_over_once(self):
        stored = {}
        cfg = SimpleNamespace(get_net_live_edges=lambda: dict(stored), get_pacman_data=lambda: self.PACMAN,
                              get_netplan_data=lambda: self.NETPLAN, get_stationCalls_fm_port=lambda p: ['MD1NOD'],
                              get_stat_CFG_keys=lambda: ['MD1NOD'], set_net_live_edges=stored.update)
        first = live.start_store(SimpleNamespace(), cfg)
        self.assertEqual(len(first), 6)
        self.assertTrue(stored['migrated'])
        cfg.get_pacman_data = lambda: {3: ({'MD5NEW': ['MD6NEW']}, '', 1)}
        second = live.start_store(SimpleNamespace(), cfg)
        self.assertEqual(second.rows(), first.rows())               # no second takeover

    def test_save_only_when_changed(self):
        saved = []
        cfg = SimpleNamespace(set_net_live_edges=saved.append)
        s = LiveEdges()
        core = SimpleNamespace(net_live=s)
        live.save_store(core, cfg=cfg)
        self.assertEqual(saved, [])
        s.learn(1, 0, 'MD1NOD', accept_hops([], 'MD2NBA'), now=NOW, reset=True)
        live.save_store(core, cfg=cfg)
        live.save_store(core, cfg=cfg)
        self.assertEqual(len(saved), 1)


class TestConfigArea(TmpDataDirMixin, unittest.TestCase):
    AREA = {'version': 1, 'migrated': True, 'edges': [['MD1NOD', 'MD2NBA', 1, 'dest', NOW, NOW, 1, True]]}

    def test_runtime_never_exported(self):
        from cfg.schema import RUNTIME_SECTIONS
        self.assertIn('net_live_edges', RUNTIME_SECTIONS)
        cfg = Main_CFG()
        cfg.set_net_live_edges(self.AREA)
        self.assertEqual(cfg.get_net_live_edges(), self.AREA)
        text = T.dumps_export(T.build_export(cfg, with_secrets=True))
        self.assertNotIn('net_live_edges', text)
        self.assertNotIn('MD2NBA', text)

    def test_import_keeps_local(self):
        src = Main_CFG()
        src.set_net_live_edges({'version': 1, 'migrated': True,
                                'edges': [['MD5OTH', 'MD6OTH', 1, 'dest', NOW, NOW, 1, True]]})
        doc = T.loads_export(T.dumps_export(T.build_export(src, with_secrets=True)))
        doc['sections'].setdefault('gui', {})['net_live_edges'] = {'edges': [['MD5OTH', 'MD6OTH', 1, 'dest', 1, 1, 1, True]]}
        dst = Main_CFG()
        dst.set_net_live_edges(self.AREA)
        try:
            T.apply_import(dst, doc, backup=False)
        except T.TransferError:
            pass                    # a refused section is as good: nothing of it is written
        self.assertEqual(dst.get_net_live_edges(), self.AREA)

    def test_prp_does_not_hand_it_on(self):
        from prp.prp_admin import cfg_apply
        from prp.prp_admin.prp_admin_modules import prpAdminMod_config as prp_cfg
        self.assertIn('net_live_edges', cfg_apply.RUNTIME_KEYS)
        self.assertIn('net_live_edges', prp_cfg._LARGE_NON_CFG_KEYS)

    def test_setter_takes_only_a_dict(self):
        cfg = Main_CFG()
        cfg.set_net_live_edges(self.AREA)
        for bad in (None, [], {}, 'x'):
            cfg.set_net_live_edges(bad)
        self.assertEqual(cfg.get_net_live_edges(), self.AREA)
        got = cfg.get_net_live_edges()
        got['edges'].clear()
        self.assertEqual(len(cfg.get_net_live_edges()['edges']), 1)     # a copy


class _Events:
    def __init__(self):
        self.got = []

    def publish(self, kind, **fields):
        self.got.append((kind, fields))
        return 1


class TestSites(unittest.TestCase):
    def _manager(self, core):
        from core.connection_manager import ConnectionManager
        cm = ConnectionManager.__new__(ConnectionManager)
        cm._popt_handler = core
        cm._gui = lambda: None
        cm.update_conn_history = lambda conn, disco=False: None
        return cm

    def test_accept_and_end(self):
        core = SimpleNamespace(net_live=LiveEdges(), ui_events=_Events())
        cm = self._manager(core)
        conn = SimpleNamespace(ch_index=4, to_call_str='MD2NBA', my_call_str='MD1NOD', via_calls=['MD9DIG'],
                               port_id=1, is_incoming_connection=lambda: False, call_unproven=False,
                               send_sys_Msg_to_gui=lambda m: None, uid='u1')
        cm.accept_new_connection(conn)
        ev = [f for k, f in core.ui_events.got if k == 'livepath'][0]
        self.assertEqual(ev['node'], 'MD2NBA')
        self.assertEqual(ev['path'], ['MD9DIG'])                    # the old fields stay
        self.assertEqual(ev['my_call'], 'MD1NOD')
        self.assertEqual(ev['hops'], [['MD9DIG', 'digi', True, ''], ['MD2NBA', 'dest', True, '']])
        self.assertEqual(len(core.net_live), 2)
        self.assertEqual([h['call'] for h in core.net_live.path(4)], ['MD9DIG', 'MD2NBA'])
        with mock.patch('core.connection_manager.LOG_BOOK'):
            cm.end_connection(SimpleNamespace(to_call_str='MD2NBA', ch_index=4, my_call_str='MD1NOD', uid='u1',
                                              port_id=1))
        self.assertEqual(core.net_live.path(4), [])
        resets = [f for k, f in core.ui_events.got if k == 'livepath' and f.get('reset')]
        self.assertEqual(len(resets), 1)
        # P151 (e44db5fb1): the reset names the connection it ends (uid, gen), so a window drops only its path
        self.assertEqual({k: resets[0][k] for k in ('ch_id', 'reset', 'uid')}, {'ch_id': 4, 'reset': True, 'uid': 'u1'})
        self.assertIsInstance(resets[0]['gen'], int)

    def test_accept_unproven_call(self):
        core = SimpleNamespace(net_live=LiveEdges(), ui_events=_Events())
        conn = SimpleNamespace(ch_index=4, to_call_str='MD2NBA', my_call_str='MD1NOD', via_calls=[], port_id=1,
                               is_incoming_connection=lambda: True, call_unproven=True,
                               send_sys_Msg_to_gui=lambda m: None, uid='u1')
        self._manager(core).accept_new_connection(conn)
        self.assertFalse(core.net_live.rows()[0][7])

    def test_core_without_store(self):
        core = SimpleNamespace(ui_events=_Events())
        conn = SimpleNamespace(ch_index=4, to_call_str='MD2NBA', via_calls=[], port_id=1,
                               is_incoming_connection=lambda: True, send_sys_Msg_to_gui=lambda m: None)
        self._manager(core).accept_new_connection(conn)
        self.assertEqual([k for k, _f in core.ui_events.got].count('livepath'), 1)

    def test_learn_failure_never_raises(self):
        store = SimpleNamespace(learn=mock.Mock(side_effect=RuntimeError('x')))
        with self.assertLogs('PoPT', level='ERROR'):
            hops = live.learn_livepath(SimpleNamespace(net_live=store), 1, 0, 'MD1NOD', [('MD2NBA', 'dest', True, '')])
        self.assertEqual(hops, [['MD2NBA', 'dest', True, '']])

    def test_event_hops_only_checked(self):
        """ Security KANN 1 (SECURITY>CORE-65): the event carries only hops the store would take, in its form """
        hops = live.learn_livepath(None, 1, 0, 'MD1NOD', [('md2nba', 'dest', 1, 'ALIASLONG'), ('MD3\x07X', 'digi', True, ''),
                                                          ('MD4XXX', 'bogus', True, ''), 'MD5XXX', ('MD6XXX', 'digi', True, 'A\x07B'), ('MD7XXX', 'netrom', True, 'nod7')])
        self.assertEqual(hops, [['MD2NBA', 'dest', False, ''], ['MD6XXX', 'digi', True, ''],
                                ['MD7XXX', 'netrom', True, 'NOD7']])

    def test_onward_kind(self):
        peers = [SimpleNamespace(call='MD2NBA')]
        nodes = {'MD4DST': SimpleNamespace(alias='DST4')}
        ent = SimpleNamespace(port_id=1, path_stats={'MD3NBB': [NOW, NOW, 2]})
        mh = SimpleNamespace(get_sort_mh_entry=lambda flag_str='last', reverse=False: {'MD7USR': ent})
        core = SimpleNamespace(get_routing_engine=lambda: SimpleNamespace(db=SimpleNamespace(peers=peers, nodes=nodes)),
                               get_mh=lambda: mh)
        self.assertEqual(live.onward_kind(core, 'MD2NBA', 'MD4DST', 1), 'netrom')
        self.assertEqual(live.onward_kind(core, 'MD2NBA', 'DST4', 1), 'netrom')         # by alias
        self.assertEqual(live.onward_kind(core, 'MD3NBB', 'MD4DST', 1), 'uncertain')     # not our neighbour
        self.assertEqual(live.onward_kind(core, 'MD3NBB', 'MD7USR', 1), 'node_ax25')
        self.assertEqual(live.onward_kind(core, 'MD3NBB', 'MD7USR', 2), 'uncertain')     # other port
        self.assertEqual(live.onward_kind(core, 'MD2NBA', 'MD7USR', 1), 'uncertain')     # not over that node
        self.assertEqual(live.onward_kind(SimpleNamespace(), 'MD2NBA', 'MD4DST', 1), 'uncertain')
        broken = SimpleNamespace(get_routing_engine=mock.Mock(side_effect=RuntimeError), get_mh=None)
        self.assertEqual(live.onward_kind(broken, 'MD2NBA', 'MD4DST', 1), 'uncertain')

    def test_ax25_connection_site(self):
        """ the onward site in ax25Connection: learnt with kind and the old event fields kept """
        import inspect
        from ax25.ax25_l3 import ax25Connection
        # GCV-76: the site is the module function onward_rx (conn); CORE-FWDCONN-R83: the edge after confirmation
        src = inspect.getsource(ax25Connection._onward_change)
        self.assertIn("kind = onward_kind(conn._popt_handler, old_call, conn.to_call_str, conn.port_id)", src)
        self.assertIn("[[str(conn.to_call_str), kind, False, str(alias or '')]], edges=False)", src)
        self.assertIn("port_id=int(conn.port_id), path=[], my_call=str(conn.my_call_str), hops=hops)", src)
        self.assertIn("learn_onward_edge(", inspect.getsource(ax25Connection._route_decided))


class TestPicture(unittest.TestCase):
    def setUp(self):
        from core.netgraph import netgraph_ui_port as ng
        self.ng = ng
        ng.cache_clear()
        self.addCleanup(ng.cache_clear)
        for target, kw in (('cfg.popt_config.POPT_CFG.get_stat_CFG_keys', {'return_value': ['MD1NOD']}),
                           ('core.netgraph.sources.add_positions', {})):
            p = mock.patch(target, **kw)
            p.start()
            self.addCleanup(p.stop)

    def _core(self):
        import time
        s = LiveEdges()
        now = time.time()
        s.learn(3, 1, 'MD1NOD', accept_hops(['MD9DIG'], 'MD2NBA'), now=now, reset=True)
        s.learn(3, 1, 'MD1NOD', [['MD4DST', 'netrom', False, 'DST4']], now=now)
        s.learn(3, 1, 'MD1NOD', [['MD7USR', 'uncertain', False, '']], now=now)
        engine = SimpleNamespace(node_call='MD1NOD', db=SimpleNamespace(
            lock=threading.RLock(), peers=[], nodes={}, changes=[]), heard_nodes={},
            nrr=SimpleNamespace(get_results=lambda after=0: []))
        return SimpleNamespace(net_live=s, get_mh=lambda: None, get_routing_engine=lambda: engine,
                               get_all_connections=lambda with_null=False: {}, ui_snapshots=None)

    def test_live_layer_in_graph(self):
        core = self._core()
        ans = self.ng._net_graph(core, 24, [], -1, '', 1, 1500, 4000)
        e = {(x[0], x[1], x[10]): x for x in ans['edges'] if x[2] == 'live'}
        self.assertEqual(e[('MD1NOD', 'MD9DIG', 'digi')][3], 'proven')
        self.assertEqual(e[('MD2NBA', 'MD4DST', 'netrom')][3], 'reported')
        self.assertEqual(e[('MD4DST', 'MD7USR', 'uncertain')][3], 'uncertain')
        no_live = self.ng._net_graph(core, 24, ['ax25'], -1, '', 1, 1500, 4000)
        self.assertNotIn('live', {x[2] for x in no_live['edges']})

    def test_live_edges_in_nr_route(self):
        core = self._core()
        src = self.ng.sources.nr_sources(core)
        self.assertEqual(len(src.live), 4)

    def test_snapshots(self):
        from core.ui_port.queries import QUERIES, _channels
        core = self._core()
        snap = self.ng._livepath_edges(core)
        self.assertEqual(snap['total'], 4)
        self.assertEqual(len(snap['edges'][0]), 8)
        q = QUERIES['net.live_edges']
        self.assertEqual((q.role, q.local_only, q.kind), ('viewer', True, 'snapshot'))
        self.assertIn('livepath', q.dirty_on)
        self.assertEqual(self.ng._livepath_edges(SimpleNamespace()), {'edges': [], 'total': 0})
        conn = SimpleNamespace(my_call_str='MD1NOD', to_call_str='MD7USR', port_id=1)
        core.get_all_connections = lambda with_null=False: {3: conn}
        rows = _channels(core)
        self.assertEqual([h['call'] for h in rows[3]['path']], ['MD9DIG', 'MD2NBA', 'MD4DST', 'MD7USR'])
        self.assertEqual(rows[3]['path'][-1]['proven'], False)

    def test_version_moves_with_live(self):
        core = self._core()
        v1 = self.ng._net_version(core)
        core.net_live.learn(5, 1, 'MD1NOD', accept_hops([], 'MD8NEW'), reset=True)
        self.assertNotEqual(self.ng._net_version(core), v1)


if __name__ == '__main__':
    unittest.main()
