"""PRIO 101: frozen example answers of net.graph, net.route and net.nr_route (doc/protokolle/NETZ_LAGEBILD.md §7) for
DEV-GUI-2, who builds the picture and the route window against them before the facade exists.

The files in tests/fixtures/netgraph/*.json are built here from made-up sources with a fixed clock. This test
fails when the core gives another answer than the frozen one: then either the change is a mistake, or the
answer form changed on purpose - then regenerate (POPT_FUNK_NETGRAPH_FIXTURES=write) and tell DEV-GUI-2.
Calls made up (MD<n>xxx), no addresses."""
import cli  # noqa: F401  (import order)
import json
import os
import unittest

from core.netgraph import ax25_route, nr_route
from core.netgraph.model import DEFAULT_LAYERS, Graph
from core.netgraph.nr_route import NrSources

NOW = 1_800_000_000.0
DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'fixtures', 'netgraph')
FORMAT = 1                      # the answer form of §7 these files show


def picture() -> Graph:
    g = Graph()
    g.add_station('MD1NOD', 'own', typ='own', alias='NOD1', last=NOW, pos=(50.1, 8.6, 'userdb', False))
    g.add_station('MD9DIG', 'mh', typ='digi', last=NOW - 60, pos=(50.2, 8.7, 'locator', True))
    g.add_station('MD2NBA', 'nr', typ='node', alias='NBA', last=NOW - 30)
    g.add_station('MD4DST', 'nr', typ='node', alias='DST4', last=NOW - 600)
    g.add_station('MD7USR', 'mh', typ='user', last=NOW - 120)
    g.add_station('MD8USR', 'onward', typ='unknown', last=NOW - 900, unproven=True)
    g.add_edge('MD1NOD', 'MD9DIG', 'ax25', 'proven', 'mh', last=NOW - 60, n=40, port=1)
    g.add_edge('MD9DIG', 'MD7USR', 'ax25', 'reported', 'mh', last=NOW - 120, n=12, port=1)
    g.add_edge('MD1NOD', 'MD2NBA', 'live', 'proven', 'live', last=NOW - 30, n=5, port=2, kind='dest')
    g.add_edge('MD2NBA', 'MD8USR', 'onward', 'uncertain', 'fwd', last=NOW - 900, port=2)
    g.add_edge('MD1NOD', 'MD2NBA', 'netrom', 'proven', 'nr', last=NOW - 30, port=2, quality=203,
               kind='netrom_link')
    g.add_edge('MD2NBA', 'MD4DST', 'netrom', 'reported', 'nr', last=NOW - 600, quality=180, kind='netrom_route')
    return g


def picture_mixed() -> Graph:
    """ PRIO 144 (§5.4): the picture with MD2NBA also heard over the digi - a mixed chain to MD8USR: AX.25 over
    MD9DIG to the node MD2NBA, there 'C MD8USR' (the onward connect) """
    g = picture()
    g.add_edge('MD9DIG', 'MD2NBA', 'ax25', 'reported', 'mh', last=NOW - 60, n=8, port=1)
    return g


def graph_answer(layers) -> dict:
    ans = picture().answer(own={'MD1NOD'}, layers=layers)
    return dict({'version': 7, 'built': NOW}, **ans)


def nr_sources() -> NrSources:
    return NrSources(
        own={'MD1NOD'},
        peers=[{'call': 'MD2NBA', 'alias': 'NBA', 'port': 2, 'up': True, 'quality': 20, 'digis': []},
               {'call': 'MD3NBB', 'alias': 'NBB', 'port': 3, 'up': True, 'quality': 40, 'digis': ['MD9DIG']}],
        routes={'MD2NBA': {'MD4DST': 300}, 'MD3NBB': {'MD4DST': 700, 'MD5DST': 400}},
        nodes={'MD2NBA': 'NBA', 'MD3NBB': 'NBB', 'MD4DST': 'DST4', 'MD5DST': 'DST', 'MD6DST': 'DST'},
        heard=[], nrr=[],
        live=[('MD4DST', 'MD7USR', 2, 'netrom', NOW - 7200, NOW - 3600, 4, True)])


def build() -> dict:
    """ file name -> answer """
    return {
        'net_graph_default.json': graph_answer(DEFAULT_LAYERS),
        'net_graph_with_netrom.json': graph_answer(DEFAULT_LAYERS + ('netrom',)),
        'net_route_ax25.json': ax25_route.search(picture(), {'MD1NOD'}, 'MD7USR', now=NOW),
        'net_route_not_found.json': ax25_route.search(picture(), {'MD1NOD'}, 'MD4DST', now=NOW),
        'net_route_mixed.json': ax25_route.search(picture_mixed(), {'MD1NOD'}, 'MD8USR', now=NOW),
        'net_nr_route_chain.json': nr_route.search(nr_sources(), 'MD7USR', now=NOW),
        'net_nr_route_ambiguous.json': nr_route.search(nr_sources(), 'DST', now=NOW),
        'net_nr_route_not_found.json': nr_route.search(nr_sources(), 'MD8USR', now=NOW),
    }


def plain(value):
    """ the answer as JSON gives it back (tuples -> lists) """
    return json.loads(json.dumps(value, sort_keys=True))


def write():
    os.makedirs(DIR, exist_ok=True)
    for name, ans in build().items():
        with open(os.path.join(DIR, name), 'w', encoding='ascii') as fh:
            json.dump({'format': FORMAT, 'answer': plain(ans)}, fh, indent=1, sort_keys=True)
            fh.write('\n')


class TestFrozenAnswers(unittest.TestCase):
    def test_answers_as_frozen(self):
        for name, ans in build().items():
            with self.subTest(name=name):
                with open(os.path.join(DIR, name), encoding='ascii') as fh:
                    frozen = json.load(fh)
                self.assertEqual(frozen['format'], FORMAT)
                self.assertEqual(plain(ans), frozen['answer'])

    def test_every_file_built(self):
        on_disk = {n for n in os.listdir(DIR) if n.endswith('.json')}
        self.assertEqual(on_disk, set(build()))

    def test_what_the_gui_relies_on(self):
        files = build()
        self.assertNotIn('netrom', {e[2] for e in files['net_graph_default.json']['edges']})
        self.assertIn('netrom', {e[2] for e in files['net_graph_with_netrom.json']['edges']})
        self.assertEqual(files['net_route_ax25.json']['paths'][0]['connect'], 'C MD7USR via MD9DIG')
        chain = files['net_nr_route_chain.json']['chains'][0]
        self.assertEqual(chain['steps'], ['C MD2NBA', 'C MD4DST', 'C MD7USR'])
        self.assertEqual(files['net_nr_route_ambiguous.json']['ambiguous'], ['MD5DST', 'MD6DST'])
        self.assertEqual(files['net_nr_route_not_found.json']['nearest']['reason'], 'not_in_table')

    def test_no_address_in_files(self):
        import re
        for name in os.listdir(DIR):
            with open(os.path.join(DIR, name), encoding='ascii') as fh:
                text = fh.read()
            self.assertIsNone(re.search(r'\d+\.\d+\.\d+\.\d+', text), name)


if __name__ == '__main__':
    if os.environ.get('POPT_FUNK_NETGRAPH_FIXTURES') == 'write':
        write()
    unittest.main()
