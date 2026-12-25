"""Pacman review P6-P9 (R58, KOORDINATION>GUI-186): the drawing and the live path events of the Pacman tab.

P6: a config read per edge (POPT_CFG.get_stat_CFG_keys in _add_edge), a list of drawn edges searched per edge,
get + set (two copies of the table) per digi of every event. Measured on ws (200 events with 5 digis each, a 200
edge table): 112-178 ms before, 25-33 ms after; config reads per drawing 200 before, 0 after (one mirror read)."""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import tkinter as tk
import unittest
from tkinter import ttk
from types import SimpleNamespace
from unittest import mock

from gui.plots import pacman_store as ps

OWN = ['MD1XYZ', 'MD1XYZ-2']


class _Tab(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as ex:
            self.skipTest(f'no display: {ex}')
        self.root.withdraw()
        self.addCleanup(self.root.destroy)
        from gui.plots import guiLiveConnPath as lcp
        self.lcp = lcp
        self.mirror = mock.Mock(get_pacman_data=mock.Mock(return_value={}),
                                get_stat_CFG_keys=mock.Mock(return_value=list(OWN)))
        for p in (mock.patch.object(lcp, 'mirror_of', return_value=self.mirror),
                  mock.patch.object(lcp, 'core_call_then', return_value=1)):
            p.start()
            self.addCleanup(p.stop)
        nb = ttk.Notebook(self.root)
        nb.pack()
        self.tab = lcp.LiveConnPath(SimpleNamespace(channel_index=1), nb)
        nb.add(self.tab, text='x')
        p = mock.patch.object(self.tab, '_visible', return_value=True)
        p.start()
        self.addCleanup(p.stop)

    def event(self, node, path=(), ch_id=1, port_id=2):
        self.tab.add_LivePath_plot_task((node, ch_id, port_id, list(path)))


class TestP6(_Tab):
    def test_own_calls_read_once_per_drawing(self):
        from cfg.popt_config import POPT_CFG
        for n in range(10):
            self.event(f'MD{n}AAA', path=['MD9DIG'])
        self.mirror.get_stat_CFG_keys.reset_mock()
        with mock.patch.object(POPT_CFG, 'get_stat_CFG_keys') as raw:
            self.tab._update_node_pos(1)
        raw.assert_not_called()                                         # S2: through the mirror only
        self.mirror.get_stat_CFG_keys.assert_called_once_with()

    def test_own_calls_read_once_per_event(self):
        self.mirror.get_stat_CFG_keys.reset_mock()
        with mock.patch.object(self.tab, 'update_plot_f_ch'):
            self.event('MD4CCC', path=['MD2AAA', 'MD3BBB', 'MD5DIG', 'MD6DIG'])
        self.mirror.get_stat_CFG_keys.assert_called_once_with()

    def test_each_edge_drawn_once(self):
        self.tab._store.set(1, {'HOME': ['MD2AAA'], 'MD2AAA': ['HOME', 'MD3BBB'], 'MD3BBB': ['MD2AAA']}, 'HOME', 7)
        with mock.patch.object(self.tab, '_add_edge', wraps=self.tab._add_edge) as add:
            self.tab._update_node_pos(1)
        self.assertEqual(add.call_count, 2)
        self.assertEqual(sorted(map(sorted, self.tab._g.edges())), [['HOME', 'MD2AAA'], ['MD2AAA', 'MD3BBB']])

    def test_unreadable_own_calls_draw_raw_names(self):
        self.mirror.get_stat_CFG_keys.side_effect = OSError('gone')
        self.tab._store.set(1, {'HOME': ['MD2AAA']}, 'HOME', 7)
        with self.assertLogs('', 'WARNING'):
            self.tab._update_node_pos(1)
        self.assertEqual(sorted(self.tab._g.nodes()), ['HOME', 'MD2AAA'])

    def test_path_walk_as_before(self):
        """ the connected path is cut back to the last visit of a node (the old reverse/index/reverse) """
        with mock.patch.object(self.tab, 'update_plot_f_ch'):
            self.event('MD4CCC', path=['MD2AAA', 'MD3BBB'])
            self.assertEqual(self.tab._connected_path[1], ['HOME', 'MD2AAA', 'MD3BBB', 'MD4CCC'])
            self.event('MD2AAA')                                        # back over MD2AAA
            self.assertEqual(self.tab._connected_path[1], ['HOME', 'MD2AAA'])
            self.event('MD5DDD')
        paths, last_hop, _seed = self.tab._get_ch_data(1)
        self.assertEqual(paths, {'HOME': ['MD2AAA'], 'MD2AAA': ['MD3BBB', 'MD5DDD'], 'MD3BBB': ['MD4CCC'],
                                 'MD4CCC': ['MD2AAA']})
        self.assertEqual(last_hop, 'MD5DDD')
        self.assertEqual(self.tab._connected_path[1], ['HOME', 'MD2AAA', 'MD5DDD'])


class TestP7(_Tab):
    """ review P7: own calls are HOME everywhere, not only in the edges """

    def test_own_last_hop_is_home_and_marked(self):
        with mock.patch.object(self.tab, 'update_plot_f_ch'):
            self.event('MD3BBB', path=['MD2AAA'])
            self.event('MD1XYZ-2')                                      # back to an own call
        paths, last_hop, _seed = self.tab._get_ch_data(1)
        self.assertEqual(last_hop, 'HOME')
        self.assertEqual(paths, {'HOME': ['MD2AAA'], 'MD2AAA': ['MD3BBB'], 'MD3BBB': ['HOME']})
        self.assertEqual(self.tab._connected_path[1], ['HOME'])
        self.tab._update_node_pos(1)
        with mock.patch.object(self.tab._plot1, 'text') as text:
            self.tab._update_node_label(1)
        red = [c.kwargs['s'] for c in text.call_args_list if c.kwargs['bbox']['facecolor'] == '#f70505']
        self.assertEqual(red, ['HOME'])

    def test_own_call_as_digi_no_self_edge(self):
        with mock.patch.object(self.tab, 'update_plot_f_ch'):
            self.event('MD2AAA', path=['MD1XYZ'])                       # over the own digi: HOME already
        self.assertEqual(self.tab._get_ch_data(1)[0], {'HOME': ['MD2AAA']})

    def test_red_edge_with_own_call_found(self):
        with mock.patch.object(self.tab, 'update_plot_f_ch'):
            self.event('MD2AAA')
        self.tab._store.set(1, {'MD1XYZ': ['MD2AAA']}, 'MD2AAA', 7)    # stored before R58 with the raw call
        self.tab._update_node_pos(1)
        self.assertEqual(self.tab._g.edges['HOME', 'MD2AAA']['color'], 'red')

    def test_stored_own_call_next_to_home_no_loop(self):
        self.tab._store.set(1, {'HOME': ['MD1XYZ', 'MD2AAA']}, 'HOME', 7)
        self.tab._update_node_pos(1)
        self.assertEqual(sorted(map(sorted, self.tab._g.edges())), [['HOME', 'MD2AAA']])


class TestP8(_Tab):
    def test_label_of_the_drawn_channel(self):
        """ review P8: graph of channel 2 while channel 1 is the current one - the red label is channel 2's """
        with mock.patch.object(self.tab, 'update_plot_f_ch'):
            self.event('MD2AAA', ch_id=1)
            self.event('MD3BBB', ch_id=2)
        with mock.patch.object(self.tab._plot1, 'text') as text:
            self.tab._update_graph(2)
        red = [c.kwargs['s'] for c in text.call_args_list if c.kwargs['bbox']['facecolor'] == '#f70505']
        self.assertEqual(red, ['MD3BBB'])


class TestP9(_Tab):
    """ review P9: spring_layout(seed=...) is stable only for the same graph; the last positions of the channel are
        the start now. Measured on ws (30 node table, 10 times one node more): the old nodes moved 0.15 on average
        (max 0.26, layout coordinates -1..1) before, 0.087 (max 0.21) after """

    def setUp(self):
        super().setUp()
        self.real = self.lcp.nx.spring_layout
        self.calls = []
        p = mock.patch.object(self.lcp.nx, 'spring_layout', side_effect=self.layout)
        p.start()
        self.addCleanup(p.stop)
        p = mock.patch.object(self.tab, 'update_plot_f_ch')
        p.start()
        self.addCleanup(p.stop)

    def layout(self, g, pos=None, seed=None):
        self.calls.append((sorted(g.nodes()), dict(pos or {}), seed))
        return self.real(g, pos=pos, seed=seed)

    def test_last_positions_are_the_start(self):
        self.event('MD3BBB', path=['MD2AAA'])
        self.tab._update_node_pos(1)
        first = dict(self.tab._pos)
        self.assertEqual(self.calls[0][1], {})                          # nothing drawn yet: no start
        self.tab.resetHome_LivePath_plot_task(1)
        self.event('MD4CCC')
        self.tab._update_node_pos(1)
        nodes, start, seed = self.calls[1]
        self.assertEqual(set(start), set(first))                        # the old nodes, the new one at random
        self.assertIn('MD4CCC', nodes)
        for node, xy in start.items():
            self.assertEqual(list(xy), list(first[node]))
        self.assertEqual(seed, self.tab._get_ch_data(1)[2])

    def test_new_seed_new_layout(self):
        self.event('MD2AAA')
        self.tab._update_node_pos(1)
        self.tab._refresh_btn()                                         # button: a new layout
        self.assertEqual(self.calls[-1][1], {})

    def test_channels_apart(self):
        self.event('MD2AAA', ch_id=1)
        self.event('MD2AAA', ch_id=2)
        self.tab._update_node_pos(1)
        self.tab._update_node_pos(2)
        self.assertEqual(self.calls[-1][1], {})                         # channel 2 does not start from 1


def _old_is_conn_path(conn_path, nodes):
    """ _is_conn_path until R58 (review P11: a dead branch, a list compare per step) """
    if not conn_path:
        return False
    if conn_path == list(nodes):
        return True
    for node1, node2 in zip(nodes, nodes[1:]):
        for i in range(len(conn_path) - 1):
            if [node1, node2] == conn_path[i:i + 2] or [node2, node1] == conn_path[i:i + 2]:
                return True
    return False


class TestP11(_Tab):
    def test_conn_path_as_before(self):
        import itertools
        names = ['HOME', 'MD2AAA', 'MD3BBB', 'MD4CCC']
        for length in range(1, 5):
            for conn_path in itertools.permutations(names, length):
                self.tab._connected_path[1] = list(conn_path)
                for edge in itertools.permutations(names, 2):
                    with self.subTest(conn_path=conn_path, edge=edge):
                        self.assertEqual(self.tab._is_conn_path(1, edge), _old_is_conn_path(list(conn_path), edge))

    def test_no_dead_code_in_init(self):
        import ast
        import inspect
        import textwrap
        tree = ast.parse(textwrap.dedent(inspect.getsource(self.lcp.LiveConnPath.__init__)))
        strings = [n for n in ast.walk(tree) if isinstance(n, ast.Expr) and isinstance(n.value, ast.Constant)
                   and isinstance(n.value.value, str)]
        self.assertEqual(strings, [])                                   # the test data string is gone
        self.assertNotIn('#self.', inspect.getsource(self.lcp))         # commented-out code


class TestStoreStep(unittest.TestCase):
    def test_step_in_place(self):
        store = ps.PacmanStore()
        seed = store.get(4)[2]
        self.assertTrue(store.step(4, 'MD2AAA'))
        self.assertFalse(store.step(4, 'MD2AAA'))                       # the last hop already
        self.assertTrue(store.step(4, 'MD3BBB'))
        self.assertEqual(store.get(4), ({'HOME': ['MD2AAA'], 'MD2AAA': ['MD3BBB']}, 'MD3BBB', seed))

    def test_step_keeps_the_limits(self):
        store = ps.PacmanStore()
        for n in range(ps.NODE_HOPS_MAX + 5):
            store.step(1, f'MD{n}HOP')
            store.step(1, 'HOME')
        hops = store.get(1)[0]['HOME']
        self.assertEqual(len(hops), ps.NODE_HOPS_MAX)
        self.assertEqual(hops[-1], f'MD{ps.NODE_HOPS_MAX + 4}HOP')
        store = ps.PacmanStore()
        for n in range(ps.CHANNEL_NODES_MAX + 5):
            store.step(2, f'MD{n}NOD')
        paths = store.get(2)[0]
        self.assertEqual(len(paths), ps.CHANNEL_NODES_MAX)
        self.assertIn('HOME', paths)
        self.assertNotIn('MD0NOD', paths)


if __name__ == '__main__':
    unittest.main()
