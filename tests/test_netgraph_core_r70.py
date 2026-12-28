"""PRIO 101 (doc/protokolle/NETZ_LAGEBILD.md): core/netgraph model, net.route (AX.25) and net.nr_route (NET/ROM chain
of hand connects) on made-up graphs. Pure: no core, no Tk, nothing sent.
Calls made up: MD1NOD own node (alias NOD1), MD2NBA / MD3NBB neighbours, MD4DST..MD6DST distant nodes, MD7USR /
MD8USR users, MD9DIG digi."""
import cli  # noqa: F401  (import order)
import unittest

from core.netgraph import ax25_route, nr_route
from core.netgraph.limits import NR_CHAIN_MAX, NRR_PROVEN_S
from core.netgraph.model import DEFAULT_LAYERS, Graph, norm_call, norm_name
from core.netgraph.nr_route import NrSources

NOW = 1_800_000_000.0


class TestNames(unittest.TestCase):
    def test_calls(self):
        self.assertEqual(norm_call(' md7usr-0 '), 'MD7USR')
        self.assertEqual(norm_call('MD7USR-15'), 'MD7USR-15')
        for bad in ('', None, 'MD7USR-16', 'TOOLONGX', 'MD 7', 'MD7\x07'):
            self.assertEqual(norm_call(bad), '', bad)

    def test_names(self):
        self.assertEqual(norm_name('nod1'), 'NOD1')
        self.assertEqual(norm_name('#DST'), '#DST')
        for bad in ('HOME', 'home', '', 'A' * 10, 'AB\x1bC', 'A B'):
            self.assertEqual(norm_name(bad), '', bad)


class TestGraph(unittest.TestCase):
    def test_merge_strongest_cert_both_dir(self):
        g = Graph()
        g.add_edge('MD7USR', 'MD9DIG', 'ax25', 'reported', 'mh', last=NOW - 100, port=1)
        g.add_edge('MD9DIG', 'MD7USR', 'ax25', 'proven', 'conn', last=NOW, n=2)
        e = g.edge('MD9DIG', 'MD7USR', 'ax25')
        self.assertEqual((e.cert, e.dir, e.n, e.port, e.sources), ('proven', 'both', 3, 1, {'mh', 'conn'}))
        self.assertEqual((e.first, e.last), (NOW - 100, NOW))
        self.assertEqual(len(g.edges), 1)

    def test_layers_apart_and_refused(self):
        g = Graph()
        g.add_edge('MD1NOD', 'MD2NBA', 'ax25', 'proven', 'mh')
        g.add_edge('MD1NOD', 'MD2NBA', 'netrom', 'proven', 'nr', kind='netrom_link')
        self.assertEqual(len(g.edges), 2)
        self.assertIsNone(g.add_edge('HOME', 'MD2NBA', 'ax25', 'proven', 'x'))
        self.assertIsNone(g.add_edge('MD2NBA', 'MD2NBA', 'ax25', 'proven', 'x'))
        self.assertEqual(g.refused, 2)
        with self.assertRaises(ValueError):
            g.add_edge('MD1NOD', 'MD2NBA', 'flex', 'proven', 'x')
        with self.assertRaises(ValueError):
            g.add_edge('MD1NOD', 'MD2NBA', 'ax25', 'sure', 'x')

    def test_netrom_off_by_default(self):
        g = Graph()
        for c in ('MD1NOD', 'MD2NBA', 'MD4DST'):
            g.add_station(c, 'x')
        g.add_edge('MD1NOD', 'MD2NBA', 'ax25', 'proven', 'mh')
        g.add_edge('MD2NBA', 'MD4DST', 'netrom', 'reported', 'nr', kind='netrom_route')
        self.assertNotIn('netrom', DEFAULT_LAYERS)
        self.assertEqual([e[2] for e in g.answer(own={'MD1NOD'})['edges']], ['ax25'])
        both = g.answer(own={'MD1NOD'}, layers=DEFAULT_LAYERS + ('netrom',))['edges']
        self.assertIn(['netrom', 'netrom_route'], [[e[2], e[10]] for e in both])

    def test_answer_limits_own_first(self):
        g = Graph()
        g.add_station('MD1NOD', 'own', typ='own')
        for i in range(50):
            call = f'MD5A{chr(65 + i // 26)}{chr(65 + i % 26)}'
            g.add_station(call, 'mh', last=NOW - i)
            g.add_edge(call, 'MD9DIG', 'ax25', 'proven', 'mh', last=NOW - i)
        g.add_station('MD9DIG', 'mh', last=NOW - 1000)
        g.add_edge('MD1NOD', 'MD9DIG', 'ax25', 'proven', 'mh', last=NOW - 1000)
        ans = g.answer(own={'MD1NOD'}, limit_nodes=10, limit_edges=5)
        calls = [s[0] for s in ans['stations']]
        self.assertEqual(calls[:2], ['MD1NOD', 'MD9DIG'])         # own surroundings first, though old
        self.assertEqual(len(calls), 10)
        self.assertEqual(ans['truncated'], {'stations': 42, 'edges': 46})
        self.assertEqual(ans['edges'][0][:2], ['MD1NOD', 'MD9DIG'])

    def test_unproven_flag(self):
        g = Graph()
        g.add_station('MD7USR', 'onward', unproven=True)
        self.assertEqual(g.station('MD7USR').row()[7], '?')


def ax25_graph():
    g = Graph()
    for c in ('MD1NOD', 'MD9DIG', 'MD3NBB', 'MD7USR', 'MD8USR'):
        g.add_station(c, 'mh')
    g.add_edge('MD1NOD', 'MD9DIG', 'ax25', 'proven', 'mh', last=NOW, n=20, port=1)
    g.add_edge('MD9DIG', 'MD7USR', 'ax25', 'reported', 'mh', last=NOW, n=20, port=1)
    g.add_edge('MD1NOD', 'MD3NBB', 'ax25', 'proven', 'mh', last=NOW, n=20, port=2)
    g.add_edge('MD3NBB', 'MD8USR', 'ax25', 'proven', 'mh', last=NOW, n=20, port=2)
    g.add_edge('MD8USR', 'MD7USR', 'ax25', 'proven', 'mh', last=NOW, n=20, port=2)
    return g


class TestAx25Route(unittest.TestCase):
    def test_modes(self):
        res = ax25_route.search(ax25_graph(), {'MD1NOD'}, 'MD7USR', now=NOW)
        by = {p['mode']: p for p in res['paths']}
        self.assertEqual(by['short']['connect'], 'C MD7USR via MD9DIG')
        self.assertEqual(by['short']['port'], 1)
        self.assertNotIn('best', by)            # the same way as short: once
        self.assertEqual(by['safe']['connect'], 'C MD7USR via MD3NBB MD8USR')
        self.assertTrue(all(h[2] == 'proven' for h in by['safe']['hops']))

    def test_onward_and_netrom_no_ax25_hop(self):
        g = Graph()
        g.add_station('MD1NOD', 'own')
        g.add_edge('MD1NOD', 'MD2NBA', 'onward', 'uncertain', 'fwd')
        g.add_edge('MD2NBA', 'MD7USR', 'netrom', 'reported', 'nr', kind='netrom_route')
        g.add_edge('MD1NOD', 'MD9DIG', 'live', 'proven', 'live', kind='digi')
        g.add_edge('MD9DIG', 'MD7USR', 'live', 'uncertain', 'live', kind='node_ax25')
        res = ax25_route.search(g, {'MD1NOD'}, 'MD7USR', now=NOW)
        # PRIO 144 (§5.4): no AX.25 way, but a mixed chain - over the digi, there 'C' (the onward connect from
        # MD1NOD and NET/ROM of MD2NBA stay out: the first stage is AX.25 and MD2NBA is reached by none)
        self.assertEqual([p['kind'] for p in res['paths']], ['mixed'])
        self.assertEqual([s['connect'] for s in res['paths'][0]['stages']], ['C MD9DIG', 'C MD7USR'])
        self.assertIsNone(res['nearest'])

    def test_too_many_digis(self):
        g = Graph()
        chain = ['MD1NOD'] + [f'MD{i}DG{i}' for i in range(1, 10)] + ['MD7USR']
        for a, b in zip(chain, chain[1:]):
            g.add_edge(a, b, 'ax25', 'proven', 'mh', last=NOW, n=9)
        g.add_station('MD1NOD', 'own')
        res = ax25_route.search(g, {'MD1NOD'}, 'MD7USR', mode='short', now=NOW)
        self.assertEqual(res['paths'][0]['reason'], 'too_many_digis')
        self.assertEqual(res['paths'][0]['connect'], '')

    def test_max_hops_and_mode(self):
        res = ax25_route.search(ax25_graph(), {'MD1NOD'}, 'MD7USR', mode='safe', max_hops=2, now=NOW)
        self.assertEqual(res['paths'], [])
        with self.assertRaises(ValueError):
            ax25_route.search(ax25_graph(), {'MD1NOD'}, 'MD7USR', mode='fast')

    def test_read_only(self):
        g = ax25_graph()
        before = {k: e.row() for k, e in g.edges.items()}
        ax25_route.search(g, {'MD1NOD'}, 'MD7USR', now=NOW)
        self.assertEqual(before, {k: e.row() for k, e in g.edges.items()})


def nr_src(**over):
    base = dict(
        own={'MD1NOD', 'MD1NOD-1'},
        peers=[{'call': 'MD2NBA', 'alias': 'NBA', 'port': 1, 'up': True, 'quality': 20, 'digis': []},
               {'call': 'MD3NBB', 'alias': 'NBB', 'port': 2, 'up': True, 'quality': 30, 'digis': ['MD9DIG']}],
        routes={'MD2NBA': {'MD4DST': 300, 'MD5DST': 500}, 'MD3NBB': {'MD4DST': 900}},
        nodes={'MD4DST': 'DST4', 'MD5DST': 'DST5', 'MD2NBA': 'NBA', 'MD3NBB': 'NBB'},
        heard=[], nrr=[], live=[])
    base.update(over)
    return NrSources(**base)


class TestNrRoute(unittest.TestCase):
    def test_chain_to_node(self):
        res = nr_route.search(nr_src(), 'MD4DST', now=NOW)
        best = res['chains'][0]
        self.assertEqual(best['mode'], 'best')
        self.assertEqual(best['steps'], ['C MD2NBA', 'C MD4DST'])
        self.assertEqual([(lk['cert'], lk['reason']) for lk in best['links']],
                         [('proven', 'nr_link_up'), ('reported', 'nr_reported')])
        self.assertEqual(best['links'][0]['port'], 1)
        self.assertEqual(best['links'][1]['alias'], 'DST4')
        self.assertEqual((res['dest_kind'], res['nrr_hint']), ('node', {'node': 'MD4DST', 'possible': True}))

    def test_first_link_with_digis(self):
        src = nr_src(routes={'MD3NBB': {'MD4DST': 300}})
        steps = nr_route.search(src, 'MD4DST', now=NOW)['chains'][0]['steps']
        self.assertEqual(steps, ['C MD3NBB via MD9DIG', 'C MD4DST'])

    def test_alias_dest_and_ambiguous(self):
        self.assertEqual(nr_route.search(nr_src(), 'dst4', now=NOW)['dest_resolved'], 'MD4DST')
        src = nr_src(nodes={'MD4DST': 'DST', 'MD5DST': 'DST'})
        res = nr_route.search(src, 'DST', now=NOW)
        self.assertEqual((res['ambiguous'], res['chains']), (['MD4DST', 'MD5DST'], []))

    def test_chain_to_user_over_live_edge(self):
        live = [('MD4DST', 'MD7USR', 1, 'netrom', NOW - 99, NOW - 50, 3, False)]
        res = nr_route.search(nr_src(live=live), 'MD7USR', now=NOW)
        best = res['chains'][0]
        self.assertEqual(best['steps'], ['C MD2NBA', 'C MD4DST', 'C MD7USR'])
        self.assertEqual(best['links'][-1]['cert'], 'uncertain')
        self.assertEqual(res['dest_kind'], 'station')
        self.assertTrue(best['uncertain'])

    def test_nrr_way_proven_then_reported(self):
        nrr = [{'dest': 'MD6DST', 'status': 'ok', 'finished': NOW - 60, 'rtt': 1.2,
                'hops': ['MD1NOD', 'MD2NBA', {'call': 'MD5DST'}, 'MD6DST']}]
        chain = nr_route.search(nr_src(nrr=nrr), 'MD6DST', now=NOW)['chains'][0]
        self.assertEqual(chain['steps'], ['C MD2NBA', 'C MD5DST', 'C MD6DST'])
        self.assertEqual([lk['cert'] for lk in chain['links']][1:], ['proven', 'proven'])   # the NRR way wins
        self.assertEqual(chain['links'][1]['reason'], 'nrr_way')
        old = nr_route.search(nr_src(nrr=[dict(nrr[0], finished=NOW - NRR_PROVEN_S - 1)]), 'MD6DST', now=NOW)
        self.assertEqual(old['chains'][0]['links'][-1]['cert'], 'reported')
        bad = nr_route.search(nr_src(nrr=[dict(nrr[0], status='timeout')]), 'MD6DST', now=NOW)
        self.assertEqual(bad['chains'], [])

    def test_no_loops(self):
        routes = {'MD2NBA': {'MD4DST': 300}, 'MD4DST': {'MD2NBA': 100, 'MD5DST': 100},
                  'MD5DST': {'MD4DST': 100}}
        nrr = [{'dest': 'MD5DST', 'status': 'ok', 'finished': NOW, 'hops': ['MD2NBA', 'MD4DST', 'MD2NBA', 'MD5DST']}]
        res = nr_route.search(nr_src(routes=routes, nrr=nrr, peers=nr_src().peers[:1]), 'MD5DST', now=NOW)
        for ch in res['chains']:
            calls = [lk['to'] for lk in ch['links']]
            self.assertEqual(len(calls), len(set(calls)), calls)
            self.assertNotIn('MD1NOD', calls)

    def test_alias_counts_for_loops(self):
        """ MD4DST-7 carries the alias of MD4DST: one node for the loop check """
        nodes = {'MD4DST': 'DST4', 'MD4DST-7': 'DST4'}
        live = [('MD4DST', 'MD4DST-7', 1, 'netrom', NOW, NOW, 1, True),
                ('MD4DST-7', 'MD7USR', 1, 'netrom', NOW, NOW, 1, True)]
        res = nr_route.search(nr_src(nodes=nodes, live=live), 'MD7USR', now=NOW)
        self.assertEqual(res['chains'], [])

    def test_chain_limit(self):
        hops = ['MD2NBA'] + [f'MD{i}N{i}X' for i in range(1, 10)]
        nrr = [{'dest': hops[-1], 'status': 'ok', 'finished': NOW, 'hops': hops}]
        res = nr_route.search(nr_src(nrr=nrr), hops[-1], now=NOW)
        self.assertEqual(res['chains'], [])              # 10 links > NR_CHAIN_MAX
        res = nr_route.search(nr_src(nrr=nrr), hops[NR_CHAIN_MAX - 1], now=NOW)
        self.assertEqual(len(res['chains'][0]['links']), NR_CHAIN_MAX)
        res = nr_route.search(nr_src(nrr=nrr), hops[3], max_links=2, now=NOW)
        self.assertEqual(res['chains'], [])

    def test_link_down_locked_internal(self):
        peers = [dict(nr_src().peers[0], up=False), dict(nr_src().peers[1], internal=True)]
        self.assertEqual(nr_route.search(nr_src(peers=peers), 'MD4DST', now=NOW)['chains'], [])
        res = nr_route.search(nr_src(locked={('MD2NBA', 'MD4DST')}), 'MD4DST', now=NOW)
        self.assertEqual(res['chains'][0]['steps'], ['C MD3NBB via MD9DIG', 'C MD4DST'])
        res = nr_route.search(nr_src(routes={'MD2NBA': {'MD4DST': 60000}}), 'MD4DST', now=NOW)
        self.assertEqual((res['chains'], res['nearest']['reason']), ([], 'no_route'))

    def test_heard_nodes_link(self):
        heard = [{'call': 'MD6DST', 'alias': 'DST6', 'port_id': 3, 'digis_h': ['MD9DIG'], 'last': NOW - 10}]
        chain = nr_route.search(nr_src(heard=heard), 'MD6DST', now=NOW)['chains'][0]
        self.assertEqual((chain['steps'], chain['links'][0]['cert']), (['C MD6DST via MD9DIG'], 'reported'))
        old = [dict(heard[0], last=NOW - 25 * 3600)]
        self.assertEqual(nr_route.search(nr_src(heard=old), 'MD6DST', now=NOW)['chains'], [])

    def test_safe_and_prefer_certain(self):
        live = [('MD2NBA', 'MD7USR', 1, 'uncertain', NOW, NOW, 1, False),
                ('MD4DST', 'MD7USR', 1, 'netrom', NOW, NOW, 5, True)]
        res = nr_route.search(nr_src(live=live), 'MD7USR', now=NOW)
        self.assertTrue(res['chains'][0]['uncertain'])       # the certain one costs more than 1.5 x
        res = nr_route.search(nr_src(live=live, routes={'MD2NBA': {'MD4DST': 100}}), 'MD7USR', now=NOW)
        self.assertFalse(res['chains'][0]['uncertain'], res['chains'])     # within 1.5 x: it comes first
        safe = nr_route.search(nr_src(live=live), 'MD7USR', mode='safe', now=NOW)['chains']
        self.assertTrue(all(lk['cert'] != 'uncertain' for ch in safe for lk in ch['links']))

    def test_unknown_and_own(self):
        res = nr_route.search(nr_src(), 'MD8USR', now=NOW)
        self.assertEqual((res['dest_kind'], res['nearest']['reason']), ('unknown', 'not_in_table'))
        self.assertEqual(nr_route.search(nr_src(), 'MD1NOD-1', now=NOW)['chains'], [])
        with self.assertRaises(ValueError):
            nr_route.search(nr_src(), 'MD4DST', mode='auto')

    def test_read_only(self):
        src = nr_src()
        before = (repr(src.peers), repr(src.routes), repr(src.nodes))
        nr_route.search(src, 'MD4DST', now=NOW)
        self.assertEqual(before, (repr(src.peers), repr(src.routes), repr(src.nodes)))


if __name__ == '__main__':
    unittest.main()
