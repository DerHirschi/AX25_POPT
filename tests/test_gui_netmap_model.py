"""PRIO 101 Netz-Lagebild (SKIZZE_PRIO101.md, N177), Tk-free building block gui/netmap: the facade answers net.graph,
net.route and livepath.edges (frozen example answers after the core sketch, tests/netmap_examples.py) as the
frames draw them - filters per view, own surroundings first, rings, certainty marks, route paths with connect
hints, and the NET/ROM frame's node proposals and connect chain (by hand, text only)."""
import unittest

from gui.netmap import model, styles
from netmap_examples import FWD_NET, GRAPH, LIVE_EDGES, ROUTE, frozen


class TestParseGraph(unittest.TestCase):
    def setUp(self):
        self.g = model.parse_graph(frozen(GRAPH))

    def test_stations_and_edges(self):
        self.assertEqual(self.g.version, 7)
        self.assertEqual(self.g.own_calls(), ['MD1OWN'])
        self.assertEqual(len(self.g.edges), 9)              # double merged, loop and unknown layer skipped
        self.assertNotIn('MD9ODD', self.g.stations)
        self.assertTrue(self.g.stations['MD7XYZ'].unproven)
        self.assertTrue(self.g.stations['MD2DIG'].approx)
        self.assertFalse(self.g.stations['MD6USR'].has_pos)

    def test_double_edge_strongest_certainty_n_added(self):
        e = [e for e in self.g.edges if e.key == ('MD1OWN', 'MD2DIG', 'ax25')]
        self.assertEqual(len(e), 1)
        self.assertEqual((e[0].cert, e[0].n), ('proven', 42))

    def test_bad_answers_read_as_empty(self):
        for bad in (None, 'x', {}, {'stations': 'x', 'edges': 5}, {'stations': [[None]], 'edges': [['A']]}):
            g = model.parse_graph(bad)
            self.assertEqual((g.stations, g.edges), ({}, []))

    def test_call_normalized_and_bad_position_dropped(self):
        g = model.parse_graph({'stations': [['md1abc-0', '', 'node', 95, 7, 'userdb', None, None]], 'edges': []})
        st = g.stations['MD1ABC']
        self.assertFalse(st.has_pos)

    def test_live_edges(self):
        edges = model.parse_live_edges(frozen(LIVE_EDGES))
        got = [(e.a, e.b, e.layer, e.cert) for e in edges]
        self.assertEqual(got, [('MD1OWN', 'MD2DIG', 'ax25', 'proven'), ('MD2DIG', 'MD3NOD', 'ax25', 'uncertain'),
                               ('MD3NOD', 'MD5NOD', 'netrom_link', 'reported'),
                               ('MD5NOD', 'MD7XYZ', 'onward', 'uncertain')])


class TestView(unittest.TestCase):
    def setUp(self):
        self.g = model.parse_graph(frozen(GRAPH))

    def test_default_layers(self):
        v = model.build_view(self.g)
        layers = {e.layer for e in v.edges}
        self.assertEqual(layers, {'ax25', 'netrom_link', 'onward'})      # netrom_route and bbs off by default
        self.assertEqual(v.rings['MD1OWN'], 0)
        self.assertEqual(v.rings['MD4NOD'], 1)
        self.assertEqual(v.rings['MD5NOD'], 2)
        self.assertEqual(v.without_pos, 2)

    def test_views(self):
        ax = model.build_view(self.g, model.ViewFilter(view='ax25'))
        self.assertEqual({e.layer for e in ax.edges}, {'ax25'})
        nr = model.build_view(self.g, model.ViewFilter(view='netrom', layers=frozenset(styles.LAYERS)))
        self.assertEqual({e.layer for e in nr.edges}, {'netrom_link', 'netrom_route'})

    def test_uncertain_hidden_on_request(self):
        v = model.build_view(self.g, model.ViewFilter(show_uncertain=False))
        self.assertNotIn('MD7XYZ', v.stations)

    def test_port_filter_keeps_edges_without_port(self):
        v = model.build_view(self.g, model.ViewFilter(port=1))
        self.assertEqual(sorted((e.a, e.b) for e in v.edges), [('MD1OWN', 'MD2DIG'), ('MD2DIG', 'MD6USR'),
                                                              ('MD3NOD', 'MD4NOD'), ('MD4NOD', 'MD5NOD')])

    def test_center_and_depth(self):
        v = model.build_view(self.g, model.ViewFilter(center='MD4NOD', depth=1))
        self.assertIn('MD5NOD', v.stations)
        self.assertNotIn('MD2DIG', v.stations)
        self.assertEqual(v.center, 'MD4NOD')

    def test_cut_own_surroundings_first(self):
        v = model.build_view(self.g, model.ViewFilter(max_nodes=3))
        self.assertEqual(list(v.stations), ['MD1OWN', 'MD2DIG', 'MD3NOD'])  # ring 0, then ring 1 newest first
        self.assertEqual(v.cut, 4)
        self.assertTrue(all(e.a in v.stations and e.b in v.stations for e in v.edges))


class TestStyles(unittest.TestCase):
    def test_every_layer_and_cert(self):
        for layer in styles.LAYERS:
            for cert in styles.CERTS:
                st = styles.edge_style(layer, cert, 10)
                self.assertTrue(st.colour)
                self.assertEqual(st.mark, '?' if cert == 'uncertain' else '')
                if cert == 'uncertain':
                    self.assertTrue(st.dash)                # never only by colour
        self.assertTrue(styles.edge_style('netrom_link', 'proven').double)
        self.assertEqual(styles.edge_style('ax25', 'proven').dash, ())
        self.assertNotEqual(styles.edge_style('netrom_link', 'reported').colour,
                            styles.edge_style('netrom_link', 'proven').colour)

    def test_widths_shapes_shades(self):
        self.assertEqual([styles.width_of(n) for n in (1, 5, 50, 'x')], [1, 2, 3, 1])
        self.assertEqual(styles.station_shape('node'), ('square', False))
        self.assertEqual(styles.station_shape('user', True), ('circle', True))
        self.assertEqual([styles.label_shade(a) for a in (10, 7200, 90000, None)], ['full', 'normal', 'grey', 'grey'])


class TestRoute(unittest.TestCase):
    def test_paths(self):
        r = model.parse_route(frozen(ROUTE), 'md7xyz')
        self.assertTrue(r.dest_known)
        self.assertEqual(len(r.paths), 2)
        first = r.paths[0]
        self.assertEqual((first.uncertain, first.calls), (1, ['MD1OWN', 'MD3NOD', 'MD7XYZ']))
        self.assertEqual(model.connect_hint(first), 'C MD3NOD → C MD7XYZ')
        self.assertEqual(model.connect_hint(r.paths[1]), 'C MD6USR via MD2DIG')     # the core's own hint

    def test_ax25_hint_built(self):
        path = model.Path(hops=[model.Hop('MD1OWN', 'MD2DIG', 'ax25', 'proven'),
                                model.Hop('MD2DIG', 'MD6USR', 'ax25', 'proven')])
        self.assertEqual(model.connect_hint(path), 'C MD6USR via MD2DIG')

    def test_bad_answer(self):
        r = model.parse_route(None, 'MD1X')
        self.assertEqual((r.dest, r.dest_known, r.paths), ('MD1X', False, []))


class TestNetromFrame(unittest.TestCase):
    def setUp(self):
        self.g = model.parse_graph(frozen(GRAPH))

    def test_chain_by_hand(self):
        chain = model.netrom_chain(self.g, 'MD1OWN', 'MD5NOD')
        # two hops either way: over MD4NOD directly (quality 90) or MD3NOD->MD4NOD is longer; MD1OWN-MD4NOD wins
        self.assertEqual([(e.a, e.b) for e in chain], [('MD1OWN', 'MD4NOD'), ('MD4NOD', 'MD5NOD')])
        self.assertEqual(model.chain_commands(chain), ['C MD4NOD', 'C MD5NOD'])

    def test_proven_before_reported_at_equal_hops(self):
        g = model.parse_graph({'stations': [['MD1OWN', '', 'own']], 'edges': [
            ['MD1OWN', 'MD2A', 'netrom_link', 'reported', None, 1, -1, 250],
            ['MD1OWN', 'MD2B', 'netrom_link', 'proven', None, 1, -1, 50],
            ['MD2A', 'MD9Z', 'netrom_link', 'proven', None, 1, -1, 250],
            ['MD2B', 'MD9Z', 'netrom_link', 'proven', None, 1, -1, 50]]})
        self.assertEqual(model.chain_commands(model.netrom_chain(g, 'MD1OWN', 'MD9Z')), ['C MD2B', 'C MD9Z'])

    def test_better_quality_at_equal_certainty(self):
        g = model.parse_graph({'stations': [['MD1OWN', '', 'own']], 'edges': [
            ['MD1OWN', 'MD2A', 'netrom_link', 'proven', None, 1, -1, 250],
            ['MD1OWN', 'MD2B', 'netrom_link', 'proven', None, 1, -1, 50],
            ['MD2A', 'MD9Z', 'netrom_link', 'proven', None, 1, -1, 250],
            ['MD2B', 'MD9Z', 'netrom_link', 'proven', None, 1, -1, 50]]})
        self.assertEqual(model.chain_commands(model.netrom_chain(g, 'MD1OWN', 'MD9Z')), ['C MD2A', 'C MD9Z'])

    def test_uncertain_and_logical_not_taken(self):
        self.assertEqual(model.netrom_chain(self.g, 'MD1OWN', 'MD7XYZ'), [])      # onward/uncertain only
        self.assertEqual(model.netrom_chain(self.g, 'MD1OWN', 'MD6USR'), [])      # ax25 only

    def test_nearest_nodes_to_an_area(self):
        point = model.area_point('JN58', self.g)              # Bavaria
        nodes = model.nearest_nodes(self.g, point, 2)
        self.assertEqual(nodes[0][0], 'MD5NOD')
        self.assertEqual(len(nodes), 2)
        self.assertIsNotNone(model.area_point('JN', self.g))
        self.assertEqual(model.area_point('MD3NOD', self.g), (51.9, 8.1))     # a known call
        self.assertIsNone(model.area_point('nonsense!', self.g))
        self.assertEqual(model.nearest_nodes(self.g, None), [])

    def test_field_of_two_letters(self):
        lat, lon = model.area_point('JO')
        self.assertTrue(50 <= lat <= 60 and 0 <= lon <= 20)


class TestFwdNet(unittest.TestCase):
    def test_boxes_and_edges(self):
        net = model.parse_fwd_net(frozen(FWD_NET))
        g = net.graph
        self.assertEqual(g.own_calls(), ['MD1BBS'])
        self.assertEqual(sorted(g.stations), ['MD1BBS', 'MD2BBS', 'MD3BBS', 'MD4BBS'])
        pairs = {e.key: e for e in g.edges}
        both = pairs[('MD1BBS', 'MD2BBS', 'bbs')]
        self.assertEqual((both.n, both.dir, both.cert), (200, 'both', 'proven'))     # both ways merged
        self.assertEqual(pairs[('MD2BBS', 'MD3BBS', 'bbs')].cert, 'reported')
        self.assertEqual(len(g.edges), 3)
        self.assertEqual(g.stations['MD3BBS'].flags, ('passive',))
        self.assertEqual(net.partners['MD2BBS']['bps'], 1200)
        self.assertEqual(net.origins, [('MD4BBS', 'MD2BBS', 3, 2.0)])
        view = model.build_view(g, model.ViewFilter(layers=frozenset(('bbs',))))
        self.assertEqual(view.rings['MD4BBS'], 3)

    def test_bad_answer(self):
        self.assertEqual(model.parse_fwd_net(None).graph.stations, {})
        self.assertEqual(model.parse_fwd_net({'own': 'MD1BBS', 'nodes': 'x', 'edges': [None]}).graph.edges, [])


class TestLayout(unittest.TestCase):
    def test_own_in_the_middle_rings_outward(self):
        from gui.netmap.layout import ring_layout
        view = model.build_view(model.parse_graph(frozen(GRAPH)))
        pos = ring_layout(view, 400, 300)
        self.assertEqual(set(pos), set(view.stations))
        self.assertEqual(pos['MD1OWN'], (200.0, 150.0))

        def dist(call):
            x, y = pos[call]
            return ((x - 200) ** 2 + (y - 150) ** 2) ** 0.5
        self.assertLess(dist('MD2DIG'), dist('MD6USR'))
        self.assertLess(dist('MD4NOD'), dist('MD5NOD'))
        for x, y in pos.values():
            self.assertTrue(0 <= x <= 400 and 0 <= y <= 300)
        self.assertEqual(ring_layout(view, 400, 300), pos)          # deterministic
        self.assertEqual(ring_layout(model.View(), 400, 300), {})


if __name__ == '__main__':
    unittest.main()
