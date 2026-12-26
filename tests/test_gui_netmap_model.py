"""PRIO 101 Netz-Lagebild (NETZ_LAGEBILD.md, N177), Tk-free building block gui/netmap: the facade answers - DEV-Core's
frozen fixtures (net.graph, net.route, net.nr_route) and tests/netmap_examples.py - as the frames draw them:
layers netrom / live mapped by their kind, filters per view, NET/ROM off by default, own surroundings first, rings,
certainty marks, AX.25 ways with the core's connect text, chains of hand connects, nodes toward an area, the BBS
forward network. Every reader takes broken answers without raising."""
import unittest

from gui.netmap import model, styles
from netmap_examples import FWD_NET, GRAPH, fixture, frozen


class TestCoreFixtures(unittest.TestCase):
    def test_graph_default(self):
        g = model.parse_graph(fixture('net_graph_default'))
        self.assertEqual(g.own_calls(), ['MD1NOD'])
        self.assertFalse(any(e.layer in model.NETROM_KINDS for e in g.edges))
        self.assertTrue([e for e in g.edges if e.live])
        self.assertTrue(all(e.layer in styles.LAYERS for e in g.edges))

    def test_graph_with_netrom(self):
        g = model.parse_graph(fixture('net_graph_with_netrom'))
        kinds = {(e.a, e.b): e.layer for e in g.edges if not e.live}
        self.assertEqual(kinds[('MD1NOD', 'MD2NBA')], 'netrom_link')
        self.assertEqual(kinds[('MD2NBA', 'MD4DST')], 'netrom_route')
        live = [e for e in g.edges if e.live]
        self.assertEqual([(e.layer, e.kind) for e in live], [('ax25', 'dest')])
        self.assertTrue(g.stations['MD8USR'].unproven)              # flag '?' (spec 3.3)
        self.assertTrue(g.stations['MD9DIG'].approx)                # pos_src locator
        self.assertEqual(g.truncated, 0)
        default = model.build_view(g)                              # NET/ROM off by default (spec 1.4)
        self.assertFalse(any(e.layer in model.NETROM_KINDS for e in default.edges))
        nr = model.build_view(g, model.ViewFilter(view='netrom'))
        self.assertEqual({e.layer for e in nr.edges}, {'netrom_link', 'netrom_route'})

    def test_route_found(self):
        r = model.parse_route(fixture('net_route_ax25'))
        self.assertEqual((r.dest, r.dest_known, len(r.paths)), ('MD7USR', True, 1))
        p = r.paths[0]
        self.assertEqual((p.connect, p.mode, p.port, p.calls), ('C MD7USR via MD9DIG', 'short', 1,
                                                                ['MD1NOD', 'MD9DIG', 'MD7USR']))
        self.assertEqual([h.cert for h in p.hops], ['proven', 'reported'])
        self.assertEqual(model.connect_hint(p), 'C MD7USR via MD9DIG')

    def test_route_not_found(self):
        r = model.parse_route(fixture('net_route_not_found'))
        self.assertEqual((r.paths, r.nearest, r.nearest_reason), ([], 'MD1NOD', 'no_route'))

    def test_nr_chain(self):
        r = model.parse_nr_route(fixture('net_nr_route_chain'))
        self.assertEqual((r.resolved, r.dest_kind, r.nrr_node, r.nrr_possible),
                         ('MD7USR', 'station', 'MD7USR', False))
        chain = r.chains[0]
        self.assertEqual(chain.steps, ['C MD2NBA', 'C MD4DST', 'C MD7USR'])
        self.assertEqual([lk.cert for lk in chain.links], ['proven', 'reported', 'proven'])
        self.assertEqual(chain.links[0].reason, 'nr_link_up')
        self.assertEqual(chain.links[0].args, {'port': 2, 'quality': 20})
        self.assertEqual(chain.links[1].alias, 'DST4')
        self.assertFalse(chain.uncertain)

    def test_nr_ambiguous_and_not_found(self):
        amb = model.parse_nr_route(fixture('net_nr_route_ambiguous'))
        self.assertEqual((amb.ambiguous, amb.chains, amb.dest), (['MD5DST', 'MD6DST'], [], 'DST'))
        nf = model.parse_nr_route(fixture('net_nr_route_not_found'))
        self.assertEqual((nf.chains, nf.nearest, nf.nearest_reason), ([], '', 'not_in_table'))


class TestParseGraph(unittest.TestCase):
    def setUp(self):
        self.g = model.parse_graph(frozen(GRAPH))

    def test_stations_and_edges(self):
        self.assertEqual(self.g.version, 7)
        self.assertEqual(self.g.truncated, 2)                       # {stations, edges} summed
        self.assertEqual(len(self.g.edges), 10)                     # double merged, loop and unknown layer skipped
        self.assertNotIn('MD9ODD', self.g.stations)
        self.assertTrue(self.g.stations['MD7XYZ'].unproven)
        self.assertFalse(self.g.stations['MD6USR'].has_pos)

    def test_double_edge_strongest_certainty_n_added(self):
        e = [e for e in self.g.edges if e.key == ('MD1OWN', 'MD2DIG', 'ax25', False)]
        self.assertEqual(len(e), 1)
        self.assertEqual((e[0].cert, e[0].n), ('proven', 42))

    def test_live_edge_drawn_once_with_its_source_edge(self):
        v = model.build_view(self.g)
        pairs = [(e.a, e.b) for e in v.edges if e.layer == 'ax25']
        self.assertEqual(pairs.count(('MD1OWN', 'MD2DIG')), 1)

    def test_bad_answers_read_as_empty(self):
        for bad in (None, 'x', {}, {'stations': 'x', 'edges': 5}, {'stations': [[None]], 'edges': [['A']]},
                    {'truncated': 'x'}):
            g = model.parse_graph(bad)
            self.assertEqual((g.stations, g.edges), ({}, []))

    def test_call_normalized_and_bad_position_dropped(self):
        g = model.parse_graph({'stations': [['md1abc-0', '', 'node', 95, 7, 'userdb', None, None]], 'edges': []})
        self.assertFalse(g.stations['MD1ABC'].has_pos)


class TestView(unittest.TestCase):
    def setUp(self):
        self.g = model.parse_graph(frozen(GRAPH))
        self.with_nr = frozenset(styles.DEFAULT_LAYERS | set(model.NETROM_KINDS))

    def test_default_layers(self):
        v = model.build_view(self.g)
        self.assertEqual({e.layer for e in v.edges}, {'ax25', 'onward'})
        self.assertEqual(v.rings['MD1OWN'], 0)
        self.assertEqual(v.rings['MD3NOD'], 1)                      # over the live node_ax25 edge
        self.assertNotIn('MD5NOD', v.stations)                      # only over NET/ROM
        self.assertEqual(v.without_pos, 2)

    def test_netrom_for_comparison(self):
        v = model.build_view(self.g, model.ViewFilter(layers=self.with_nr))
        self.assertEqual(v.rings['MD5NOD'], 2)

    def test_views(self):
        ax = model.build_view(self.g, model.ViewFilter(view='ax25'))
        self.assertEqual({e.layer for e in ax.edges}, {'ax25'})
        live = model.build_view(self.g, model.ViewFilter(view='live'))
        self.assertTrue(live.edges and all(e.live for e in live.edges))

    def test_uncertain_hidden_on_request(self):
        v = model.build_view(self.g, model.ViewFilter(show_uncertain=False))
        self.assertNotIn('MD7XYZ', v.stations)

    def test_port_filter_keeps_edges_without_port(self):
        v = model.build_view(self.g, model.ViewFilter(port=1, layers=self.with_nr))
        self.assertEqual(sorted((e.a, e.b) for e in v.edges), [('MD1OWN', 'MD2DIG'), ('MD2DIG', 'MD6USR'),
                                                              ('MD3NOD', 'MD4NOD'), ('MD4NOD', 'MD5NOD')])

    def test_center_and_depth(self):
        v = model.build_view(self.g, model.ViewFilter(center='MD4NOD', depth=1, layers=self.with_nr))
        self.assertIn('MD5NOD', v.stations)
        self.assertNotIn('MD2DIG', v.stations)
        self.assertEqual(v.center, 'MD4NOD')

    def test_cut_own_surroundings_first(self):
        v = model.build_view(self.g, model.ViewFilter(max_nodes=3))
        self.assertEqual(list(v.stations), ['MD1OWN', 'MD2DIG', 'MD3NOD'])  # ring 0, then ring 1 newest first
        self.assertEqual(v.cut, 2)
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


class TestRouteFallbacks(unittest.TestCase):
    def test_no_connect_text_gives_the_calls(self):
        path = model.Path(hops=[model.Hop('MD1OWN', 'MD2DIG', 'proven'), model.Hop('MD2DIG', 'MD6USR', 'proven')])
        self.assertEqual(model.connect_hint(path), 'MD1OWN > MD2DIG > MD6USR')

    def test_bad_answers(self):
        r = model.parse_route(None, 'MD1X')
        self.assertEqual((r.dest, r.dest_known, r.paths), ('MD1X', False, []))
        self.assertEqual(model.parse_route({'paths': [{'hops': []}, 'x'], 'nearest': 'md2a'}).nearest, 'MD2A')
        nr = model.parse_nr_route({'chains': [{'links': [{'to': ''}, 'x', {'to': 'md2nba', 'cert': 'odd'}]}]})
        self.assertEqual([(lk.to, lk.cert, lk.connect) for lk in nr.chains[0].links],
                         [('MD2NBA', 'uncertain', 'C MD2NBA')])
        self.assertTrue(nr.chains[0].uncertain)
        self.assertEqual(model.parse_nr_route('x', 'NBA').dest, 'NBA')


class TestArea(unittest.TestCase):
    def setUp(self):
        self.g = model.parse_graph(frozen(GRAPH))

    def test_nearest_nodes_to_an_area(self):
        point = model.area_point('JN58', self.g)              # Bavaria
        nodes = model.nearest_nodes(self.g, point, 2)
        self.assertEqual([n[0] for n in nodes], ['MD5NOD', 'MD3NOD'])     # MD3NOD ~430 km, MD4NOD ~440 km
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
        pairs = {e.key[:3]: e for e in g.edges}
        both = pairs[('MD1BBS', 'MD2BBS', 'bbs')]
        self.assertEqual((both.n, both.dir, both.cert), (200, 'both', 'proven'))     # both ways merged
        one = pairs[('MD2BBS', 'MD3BBS', 'bbs')]
        self.assertEqual((one.cert, one.dir, one.a), ('reported', 'ab', 'MD2BBS'))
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
        layers = frozenset(styles.DEFAULT_LAYERS | set(model.NETROM_KINDS))
        view = model.build_view(model.parse_graph(frozen(GRAPH)), model.ViewFilter(layers=layers))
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
