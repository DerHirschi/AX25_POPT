import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""PRIO 101 (N177, KOORDINATION 26.12.): gui/netmap against the real netgraph core (core/netgraph, DEV-Core), not
only against the frozen example answers - the answers of net.graph, net.route and net.nr_route on the made-up core
of test_netgraph_facade_r70 go over the wire form (dumps/loads) into model.parse_* and the frames:
  * the graph: every station and layer of the made-up core, the views ax25 / netrom keep their layers apart;
  * net.route: two proven hops over the digi, the connect line of the core shown as is;
  * net.nr_route: the chain of hand connects, the alias resolved, the NRR check possible;
  * an unknown call: no path, the nearest station and its reason;
  * the Lagebild and NET/ROM frames show these answers without a warning.
Skipped while the core is not in the tree (feature/core-r70-netgraph). Calls made up (MD<n>xxx)."""
import importlib.util
import os
import tkinter as tk
import unittest
from unittest import mock

from log_assert import assert_no_logs
from gui.netmap import model
from tests.display_ok import display_ok

HAVE_CORE = importlib.util.find_spec('core.netgraph') is not None and \
    importlib.util.find_spec('core.netgraph.netgraph_ui_port') is not None
ALL_LAYERS = ['ax25', 'onward', 'live', 'netrom']


@unittest.skipUnless(HAVE_CORE, 'needs core/netgraph (feature/core-r70-netgraph)')
class _CoreBase(unittest.TestCase):
    def setUp(self):
        import test_netgraph_facade_r70 as facade
        from core.netgraph import netgraph_ui_port as ng
        from core.ui_port.wire import dumps, loads
        self.ng = ng
        self.wire = lambda value: loads(dumps(value))
        ng.cache_clear()
        self.addCleanup(ng.cache_clear)
        for target, kw in (('cfg.popt_config.POPT_CFG.get_stat_CFG_keys', {'return_value': ['MD1NOD']}),
                           ('core.netgraph.sources.add_positions', {})):
            p = mock.patch(target, **kw)
            p.start()
            self.addCleanup(p.stop)
        self.core = facade.fake_core()

    def graph(self):
        return self.wire(self.ng._net_graph(self.core, 24, ALL_LAYERS, -1, '', 1, 1500, 4000))

    def route(self, dest):
        return self.wire(self.ng._net_route(self.core, dest, 'all', 24, 12))

    def nr_route(self, dest):
        return self.wire(self.ng._net_nr_route(self.core, dest, 'all', 24, 8))


class TestModelOnTheCore(_CoreBase):
    def test_graph(self):
        g = model.parse_graph(self.graph())
        self.assertEqual(g.own_calls(), ['MD1NOD'])
        self.assertEqual(sorted(g.stations), ['MD1NOD', 'MD2NBA', 'MD3NBB', 'MD4DST', 'MD7USR', 'MD8USR', 'MD9DIG'])
        edges = {(e.a, e.b, e.layer): e.cert for e in g.edges}
        self.assertEqual(edges[('MD7USR', 'MD9DIG', 'ax25')], 'proven')
        self.assertEqual(edges[('MD1NOD', 'MD2NBA', 'netrom_link')], 'proven')
        self.assertEqual(edges[('MD2NBA', 'MD4DST', 'netrom_route')], 'reported')
        self.assertEqual(edges[('MD8USR', 'MD9DIG', 'onward')], 'uncertain')

    def test_views_keep_the_layers_apart(self):
        g = model.parse_graph(self.graph())
        layers = frozenset({'ax25', 'onward', 'netrom_link', 'netrom_route'})
        view = lambda name: model.build_view(g, model.ViewFilter(view=name, layers=layers, show_uncertain=True))
        self.assertEqual(sorted(view('ax25').stations), ['MD1NOD', 'MD2NBA', 'MD7USR', 'MD9DIG'])
        self.assertEqual({e.layer for e in view('ax25').edges}, {'ax25'})
        self.assertEqual(sorted(view('netrom').stations), ['MD1NOD', 'MD2NBA', 'MD3NBB', 'MD4DST'])
        self.assertEqual({e.layer for e in view('netrom').edges}, {'netrom_link', 'netrom_route'})
        self.assertEqual(len(view('all').stations), 7)
        # counter-check: the default layers (spec 1.4) leave NET/ROM out of the whole picture
        plain = model.build_view(g, model.ViewFilter(view='all', show_uncertain=True))
        self.assertFalse({e.layer for e in plain.edges} & set(model.NETROM_KINDS))

    def test_route(self):
        r = model.parse_route(self.route('MD7USR'), 'MD7USR')
        self.assertTrue(r.dest_known)
        path = r.paths[0]
        self.assertEqual([(h.a, h.b, h.cert) for h in path.hops],
                         [('MD1NOD', 'MD9DIG', 'proven'), ('MD9DIG', 'MD7USR', 'proven')])
        self.assertEqual(model.connect_hint(path), 'C MD7USR via MD9DIG')

    def test_unknown_call(self):
        r = model.parse_route(self.route('MD0XXX'), 'MD0XXX')
        self.assertEqual((r.dest_known, r.paths, r.nearest, r.nearest_reason), (False, [], 'MD1NOD', 'no_route'))

    def test_nr_route_by_call_and_by_alias(self):
        for dest in ('MD4DST', 'DST4'):
            with self.subTest(dest=dest):
                r = model.parse_nr_route(self.nr_route(dest), dest)
                self.assertEqual((r.resolved, r.dest_kind, r.nrr_node, r.nrr_possible),
                                 ('MD4DST', 'node', 'MD4DST', True))
                self.assertEqual(r.chains[0].steps, ['C MD2NBA', 'C MD4DST'])
                self.assertEqual([(ln.to, ln.alias, ln.cert) for ln in r.chains[0].links],
                                 [('MD2NBA', 'NBA', 'proven'), ('MD4DST', 'DST4', 'proven')])


@unittest.skipUnless(display_ok(), 'needs a display (xvfb-run)')
class TestFramesOnTheCore(_CoreBase):
    def setUp(self):
        super().setUp()
        try:
            self.root = tk.Tk()
        except tk.TclError as ex:
            self.skipTest(f'no display: {ex}')
        self.addCleanup(self.root.destroy)

    def test_lagebild_and_route(self):
        from gui.netmap.frames import LagebildFrame
        frame = LagebildFrame(self.root, None)
        frame.pack()
        with assert_no_logs(self, 'PoPT', 'WARNING'):
            frame._done(True, '', self.graph())
            frame.view_var.set('ax25')
            frame.redraw()
            frame.show_route(model.parse_route(self.route('MD7USR'), 'MD7USR'))
            self.root.update()
        self.assertEqual(sorted(frame.view.stations), ['MD1NOD', 'MD2NBA', 'MD7USR', 'MD9DIG'])
        self.assertIn('C MD7USR via MD9DIG', frame.route_lbl.cget('text'))
        self.assertTrue(frame.schema.canvas.find_withtag('edge_marked'))

    def test_netrom_chain(self):
        from gui.netmap.frames import NetromFrame
        frame = NetromFrame(self.root, None)
        frame.pack()
        with assert_no_logs(self, 'PoPT', 'WARNING'):
            frame._done(True, '', self.graph())
            frame.show_result(model.parse_nr_route(self.nr_route('DST4'), 'DST4'))
            self.root.update()
        self.assertEqual(frame.chain_text(), 'C MD2NBA\nC MD4DST')


if __name__ == '__main__':
    unittest.main()
