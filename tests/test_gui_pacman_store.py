"""PRIO 101 a (KOORDINATION 26.12., doc/protokolle/NETZ_LAGEBILD.md §4.6): the Pacman tab is a view of the core's
live edges. gui/plots/pacman_store.view chooses what a channel draws - the running path (snapshot channels, path)
red, the edges of the channel's port around it, unproven ones dashed, at most 40 nodes, 'delete' hides what was
seen before it but never the running path. Tk-free; calls MD<n>xxx only."""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import types
import unittest
from unittest import mock

from gui.plots import pacman_store as ps

OWN = 'MD1OWN'


def edge(a, b, port=1, kind='digi', last=10.0, proven=True):
    return [a, b, port, kind, 1.0, last, 1, proven]


def row(path, port=1, my_call=OWN):
    return {'ch_id': 1, 'my_call': my_call, 'port_id': port,
            'path': [{'call': c, 'kind': 'digi', 'proven': True, 'since': 1.0} for c in path]}


EDGES = [edge(OWN, 'MD9DIG', last=10), edge('MD9DIG', 'MD2DST', kind='dest', last=11),
         edge('MD2DST', 'MD3NOD', kind='node_ax25', last=12, proven=False),
         edge(OWN, 'MD5OTH', port=2, last=13)]


class TestView(unittest.TestCase):
    def test_running_path_red_from_the_own_call(self):
        """ review F2/F6: the path of the snapshot from the start on, its start is the own call (no HOME) """
        v = ps.view(EDGES, row(['MD9DIG', 'MD2DST']), {OWN})
        self.assertIn((OWN, 'MD9DIG', ps.RED), v.edges)
        self.assertIn(('MD9DIG', 'MD2DST', ps.RED), v.edges)
        self.assertEqual(v.last_hop, 'MD2DST')
        self.assertNotIn('HOME', v.nodes)

    def test_only_the_port_of_the_channel(self):
        """ review F5: an edge of another port is not this connection's surroundings """
        v = ps.view(EDGES, row(['MD9DIG']), {OWN})
        self.assertNotIn('MD5OTH', v.nodes)

    def test_unproven_edge_dashed(self):
        """ review F7: an onward connect the core did not prove is drawn unsure """
        v = ps.view(EDGES, row(['MD9DIG', 'MD2DST']), {OWN})
        self.assertIn(('MD2DST', 'MD3NOD', ps.UNSURE), v.edges)

    def test_proven_wins_for_the_same_pair(self):
        v = ps.view([edge('MD2AAA', 'MD3BBB', kind='node_ax25', last=5, proven=False),
                     edge('MD3BBB', 'MD2AAA', kind='dest', last=4, proven=True)], None, {'MD2AAA'})
        self.assertEqual(v.edges, [('MD2AAA', 'MD3BBB', ps.SURE)])

    def test_without_connection_around_the_own_calls(self):
        v = ps.view(EDGES, None, {OWN})
        self.assertEqual(v.nodes[0], OWN)
        self.assertIn('MD5OTH', v.nodes)                 # every port
        self.assertEqual(v.last_hop, '')
        self.assertFalse([e for e in v.edges if e[2] == ps.RED])

    def test_without_own_call_the_newest_edge(self):
        v = ps.view(EDGES, None, set())
        self.assertIn(v.nodes[0], (OWN, 'MD5OTH'))

    def test_delete_hides_older_edges_not_the_running_path(self):
        """ review F1: after 'delete' the running path stays drawn, newer edges come again """
        v = ps.view(EDGES, row(['MD9DIG', 'MD2DST']), {OWN}, since=11.5)
        self.assertEqual(sorted(v.edges), sorted([(OWN, 'MD9DIG', ps.RED), ('MD9DIG', 'MD2DST', ps.RED),
                                                  ('MD2DST', 'MD3NOD', ps.UNSURE)]))
        v = ps.view(EDGES, None, {OWN}, since=100)
        self.assertEqual(v.edges, [])

    def test_running_path_without_learnt_edges(self):
        """ the core trims edges; the running path is drawn from the snapshot all the same """
        v = ps.view([], row(['MD9DIG', 'MD2DST']), {OWN})
        self.assertEqual(sorted(v.edges), sorted([(OWN, 'MD9DIG', ps.RED), ('MD9DIG', 'MD2DST', ps.RED)]))

    def test_at_most_40_nodes_path_first(self):
        star = [edge('MD9DIG', f'MD{n % 9 + 1}S{n:02d}', last=n) for n in range(80)]
        v = ps.view(star + [edge(OWN, 'MD9DIG', last=1)], row(['MD9DIG']), {OWN})
        self.assertEqual(ps.MAX_NODES, 40)
        self.assertEqual(len(v.nodes), 40)
        self.assertEqual(v.nodes[:2], [OWN, 'MD9DIG'])
        self.assertEqual(v.total, 82)
        self.assertIn('MD8S79', v.nodes)                 # the newest first
        self.assertNotIn('MD1S00', v.nodes)
        shown = set(v.nodes)
        self.assertTrue(all(a in shown and b in shown for a, b, _s in v.edges))

    def test_long_running_path_clipped(self):
        path = [f'MD{n % 9 + 1}P{n:02d}' for n in range(50)]
        v = ps.view([], row(path), {OWN})
        self.assertEqual(len(v.nodes), 40)
        self.assertEqual(len(v.edges), 39)

    def test_broken_rows_and_loops_skipped(self):
        v = ps.view([None, ['x'], edge('MD2AAA', 'MD2AAA'), edge('', 'MD3BBB'),
                     ['MD2AAA', 'MD3BBB', 1, 'digi', 1, 'late', 1, True], edge('MD2AAA', 'MD4CCC')], None, {'MD2AAA'})
        self.assertEqual(v.edges, [('MD2AAA', 'MD4CCC', ps.SURE)])

    def test_frozen_row(self):
        """ the snapshot comes frozen (mappingproxy) from a real client """
        frozen = types.MappingProxyType({**row([]), 'path': (types.MappingProxyType({'call': 'MD9DIG'}),
                                                             types.MappingProxyType({'call': 'MD9DIG'}))})
        self.assertEqual(ps.channel_path(frozen), (OWN, ['MD9DIG']))
        self.assertEqual(ps.channel_path(None), ('', []))


class TestStore(unittest.TestCase):
    def test_seed_kept_per_channel(self):
        s = ps.PacmanStore()
        self.assertEqual(s.seed(1), s.seed(1))
        with mock.patch.object(ps.random, 'randint', side_effect=[5, 6, 7]):
            s2 = ps.PacmanStore()
            self.assertEqual((s2.seed(1), s2.seed(2)), (5, 6))
            s2.new_seed(1)
            self.assertEqual(s2.seed(1), 7)

    def test_clear_with_a_new_layout(self):
        s = ps.PacmanStore()
        with mock.patch.object(ps.random, 'randint', side_effect=[5, 6]):
            s.seed(3)
            s.clear(3, 123.5)
        self.assertEqual((s.cleared(3), s.seed(3), s.cleared(4)), (123.5, 6, 0.0))

    def test_start_positions_only_with_the_same_seed(self):
        """ review P9: the last positions are the start of the next layout of the same seed """
        s = ps.PacmanStore()
        s.keep_positions(1, {'MD2AAA': (0.1, 0.2), 'MD3BBB': (0.3, 0.4)})
        self.assertEqual(s.start_positions(1, ['MD2AAA', 'MD4CCC']), {'MD2AAA': (0.1, 0.2)})
        s.new_seed(1)
        with mock.patch.object(ps.random, 'randint', return_value=s.seed(1) % ps.SEED_MAX + 1):
            s.new_seed(1)
        self.assertEqual(s.start_positions(1, ['MD2AAA']), {})


if __name__ == '__main__':
    unittest.main()
