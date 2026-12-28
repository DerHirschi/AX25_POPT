"""PRIO 101 stage 1b: the facade net.* (doc/protokolle/NETZ_LAGEBILD.md §7, §8, §10 points 9-11) on a made-up core.

- Leak test (Security SHOULD 1, SECURITY>KOORDINATION-420): MH entries carry axip_add, peers axip, nodes ip,
  connections axip_add - no answer of net.* contains such an address or port.
- Registration: operator, local_only, slow; unknown layer / mode / range refused.
- Sources: MH paths (repeated digis) proven, a claimed call onward/uncertain, an L4 session no AX.25 hop, NET/ROM
  only with the layer, an old MH entry left out.
- Size: net.graph fits into RESULT_MAX_BYTES and says what it left out.
Calls made up (MD<n>xxx), addresses from RFC 5737, ports 10093+n."""
import cli  # noqa: F401  (import order)
import json
import re
import threading
import time
import unittest
from datetime import datetime
from types import SimpleNamespace
from unittest import mock

from core.netgraph import netgraph_ui_port as ng
from core.netgraph import sources
from core.ui_port.queries import QUERIES, RESULT_MAX_BYTES
from core.ui_port.wire import dumps
from ui_port_area_check import AreaContract

IPS = ('192.0.2.7', '198.51.100.3', '203.0.113.9', '192.0.2.44')
PORTS = (10093, 10094, 10095, 10096)
ADDR = re.compile(r'\d{1,3}\.\d{1,3}\.\d{1,3}\.\d{1,3}')


def mh_entry(call, port_id, age_s, route=(), paths=None, ip=IPS[0], udp=PORTS[0]):
    now = time.time()
    return SimpleNamespace(own_call=call, port_id=port_id, last_seen=datetime.fromtimestamp(now - age_s),
                           route=list(route), path_stats=paths if paths is not None else {},
                           axip_add=(ip, udp), to_calls={'MD0SEC': {'': now}}, locator='JO40', distance=12.5)


class FakeMH:
    def __init__(self, entries):
        self.entries = entries

    def get_sort_mh_entry(self, flag_str='last', reverse=False):
        return {e.own_call: e for e in self.entries}


class Peer:
    def __init__(self, call, alias, port_id, up, quality=20, routes=None, digis=(), internal=False):
        self.call, self.alias, self.port_id, self.quality = call, alias, port_id, quality
        self.link_state = 'up' if up else 'down'
        self.routes = {d: SimpleNamespace(quality=q) for d, q in (routes or {}).items()}
        self.digis, self.internal = list(digis), internal
        self.axip = (IPS[1], PORTS[1])

    @property
    def is_up(self):
        return self.link_state == 'up'


def fake_core(mh_entries=None, peers=None, conns=None, heard=None, nrr=None):
    now = time.time()
    db = SimpleNamespace(lock=threading.RLock(), changes=[(now, 'x', 'y')],
                         peers=peers if peers is not None else [
                             Peer('MD2NBA', 'NBA', 2, True, routes={'MD4DST': 300}),
                             Peer('MD3NBB', 'NBB', 3, False, routes={'MD5DST': 200}),
                             Peer('MD0LOC', 'LOC', 9, True, internal=True)],
                         nodes={'MD2NBA': SimpleNamespace(alias='NBA', ip=IPS[2]),
                                'MD4DST': SimpleNamespace(alias='DST4', ip=IPS[2]),
                                'MD5DST': SimpleNamespace(alias='DST5', ip=IPS[2])})
    results = nrr if nrr is not None else [
        {'seq': 1, 'status': 'ok', 'dest': 'MD4DST', 'finished': now - 60, 'rtt': 1.2, 'text': f'via {IPS[3]}',
         'hops': [{'call': 'MD2NBA', 'missing': False}, {'call': 'MD4DST', 'missing': False}]}]
    engine = SimpleNamespace(
        node_call='MD1NOD', db=db,
        heard_nodes=heard if heard is not None else {
            ('MD2NBA', 2): {'call': 'MD2NBA', 'port_id': 2, 'alias': 'NBA', 'last': now - 30, 'digis_h': []}},
        nrr=SimpleNamespace(get_results=lambda after=0: [dict(r) for r in results], _seq=len(results)))
    mh = FakeMH(mh_entries if mh_entries is not None else [
        mh_entry('MD7USR', 1, 120, route=['MD9DIG'], paths={'MD9DIG': [now - 900, now - 120, 14]}),
        mh_entry('MD9DIG', 1, 60, ip=IPS[3], udp=PORTS[3]),
        mh_entry('MD6OLD', 1, 30 * 3600)])
    conn_list = conns if conns is not None else {
        3: SimpleNamespace(my_call_str='MD1NOD', to_call_str='MD8USR', via_calls=['MD9DIG'], port_id=1,
                           call_unproven=True, axip_add=(IPS[0], PORTS[2])),
        4: SimpleNamespace(my_call_str='MD1NOD', to_call_str='MD5DST', via_calls=[], port_id=-1, call_unproven=False,
                           net_label='NET/ROM', axip_add=(IPS[2], PORTS[2]))}
    return SimpleNamespace(get_mh=lambda: mh, get_routing_engine=lambda: engine,
                           get_all_connections=lambda with_null=False: conn_list, ui_snapshots=None)


class _Base(unittest.TestCase):
    def setUp(self):
        ng.cache_clear()
        self.addCleanup(ng.cache_clear)
        for target, kw in (('cfg.popt_config.POPT_CFG.get_stat_CFG_keys', {'return_value': ['MD1NOD']}),
                           ('core.netgraph.sources.add_positions', {})):
            p = mock.patch(target, **kw)
            p.start()
            self.addCleanup(p.stop)


def leaks(answer) -> list:
    text = json.dumps(answer)
    return ADDR.findall(text) + [str(p) for p in PORTS if str(p) in text]


class TestLeak(_Base):
    def test_no_address_in_any_answer(self):
        core = fake_core()
        answers = {
            'graph': ng._net_graph(core, 24, [], -1, '', 1, 1500, 4000),
            'graph_nr': ng._net_graph(core, 24, ['ax25', 'onward', 'live', 'netrom'], -1, '', 1, 1500, 4000),
            'graph_call': ng._net_graph(core, 24, [], -1, 'MD9DIG', 2, 1500, 4000),
            'route': ng._net_route(core, 'MD7USR', 'all', 24, 12),
            'nr_route': ng._net_nr_route(core, 'MD4DST', 'all', 24, 8),
            'nr_route_alias': ng._net_nr_route(core, 'DST4', 'all', 24, 8),
            'station': ng._net_station(core, 'MD7USR'),
            'station_node': ng._net_station(core, 'MD2NBA'),
            'station_nrr': ng._net_station(core, 'MD4DST'),
            'version': ng._net_version(core),
        }
        for name, ans in answers.items():
            with self.subTest(answer=name):
                self.assertEqual(leaks(ans), [])
        self.assertTrue(answers['graph']['stations'])       # the test saw something
        self.assertTrue(answers['nr_route']['chains'])

    def test_the_leak_check_finds_an_address(self):
        """ counter-check of the check itself: an address or a port in an answer is found """
        self.assertEqual(leaks({'stations': [['MD7USR', IPS[0]]]}), [IPS[0]])
        self.assertEqual(leaks({'x': PORTS[1]}), [str(PORTS[1])])

    def test_copies_hold_only_allow_listed_fields(self):
        core = fake_core()
        rc = sources.routing_copy(core)
        self.assertEqual(set(rc['peers'][0]), {'call', 'alias', 'port', 'up', 'quality', 'digis', 'internal'})
        self.assertEqual(set(rc['nrr'][0]), {'dest', 'status', 'hops', 'finished', 'rtt'})     # no text
        self.assertEqual(leaks(rc), [])
        self.assertEqual(leaks(sources.mh_rows(core, 86400, time.time())), [])
        self.assertEqual(leaks(sources.conn_rows(core)), [])


class TestNetgraphContract(AreaContract, unittest.TestCase):
    """ core/ui_port/REGISTRIEREN.md 3: every net.* query answers plain data that survives the JSON wire """
    MODULE = 'core.netgraph.netgraph_ui_port'
    AREA = 'net'
    SAMPLE_ARGS = {'dest': 'MD7USR', 'call': 'MD7USR'}

    def setUp(self):
        _Base.setUp(self)

    def make_core(self):
        from test_ui_port_s2_facade import fake_core as facade_core
        from core.netgraph.live import LiveEdges
        core = facade_core()
        made = fake_core()
        core.get_mh, core.get_routing_engine = made.get_mh, made.get_routing_engine
        core.conns = dict(made.get_all_connections())
        core.net_live = LiveEdges()
        core.net_live.learn(3, 1, 'MD1NOD', [['MD9DIG', 'digi', True, ''], ['MD7USR', 'dest', True, '']], reset=True)
        return core


class TestRegistration(unittest.TestCase):
    def test_roles_local_only_slow(self):
        for name, slow in (('net.graph', True), ('net.route', True), ('net.nr_route', True), ('net.station', False)):
            with self.subTest(name=name):
                q = QUERIES[name]
                self.assertEqual(q.role, 'operator')
                self.assertTrue(q.local_only)
                self.assertEqual(q.slow, slow)
        self.assertTrue(QUERIES['net.version'].local_only)
        from core.ui_port.areas import AREA_MODULES
        self.assertIn('core.netgraph.netgraph_ui_port', AREA_MODULES)

    def test_bad_arguments_refused(self):
        core = fake_core()
        bad = [
            lambda: ng._net_graph(core, 24, ['radio'], -1, '', 1, 10, 10),
            lambda: ng._net_graph(core, 0, [], -1, '', 1, 10, 10),
            lambda: ng._net_graph(core, 721, [], -1, '', 1, 10, 10),
            lambda: ng._net_graph(core, 24, [], 256, '', 1, 10, 10),
            lambda: ng._net_graph(core, 24, [], -1, '', 4, 10, 10),
            lambda: ng._net_graph(core, 24, [], -1, '', 1, 0, 10),
            lambda: ng._net_graph(core, 24, [], -1, '', 1, 10, 4001),
            lambda: ng._net_graph(core, 24, [], -1, 'MD1 NOD', 1, 10, 10),
            lambda: ng._net_route(core, 'MD7USR', 'fast', 24, 12),
            lambda: ng._net_route(core, 'MD7USR', 'all', 24, 13),
            lambda: ng._net_route(core, '', 'all', 24, 12),
            lambda: ng._net_route(core, 'MD7USR-16', 'all', 24, 12),
            lambda: ng._net_nr_route(core, 'MD4DST', 'all', 24, 9),
            lambda: ng._net_nr_route(core, 'MD4DST', 'nearest', 24, 8),
            lambda: ng._net_station(core, 'X' * 10),
        ]
        for i, fnc in enumerate(bad):
            with self.subTest(case=i):
                with self.assertRaises(ValueError):
                    fnc()


class TestSources(_Base):
    def test_mh_path_and_claimed_call(self):
        ans = ng._net_graph(fake_core(), 24, [], -1, '', 1, 1500, 4000)
        edges = {(e[0], e[1], e[2]): e for e in ans['edges']}
        self.assertEqual(edges[('MD7USR', 'MD9DIG', 'ax25')][3], 'proven')
        self.assertEqual(edges[('MD7USR', 'MD9DIG', 'ax25')][5], 14)          # frames of the path
        self.assertEqual(edges[('MD1NOD', 'MD9DIG', 'ax25')][3], 'proven')
        self.assertEqual(edges[('MD8USR', 'MD9DIG', 'onward')][3], 'uncertain')   # call_unproven: claimed
        st = {s[0]: s for s in ans['stations']}
        self.assertIn('?', st['MD8USR'][7])
        self.assertNotIn('MD6OLD', st)                                         # older than since_h
        self.assertEqual(ans['stations'][0][0], 'MD1NOD')

    def test_since_h_takes_the_old_entry(self):
        ans = ng._net_graph(fake_core(), 48, [], -1, '', 1, 1500, 4000)
        self.assertIn('MD6OLD', {s[0] for s in ans['stations']})

    def test_l4_session_no_ax25_hop(self):
        ans = ng._net_graph(fake_core(), 24, ['ax25', 'onward', 'live', 'netrom'], -1, '', 1, 1500, 4000)
        self.assertNotIn(('MD1NOD', 'MD5DST', 'ax25'), {(e[0], e[1], e[2]) for e in ans['edges']})

    def test_netrom_only_with_its_layer(self):
        core = fake_core()
        plain = ng._net_graph(core, 24, [], -1, '', 1, 1500, 4000)
        self.assertNotIn('netrom', {e[2] for e in plain['edges']})
        with_nr = ng._net_graph(core, 24, ['netrom'], -1, '', 1, 1500, 4000)
        e = {(x[0], x[1], x[10]): x for x in with_nr['edges']}
        self.assertEqual(e[('MD1NOD', 'MD2NBA', 'netrom_link')][3], 'proven')
        self.assertEqual(e[('MD1NOD', 'MD3NBB', 'netrom_link')][3], 'uncertain')     # link down
        self.assertIn(('MD2NBA', 'MD4DST', 'netrom_route'), e)
        self.assertNotIn(('MD3NBB', 'MD5DST', 'netrom_route'), e)                    # over a down link
        self.assertNotIn('MD0LOC', {s[0] for s in with_nr['stations']})               # internal

    def test_heard_nodes_reported(self):
        ans = ng._net_graph(fake_core(), 24, [], -1, '', 1, 1500, 4000)
        e = {(x[0], x[1], x[2]): x for x in ans['edges']}
        self.assertEqual(e[('MD1NOD', 'MD2NBA', 'ax25')][3], 'reported')

    def test_route_and_nr_route(self):
        core = fake_core()
        route = ng._net_route(core, 'MD7USR', 'all', 24, 12)
        self.assertEqual(route['paths'][0]['connect'], 'C MD7USR via MD9DIG')
        nr = ng._net_nr_route(core, 'DST4', 'all', 24, 8)
        self.assertEqual(nr['dest_resolved'], 'MD4DST')
        self.assertEqual(nr['chains'][0]['steps'], ['C MD2NBA', 'C MD4DST'])

    def test_routing_busy_left_out(self):
        core = fake_core()
        lock = core.get_routing_engine().db.lock
        held = threading.Event()
        done = threading.Event()

        def hold():
            with lock:
                held.set()
                done.wait(5)
        t = threading.Thread(target=hold)
        t.start()
        try:
            held.wait(5)
            with mock.patch.object(sources, 'ROUTING_LOCK_S', 0.05):
                self.assertIsNone(sources.routing_copy(core))
                ans = ng._net_graph(core, 24, [], -1, '', 1, 1500, 4000)
        finally:
            done.set()
            t.join(5)
        self.assertIn('MD7USR', {s[0] for s in ans['stations']})        # the MH part is there

    def test_broken_sources_no_raise(self):
        core = SimpleNamespace(get_mh=lambda: None, get_routing_engine=lambda: None,
                               get_all_connections=lambda with_null=False: {}, ui_snapshots=None)
        ans = ng._net_graph(core, 24, [], -1, '', 1, 1500, 4000)
        self.assertEqual([s[0] for s in ans['stations']], ['MD1NOD'])
        self.assertEqual(ng._net_route(core, 'MD7USR', 'all', 24, 12)['paths'], [])
        self.assertEqual(ng._net_nr_route(core, 'MD4DST', 'all', 24, 8)['chains'], [])
        self.assertFalse(ng._net_station(core, 'MD7USR')['known'])

    def test_station(self):
        st = ng._net_station(fake_core(), 'MD9DIG')
        self.assertTrue(st['known'])
        self.assertEqual(st['typ'], 'digi')
        self.assertIn('mh', st['sources'])
        self.assertGreaterEqual(st['edges_total'], 2)
        self.assertIsNone(st['nrr'])
        node = ng._net_station(fake_core(), 'MD4DST')
        self.assertEqual(node['nrr']['status'], 'ok')
        self.assertEqual(node['nrr']['hops'], ['MD2NBA', 'MD4DST'])
        self.assertEqual(node['nrr']['rtt_ms'], 1200)

    def test_cache_and_version(self):
        core = fake_core()
        with mock.patch.object(sources, 'build_graph', wraps=sources.build_graph) as build:
            ng._net_graph(core, 24, list(ng.ROUTE_LAYERS), -1, '', 1, 1500, 4000)
            ng._net_route(core, 'MD7USR', 'all', 24, 12)            # same since_h and layers: from the cache
            self.assertEqual(build.call_count, 1)                   # (PRIO 144: net.route takes all layers)
            core.ui_snapshots = SimpleNamespace(get=lambda name: (5, None))
            ng._net_graph(core, 24, [], -1, '', 1, 1500, 4000)      # net.version moved: built again
            self.assertEqual(build.call_count, 2)


class TestPositions(unittest.TestCase):
    def test_user_db_read_only(self):
        from core.netgraph.model import Graph
        g = Graph()
        for call in ('MD1NOD', 'MD7USR', 'MD9DIG', 'MD8USR'):
            g.add_station(call, 'mh')
        db = {'MD1NOD': SimpleNamespace(Lat=50.12341, Lon=8.6, LOC='JO40HC'),
              'MD7USR': SimpleNamespace(Lat=0, Lon=0, LOC='JO41'),
              'MD9DIG': SimpleNamespace(Lat=0, Lon=0, LOC='')}
        seen = []

        def get_entry(call, add_new=True):
            seen.append(add_new)
            return db.get(call)
        with mock.patch('UserDB.UserDBmain.USER_DB.get_entry', side_effect=get_entry):
            sources.add_positions(g)
        self.assertEqual(set(seen), {False})                       # never creates an entry
        self.assertEqual(g.station('MD1NOD').pos, (50.1234, 8.6, 'userdb', False))
        lat, lon, src, approx = g.station('MD7USR').pos
        self.assertEqual((src, approx), ('locator', True))
        self.assertIsNone(g.station('MD9DIG').pos)
        self.assertIsNone(g.station('MD8USR').pos)


class TestSize(_Base):
    def test_big_picture_fits(self):
        now = time.time()
        entries = []
        for i in range(1400):
            digis = ['M%s%04d' % (p, i) for p in 'ABC']                  # 6 characters, all different
            entries.append(mh_entry('MD%04d' % i, 1, 60 + i, route=digis,
                                    paths={','.join(digis): [now - 900, now - 60 - i, 3]}))
        ans = ng._net_graph(fake_core(mh_entries=entries), 24, [], -1, '', 1, 1500, 4000)
        size = len(dumps(ans).encode('utf-8'))
        self.assertLessEqual(size, RESULT_MAX_BYTES)
        self.assertGreater(ans['truncated']['stations'] + ans['truncated']['edges'], 0)
        self.assertEqual(ans['stations'][0][0], 'MD1NOD')
        self.assertGreater(len(ans['stations']), 500)                       # cut to the size, not to nothing

    def test_fit_keeps_a_small_answer(self):
        g, own, _s, _rc = sources.build_graph(fake_core(), 86400, ('ax25',))
        full = g.answer(own={own}, layers=('ax25',))
        self.assertEqual(ng.fit(g, own, ('ax25',), 1500, 4000), full)
        small = ng.fit(g, own, ('ax25',), 1500, 4000, max_bytes=200)
        self.assertLessEqual(len(dumps(small).encode('utf-8')), 200 + 120)
        self.assertGreater(small['truncated']['edges'], 0)


if __name__ == '__main__':
    unittest.main()
