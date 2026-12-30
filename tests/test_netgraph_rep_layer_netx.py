"""NETX 3.5.1 (bbs_netx.md, user 29.12., KOORDINATION>BBS-246, agreed CORE>BBS-27): what other boxes REPORTED goes
into the network graph as the layer 'rep' - off by default, admin only, never in a route search, never merged with
an own edge (own wins in the display, the reported one only in the details 'reported'), a reported node only as a
NEW station. The data comes from DEV-BBS's store reader graph(since, page) in the shape of netrep.graph; here a fake
store. Counter-checks: without the own-wins filter in Graph.answer test_own_edge_wins is red; with 'rep' in
ROUTE_LAYERS test_route_search_never_uses_rep is red. Calls invented (MD<n>xxx), no addresses.
"""
import cli  # noqa: F401  (import order)
import unittest
from types import SimpleNamespace
from unittest import mock

from core.netgraph import model, netgraph_ui_port as ng, sources
from core.netgraph.model import DEFAULT_LAYERS, Graph

NOW = 1_800_000_000


def _edge(a, b, kind='fwd', **kw):
    row = dict(a=a, b=b, kind=kind, hops=1, state='ok', medium='R', ok_pct=90, by='MD3BOX', asof=NOW - 600,
               signed=True, key=f'{a}-{b}-{kind}')
    row.update(kw)
    return row


class _Store:
    def __init__(self, pages):
        self.pages = pages
        self.asked = []

    def graph(self, since=None, page=0):
        self.asked.append((since, page))
        return self.pages[page]


class Layer(unittest.TestCase):
    def test_off_by_default_and_not_an_own_layer(self):
        self.assertIn('rep', model.LAYERS)
        self.assertNotIn('rep', DEFAULT_LAYERS)
        self.assertNotIn('rep', model.OWN_LAYERS)
        self.assertNotIn('rep', ng.ROUTE_LAYERS)

    def test_own_edge_wins(self):
        g = Graph()
        g.add_edge('MD1AAA', 'MD2BBB', 'ax25', 'proven', 'mh', last=NOW)
        sources.add_reported(g, {'edges': [_edge('MD2BBB', 'MD1AAA'), _edge('MD2BBB', 'MD4CCC')]})
        own = g.edge('MD1AAA', 'MD2BBB', 'ax25')
        self.assertEqual((own.cert, own.sources, own.n), ('proven', {'mh'}, 1))      # never changed by a report
        ans = g.answer(own={'MD1AAA'}, layers=('ax25', 'rep'))
        drawn = {(e[0], e[1], e[2]) for e in ans['edges']}
        self.assertIn(('MD1AAA', 'MD2BBB', 'ax25'), drawn)
        self.assertNotIn(('MD1AAA', 'MD2BBB', 'rep'), drawn)
        self.assertIn(('MD2BBB', 'MD4CCC', 'rep'), drawn)
        details = {(r[0], r[1]): r for r in ans['reported']}
        self.assertFalse(details[('MD1AAA', 'MD2BBB')][11])                          # tooltip only
        self.assertEqual(details[('MD2BBB', 'MD4CCC')][2:12],
                         ['fwd', 'MD3BOX', NOW - 600, True, 'ok', 'R', 90, 1, 'MD2BBB-MD4CCC-fwd', True])

    def test_rep_edges_are_reported(self):
        g = Graph()
        sources.add_reported(g, {'edges': [_edge('MD2BBB', 'MD4CCC', kind='netrom')]})
        e = g.edge('MD2BBB', 'MD4CCC', 'rep', 'netrom')
        self.assertEqual((e.cert, e.sources), ('reported', {'rep'}))

    def test_newer_run_wins(self):
        g = Graph()
        sources.add_reported(g, {'edges': [_edge('MD2BBB', 'MD4CCC', state='bad', asof=NOW)]})
        sources.add_reported(g, {'edges': [_edge('MD2BBB', 'MD4CCC', state='ok', asof=NOW - 10)]})
        self.assertEqual(g.edge('MD2BBB', 'MD4CCC', 'rep', 'fwd').rep['state'], 'bad')

    def test_node_never_changes_an_own_station(self):
        g = Graph()
        g.add_station('MD2BBB', 'mh', typ='user', last=NOW - 5)
        sources.add_reported(g, {'nodes': [dict(call='MD2BBB', kind='N', asof=NOW), dict(call='MD5NOD', kind='N',
                                                                                       asof=NOW),
                                           dict(call='DEU', kind='R', asof=NOW)]})
        st = g.station('MD2BBB')
        self.assertEqual((st.typ, st.sources, st.last), ('user', {'mh'}, NOW - 5))
        self.assertEqual((g.station('MD5NOD').typ, g.station('MD5NOD').sources), ('node', {'rep'}))
        self.assertIsNone(g.station('DEU'))                                          # a region is no station

    def test_allow_list(self):
        info = sources.rep_info(_edge('MD2BBB', 'MD4CCC', state='evil', medium='10.0.0.1', ok_pct=101, hops='3',
                                      by='192.0.2.7', key='x' * 41, signed='yes'))
        self.assertEqual(info, {'by': '', 'asof': NOW - 600, 'signed': False, 'state': 'unknown', 'medium': '',
                                'ok_pct': None, 'hops': None, 'key': ''})
        g = Graph()
        sources.add_reported(g, {'edges': [_edge('192.0.2.7', 'MD4CCC'), _edge('MD2BBB', 'MD4CCC', kind='ip')]})
        self.assertEqual((len(g.edges), g.refused), (0, 2))


class Reader(unittest.TestCase):
    def test_pages_and_no_reader(self):
        store = _Store({0: {'run': 3, 'nodes': [], 'edges': [_edge('MD2BBB', 'MD4CCC')], 'next_page': 1},
                        1: {'run': 3, 'nodes': [], 'edges': [_edge('MD4CCC', 'MD6DDD')], 'next_page': None}})
        with mock.patch('core.netrep.store.get_store', return_value=store):
            got = sources.rep_rows()
        self.assertEqual(len(got['edges']), 2)
        self.assertEqual(store.asked, [(None, 0), (None, 1)])            # expiry is the store's, no since here
        with mock.patch('core.netrep.store.get_store', return_value=SimpleNamespace()):
            self.assertEqual(sources.rep_rows(), {'nodes': [], 'edges': []})

    def test_page_loop_bounded(self):
        store = _Store({p: {'edges': [], 'next_page': p + 1} for p in range(100)})
        with mock.patch('core.netrep.store.get_store', return_value=store):
            sources.rep_rows()
        self.assertEqual(len(store.asked), sources.REP_PAGES_MAX)


class Facade(unittest.TestCase):
    def _call(self, role, layers):
        rec = None if role is None else SimpleNamespace(role=role)
        with mock.patch('core.ui_port.net_chan.client_rec', return_value=rec), \
                mock.patch.object(ng, '_graph_built', return_value=((Graph(), 'MD1AAA', {'MD1AAA'}, None), 0)), \
                mock.patch.object(ng, '_version', return_value=1):
            return ng._net_graph(SimpleNamespace(), 24, layers, -1, '', 1, 100, 100, client='c1')

    def test_rep_only_for_admin(self):
        self.assertIn('reported', self._call('admin', ['ax25', 'rep']))
        for role in ('operator', 'viewer', None):
            with self.assertRaises(ValueError, msg=role):
                self._call(role, ['ax25', 'rep'])
        self.assertNotIn('reported', self._call('operator', ['ax25']))

    def test_route_search_never_uses_rep(self):
        built = []
        with mock.patch.object(ng, '_graph', side_effect=lambda core, since_h, layers: built.append(layers) or
                               (Graph(), 'MD1AAA', {'MD1AAA'}, None)):
            try:
                ng._net_route(SimpleNamespace(), 'MD4CCC', 'best', 24, 3)
            except Exception:       # noqa: BLE001  only the layers asked count here
                pass
        self.assertTrue(built)
        self.assertNotIn('rep', built[0])


if __name__ == '__main__':
    unittest.main()
