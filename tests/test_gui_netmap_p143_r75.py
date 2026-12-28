import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""PRIO 143 (user 28.12., R75, route audit): (a) NET/ROM in the network picture only with port 'all' - a reported route
got no port, the port filter of net.graph left it out; (b) stations at one place wrote their map labels over each
other; (c) two port fields - the audit's port filters only its tables, greyed with a reason while a network frame is
shown; (d) the NET/ROM node list stayed empty without a target. Calls MD<n>xxx; Tk parts need a display."""
import tkinter as tk
import unittest
from tkinter import ttk
from types import SimpleNamespace
from unittest import mock

from core.netgraph import netgraph_ui_port, sources
from core.netgraph.model import Graph as CoreGraph
from gui.netmap import map_view, model
from netmap_examples import GRAPH, NOW, frozen

NETROM_LAYERS = ('ax25', 'onward', 'live', 'netrom')


def core_graph():
    """ own MD1OWN, NET/ROM neighbour MD2NBA on port 1 (reports MD4DST and MD5FAR), MD3NBB on port 2 (MD6DST) """
    g = CoreGraph()
    g.add_station('MD1OWN', 'own', typ='own', last=NOW)
    rc = {'peers': [
        {'call': 'MD2NBA', 'alias': 'NBA', 'port': 1, 'up': True, 'quality': 20, 'digis': [], 'internal': False},
        {'call': 'MD3NBB', 'alias': 'NBB', 'port': 2, 'up': True, 'quality': 40, 'digis': [], 'internal': False}],
        'routes': {'MD2NBA': {'MD4DST': 150, 'MD5FAR': 300}, 'MD3NBB': {'MD6DST': 90}},
        'nodes': {'MD4DST': 'DST', 'MD5FAR': 'FAR', 'MD6DST': 'DST6'}}
    sources.add_netrom(g, rc, 'MD1OWN', NOW)
    return g


def answer_for(port_id):
    g = core_graph()
    if port_id >= 0:
        g = netgraph_ui_port._view(g, port_id, '', 1, NETROM_LAYERS)
    return netgraph_ui_port.fit(g, 'MD1OWN', NETROM_LAYERS, 100, 100)


class TestPortFilter(unittest.TestCase):
    """ (a) """

    def pairs(self, port_id):
        return {frozenset(e[:2]) for e in answer_for(port_id)['edges']}

    def test_routes_of_a_neighbour_stay_with_its_port(self):
        self.assertEqual(self.pairs(1), {frozenset(p) for p in (('MD1OWN', 'MD2NBA'), ('MD2NBA', 'MD4DST'),
                                                                ('MD2NBA', 'MD5FAR'))})
        self.assertEqual(self.pairs(2), {frozenset(p) for p in (('MD1OWN', 'MD3NBB'), ('MD3NBB', 'MD6DST'))})
        self.assertEqual(len(self.pairs(-1)), 5)
        self.assertEqual(self.pairs(3), set())

    def test_gui_view_of_a_port_keeps_them(self):
        graph = model.parse_graph(frozen(answer_for(1)))
        view = model.build_view(graph, model.ViewFilter(view='netrom', layers=frozenset(model.LAYERS), port=1))
        self.assertEqual({c for c in view.stations}, {'MD1OWN', 'MD2NBA', 'MD4DST', 'MD5FAR'})
        self.assertEqual(len(view.edges), 3)

    def test_route_carries_the_transport_time(self):
        graph = model.parse_graph(frozen(answer_for(-1)))
        rows = {r[0]: r for r in model.node_rows(graph)}
        self.assertEqual(rows['MD2NBA'][4], 200)        # link quality 20 (10 ms) -> 200 ms
        self.assertEqual(rows['MD6DST'][4], 900)
        self.assertEqual(rows['MD4DST'][3], 2)          # hops


class TestNodeRows(unittest.TestCase):
    """ (d) model: every node, without a target fewest hops first, km from the own position """

    def setUp(self):
        self.graph = model.parse_graph(frozen(GRAPH))

    def test_without_target_every_node(self):
        rows = model.node_rows(self.graph)
        self.assertEqual({r[0] for r in rows}, model.netrom_nodes(self.graph))
        self.assertEqual([r[0] for r in rows][:2], ['MD4NOD', 'MD3NOD'])     # one hop, best time (90 < 200) first
        self.assertEqual(rows[0][4], 900)
        self.assertEqual(rows[1][2], round(model.distance_km((51.5, 7.5), (51.9, 8.1)), 1))
        self.assertEqual(rows[1][1], 'NODE3')
        self.assertEqual(rows[-1][0], 'MD5NOD')                             # two hops last

    def test_target_orders_by_distance_and_leads(self):
        point = model.area_point('JN58', self.graph)
        self.assertEqual(model.node_rows(self.graph, point)[0][0], 'MD5NOD')
        rows = model.node_rows(self.graph, model.area_point('MD4NOD', self.graph), first='MD4NOD')
        self.assertEqual(rows[0][0], 'MD4NOD')
        self.assertEqual(rows[0][2], 0.0)

    def test_no_position_no_km(self):
        g = model.parse_graph(frozen(dict(GRAPH, stations=[s for s in GRAPH['stations'] if s[0] != 'MD1OWN'])))
        self.assertTrue(all(r[2] == '-' for r in model.node_rows(g)))


class TestSamePlace(unittest.TestCase):
    """ (b) """

    def view(self, n):
        stations = {f'MD{i}PLC': model.Station(f'MD{i}PLC', lat=51.5, lon=7.5, typ='node') for i in range(n)}
        stations['MD9FAR'] = model.Station('MD9FAR', lat=48.0, lon=11.0, typ='node')
        return SimpleNamespace(stations=stations, edges=[])

    def test_one_label_per_place(self):
        markers, _paths, _n = map_view.map_items(self.view(3))
        labels = [m[2] for c, m in markers.items() if c != 'MD9FAR']
        self.assertEqual(labels, ['MD0PLC\nMD1PLC\nMD2PLC', '', ''])
        self.assertEqual(markers['MD9FAR'][2], 'MD9FAR')
        self.assertEqual(len(markers), 4)                   # every station keeps its marker (click)

    def test_more_than_four_are_counted(self):
        markers, _paths, _n = map_view.map_items(self.view(6))
        self.assertEqual(markers['MD0PLC'][2].split('\n'), ['MD0PLC', 'MD1PLC', 'MD2PLC', 'MD3PLC', '+2'])


def _tk_root(test):
    try:
        root = tk.Tk()
    except tk.TclError as ex:
        raise unittest.SkipTest(f'no display: {ex}')
    root.withdraw()
    test.addCleanup(root.destroy)
    return root


class TestNetromList(unittest.TestCase):
    """ (d) frame: the list is filled without a target; an empty search goes back to every node """

    def setUp(self):
        from test_gui_netmap_frames import _Client
        self.root = _tk_root(self)
        self.client = _Client()
        lang = mock.patch('cfg.popt_config.POPT_CFG.get_guiCFG_language', lambda: 1)
        lang.start()
        self.addCleanup(lang.stop)
        from gui.netmap.frames import NetromFrame
        self.f = NetromFrame(self.root, SimpleNamespace(ui_client=self.client))
        self.addCleanup(self.f.destroy)
        self.f.start()
        self.client.answer('net.graph', frozen(GRAPH))

    def calls(self):
        return [self.f.nodes.item(i, 'values')[0] for i in self.f.nodes.get_children('')]

    def test_filled_without_target(self):
        self.assertEqual(sorted(self.calls()), sorted(model.netrom_nodes(self.f.graph)))
        self.assertNotIn('net.nr_route', self.client.names())          # nothing searched by itself
        self.f.target_var.set('JN58')
        self.f.find()
        self.assertEqual(self.calls()[0], 'MD5NOD')
        self.assertEqual(len(self.calls()), len(model.netrom_nodes(self.f.graph)))
        self.f.target_var.set('')
        self.f.find()
        self.assertEqual(self.calls()[0], 'MD4NOD')

    def test_unknown_target_first(self):
        self.f.target_var.set('MD8USR')
        self.f.find()
        self.assertEqual(self.calls()[0], 'MD8USR')
        self.assertEqual(self.client.asked[-1][1]['dest'], 'MD8USR')


class TestAuditFilters(unittest.TestCase):
    """ (c) the audit's port and search are greyed while a network frame is shown """

    def test_greyed_with_a_network_frame(self):
        from gui.route_audit.window import RouteAuditWindow
        root = _tk_root(self)
        win = RouteAuditWindow.__new__(RouteAuditWindow)
        entry, button = ttk.Entry(root), ttk.Button(root)
        frame = mock.Mock()
        win._audit_filters = [button, entry]
        win._net_area, win._net_frames = '', {'net_lagebild': frame}
        win._net_box, win._audit_box = mock.Mock(), mock.Mock()
        win._show_net('net_lagebild')
        self.assertTrue(entry.instate(['disabled']) and button.instate(['disabled']))
        win._show_net('')
        self.assertFalse(entry.instate(['disabled']) or button.instate(['disabled']))


if __name__ == '__main__':
    unittest.main()
