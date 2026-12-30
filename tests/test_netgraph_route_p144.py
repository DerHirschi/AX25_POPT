"""PRIO 144 (doc/protokolle/NETZ_LAGEBILD.md §5.4): net.route also finds mixed chains - AX.25 (over digis) to a node,
there 'C' onward, over several nodes - with the kind of every link and the text to type per stage (contract with
DEV-GUI, GUI>PRP-11: kind, stages {at, kind, to, via, port, cert, connect, span}, hops column 6). Pure: no core, no
Tk, nothing sent. Calls made up: MD1NOD own, MD9DIG digi, MD2NBA / MD3NBB nodes, MD4DST distant node, MD7USR user."""
import cli  # noqa: F401  (import order)
import random
import time
import unittest

from core.netgraph import ax25_route
from core.netgraph.limits import AX25_DIGIS_MAX, AX25_HOPS_MAX
from core.netgraph.model import Graph

NOW = 1_800_000_000.0


def graph():
    """ own -ax25- MD9DIG -ax25- MD2NBA (node); MD2NBA onward MD7USR; MD2NBA NET/ROM MD4DST; MD4DST live MD8USR """
    g = Graph()
    g.add_station('MD1NOD', 'own', typ='own')
    g.add_edge('MD1NOD', 'MD9DIG', 'ax25', 'proven', 'mh', last=NOW, n=9, port=1)
    g.add_edge('MD9DIG', 'MD2NBA', 'ax25', 'proven', 'mh', last=NOW, n=9, port=1)
    g.add_station('MD2NBA', 'nr', typ='node')
    g.add_edge('MD2NBA', 'MD7USR', 'onward', 'uncertain', 'conn', last=NOW)
    g.add_edge('MD2NBA', 'MD4DST', 'netrom', 'reported', 'nr', last=NOW, kind='netrom_route')
    g.add_edge('MD4DST', 'MD8USR', 'live', 'proven', 'live', last=NOW, n=5, kind='node_ax25')
    return g


def mixed(res):
    return [p for p in res['paths'] if p['kind'] == 'mixed']


class TestMixedChain(unittest.TestCase):
    def test_ax25_to_a_node_then_connect(self):
        res = ax25_route.search(graph(), {'MD1NOD'}, 'MD7USR', now=NOW)
        self.assertEqual([p['kind'] for p in res['paths']], ['mixed'])      # no AX.25 way to MD7USR
        p = res['paths'][0]
        self.assertEqual([h[5] for h in p['hops']], ['digi', 'digi', 'node_connect'])
        self.assertEqual([[h[0], h[1]] for h in p['hops']], [['MD1NOD', 'MD9DIG'], ['MD9DIG', 'MD2NBA'],
                                                            ['MD2NBA', 'MD7USR']])
        s1, s2 = p['stages']
        self.assertEqual(s1, {'at': 'MD1NOD', 'kind': 'ax25', 'to': 'MD2NBA', 'via': ['MD9DIG'], 'port': 1,
                              'cert': 'proven', 'connect': 'C MD2NBA via MD9DIG', 'span': [0, 2]})
        self.assertEqual(s2, {'at': 'MD2NBA', 'kind': 'node_connect', 'to': 'MD7USR', 'via': [], 'port': -1,
                              'cert': 'uncertain', 'connect': 'C MD7USR', 'span': [2, 3]})
        self.assertEqual(p['connect'], 'C MD2NBA via MD9DIG')     # what 'Connect...' prefills: the first stage only
        self.assertEqual(p['port'], 1)
        self.assertEqual(p['cost'], sum(h[3] for h in p['hops']) + ax25_route.STAGE_COST)

    def test_several_nodes(self):
        res = ax25_route.search(graph(), {'MD1NOD'}, 'MD8USR', now=NOW)
        p = mixed(res)[0]
        self.assertEqual([(s['at'], s['kind'], s['connect']) for s in p['stages']],
                         [('MD1NOD', 'ax25', 'C MD2NBA via MD9DIG'), ('MD2NBA', 'netrom', 'C MD4DST'),
                          ('MD4DST', 'node_connect', 'C MD8USR')])
        self.assertEqual([s['span'] for s in p['stages']], [[0, 2], [2, 3], [3, 4]])
        self.assertEqual([h[5] for h in p['hops']], ['digi', 'digi', 'netrom', 'node_connect'])
        self.assertEqual(p['stages'][1]['cert'], 'reported')

    def test_ax25_ways_first_then_mixed(self):
        g = graph()
        g.add_edge('MD2NBA', 'MD7USR', 'ax25', 'reported', 'mh', last=NOW, n=1)      # MD7USR heard via MD2NBA
        res = ax25_route.search(g, {'MD1NOD'}, 'MD7USR', now=NOW)
        kinds = [p['kind'] for p in res['paths']]
        self.assertEqual(kinds[0], 'ax25')
        self.assertEqual(res['paths'][0]['connect'], 'C MD7USR via MD9DIG MD2NBA')
        self.assertIn('mixed', kinds)
        self.assertEqual(kinds, sorted(kinds, key=lambda k: k != 'ax25'))

    def test_an_ax25_way_has_one_stage(self):
        res = ax25_route.search(graph(), {'MD1NOD'}, 'MD2NBA', now=NOW)
        p = res['paths'][0]
        self.assertEqual(p['kind'], 'ax25')
        self.assertEqual(p['stages'], [{'at': 'MD1NOD', 'kind': 'ax25', 'to': 'MD2NBA', 'via': ['MD9DIG'], 'port': 1,
                                        'cert': 'proven', 'connect': 'C MD2NBA via MD9DIG', 'span': [0, 2]}])
        self.assertTrue(all(h[5] == 'digi' for h in p['hops']))
        self.assertFalse(mixed(res))

    def test_too_many_digis_stage_has_no_text(self):
        g = Graph()
        g.add_station('MD1NOD', 'own')
        chain = ['MD1NOD'] + [f'MD{i}DG{i}' for i in range(1, 10)] + ['MD7USR']
        for a, b in zip(chain, chain[1:]):
            g.add_edge(a, b, 'ax25', 'proven', 'mh', last=NOW, n=9)
        p = ax25_route.search(g, {'MD1NOD'}, 'MD7USR', mode='short', now=NOW)['paths'][0]
        self.assertEqual((p['reason'], p['connect'], p['stages'][0]['connect']), ('too_many_digis', '', ''))


class TestRules(unittest.TestCase):
    def test_a_node_link_has_a_direction(self):
        g = graph()
        g.add_edge('MD3USR', 'MD2NBA', 'onward', 'uncertain', 'conn', last=NOW)         # from MD3USR, not from NBA
        self.assertFalse(ax25_route.search(g, {'MD1NOD'}, 'MD3USR', now=NOW)['paths'])

    def test_the_first_stage_is_ax25(self):
        g = Graph()
        g.add_station('MD1NOD', 'own')
        g.add_edge('MD1NOD', 'MD2NBA', 'onward', 'uncertain', 'conn', last=NOW)
        g.add_edge('MD1NOD', 'MD3NBB', 'netrom', 'proven', 'nr', last=NOW, kind='netrom_link')
        g.add_edge('MD3NBB', 'MD7USR', 'netrom', 'reported', 'nr', last=NOW, kind='netrom_route')
        res = ax25_route.search(g, {'MD1NOD'}, 'MD2NBA', now=NOW)
        self.assertEqual(res['paths'], [])
        self.assertEqual(ax25_route.search(g, {'MD1NOD'}, 'MD7USR', now=NOW)['paths'], [])   # NET/ROM from us: no

    def test_eight_digis_at_most_before_a_node(self):
        g = Graph()
        g.add_station('MD1NOD', 'own')
        chain = ['MD1NOD'] + [f'MD{i}DG{i}' for i in range(1, AX25_DIGIS_MAX + 2)] + ['MD2NBA']
        for a, b in zip(chain, chain[1:]):
            g.add_edge(a, b, 'ax25', 'proven', 'mh', last=NOW, n=9)
        g.add_edge('MD2NBA', 'MD7USR', 'onward', 'uncertain', 'conn', last=NOW)
        self.assertFalse(mixed(ax25_route.search(g, {'MD1NOD'}, 'MD7USR', now=NOW)))     # 9 digis to the node
        g2 = Graph()
        g2.add_station('MD1NOD', 'own')
        chain = chain[:AX25_DIGIS_MAX + 1] + ['MD2NBA']                                 # 8 digis
        for a, b in zip(chain, chain[1:]):
            g2.add_edge(a, b, 'ax25', 'proven', 'mh', last=NOW, n=9)
        g2.add_edge('MD2NBA', 'MD7USR', 'onward', 'uncertain', 'conn', last=NOW)
        p = mixed(ax25_route.search(g2, {'MD1NOD'}, 'MD7USR', now=NOW))[0]
        self.assertEqual(len(p['stages'][0]['via']), AX25_DIGIS_MAX)

    def test_max_hops_counts_every_link(self):
        self.assertFalse(ax25_route.search(graph(), {'MD1NOD'}, 'MD8USR', max_hops=3, now=NOW)['paths'])
        self.assertTrue(ax25_route.search(graph(), {'MD1NOD'}, 'MD8USR', max_hops=4, now=NOW)['paths'])
        self.assertEqual(AX25_HOPS_MAX, 12)

    def test_safe_takes_proven_links_only(self):
        res = ax25_route.search(graph(), {'MD1NOD'}, 'MD7USR', mode='safe', now=NOW)
        self.assertEqual(res['paths'], [])                         # the onward connect is uncertain
        g = graph()
        g.add_edge('MD2NBA', 'MD7USR', 'live', 'proven', 'live', last=NOW, n=5, kind='node_ax25')
        p = ax25_route.search(g, {'MD1NOD'}, 'MD7USR', mode='safe', now=NOW)['paths'][0]
        self.assertTrue(all(h[2] == 'proven' for h in p['hops']))

    def test_no_loops(self):
        g = graph()
        g.add_edge('MD2NBA', 'MD9DIG', 'onward', 'uncertain', 'conn', last=NOW)     # back to the digi
        g.add_edge('MD9DIG', 'MD7USR', 'onward', 'proven', 'conn', last=NOW)
        for p in ax25_route.search(g, {'MD1NOD'}, 'MD7USR', now=NOW)['paths']:
            calls = [p['hops'][0][0]] + [h[1] for h in p['hops']]
            self.assertEqual(len(calls), len(set(calls)), p['hops'])

    def test_read_only(self):
        g = graph()
        before = {k: e.row() for k, e in g.edges.items()}
        ax25_route.search(g, {'MD1NOD'}, 'MD8USR', now=NOW)
        self.assertEqual(before, {k: e.row() for k, e in g.edges.items()})


def big_graph(stations=2000, seed=144):
    """ x20 of the live picture (P147: ~99 stations x20, more for room): 2000 stations, ~5000 edges of every
    kind; deterministic """
    rnd = random.Random(seed)
    calls = ['MD1NOD'] + [f'MD{1 + i % 9}{chr(65 + i // 676 % 26)}{chr(65 + i // 26 % 26)}{chr(65 + i % 26)}'
                          for i in range(1, stations)]
    g = Graph()
    g.add_station('MD1NOD', 'own', typ='own')
    nodes = calls[1:200]
    for c in nodes:
        g.add_station(c, 'nr', typ='node')
    for i in range(1, stations):
        a = calls[rnd.randrange(0, i)]
        g.add_edge(a, calls[i], 'ax25', rnd.choice(('proven', 'reported', 'uncertain')), 'mh', last=NOW, n=3)
    for _ in range(1500):
        g.add_edge(rnd.choice(nodes), rnd.choice(calls), 'onward', 'uncertain', 'conn', last=NOW)
    for _ in range(800):
        g.add_edge(rnd.choice(nodes), rnd.choice(nodes), 'netrom', 'reported', 'nr', last=NOW, kind='netrom_route')
    for _ in range(800):
        g.add_edge(rnd.choice(nodes), rnd.choice(calls), 'live', rnd.choice(('proven', 'uncertain')), 'live',
                   last=NOW, n=2, kind=rnd.choice(('digi', 'node_ax25', 'netrom', 'uncertain')))
    return g, calls


# CPU time of the calling thread (time.thread_time: Py 3.7+, every target); process_time where a platform lacks it
_cpu = getattr(time, 'thread_time', time.process_time)


class TestLoad(unittest.TestCase):
    def test_x20_under_100_ms(self):
        """ KOORDINATION: computing time < 100 ms at x20 (mode all: three AX.25 and up to three mixed searches).
        CPU time of this thread, the best of 5 runs per destination: the suite runs blocks in parallel on a busy
        host, the wall clock measures the host. Measured 28.12. on ws: ~35 ms per search (best of 20).
        KOORDINATION>TESTWACHE-192: thread_time, not process_time - in a suite block the process still has threads of
        tests before this one (instances, workers, Tk taskers); process_time counted their CPU too """
        g, calls = big_graph()
        worst = 0.0
        found = 0
        for dest in calls[-20:]:
            spent = []
            for _ in range(5):
                t = _cpu()
                res = ax25_route.search(g, {'MD1NOD'}, dest, now=NOW)
                spent.append(_cpu() - t)
            worst = max(worst, min(spent))
            found += bool(mixed(res))
        self.assertLess(worst, 0.100, f'worst {worst * 1000:.1f} ms')
        self.assertGreater(found, 0)                                # the graph does have mixed chains


if __name__ == '__main__':
    unittest.main()
