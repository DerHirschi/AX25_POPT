import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""NETX 3.5.1 (KOORDINATION, CORE>GUI-2-11 / GUI-2>CORE-8): the Netz-Lagebild shows what other boxes reported as its
own layer "gemeldet von" - off by default and only asked of the core while it is on; drawn dotted amber; an own edge of
the same pair wins the picture, the report only in its tooltip; the tooltip shows calls and numbers only, short and
printable (by is text from the net). The answer comes from the real core (core/netgraph, layer 'rep') over the wire
form. Counter-check: without the 'reported' loop in model.parse_graph test_own_edge_wins_report_in_tooltip is red.
Calls made up (MD<n>xxx)."""
import os
import tkinter as tk
import unittest
from types import SimpleNamespace
from unittest import mock

from log_assert import assert_no_logs
from gui.netmap import model, styles

NOW = 1_800_000_000


def _edge(a, b, kind='fwd', **kw):
    row = dict(a=a, b=b, kind=kind, hops=2, state='ok', medium='R', ok_pct=90, by='MD3BOX', asof=NOW - 600,
               signed=True, key=f'{a}-{b}')
    row.update(kw)
    return row


class _Store:
    def __init__(self, edges):
        self.edges = edges

    def graph(self, since=None, page=0):
        return {'run': 1, 'nodes': [], 'edges': self.edges, 'next_page': None}


def core_answer(edges, layers=('ax25', 'onward', 'live', 'netrom', 'rep')):
    """ net.graph of the real core with an own AX.25 edge MD1AAA-MD2BBB and the given reports, over the wire """
    from core.netgraph import netgraph_ui_port as ng
    from core.netgraph.model import Graph
    from core.netgraph import sources
    from core.ui_port.wire import dumps, loads
    g = Graph()
    g.add_station('MD1AAA', 'own', typ='own', last=NOW)
    g.add_edge('MD1AAA', 'MD2BBB', 'ax25', 'proven', 'mh', last=NOW)
    with mock.patch('core.netrep.store.get_store', return_value=_Store(edges)):
        sources.add_reported(g, sources.rep_rows())
    with mock.patch('core.ui_port.net_chan.client_rec', return_value=SimpleNamespace(role='admin')), \
            mock.patch.object(ng, '_graph_built', return_value=((g, 'MD1AAA', {'MD1AAA'}, None), NOW)), \
            mock.patch.object(ng, '_version', return_value=1):
        return loads(dumps(ng._net_graph(SimpleNamespace(), 24, list(layers), -1, '', 1, 100, 100, client='c1')))


class TestModel(unittest.TestCase):
    def test_style_and_legend(self):
        self.assertIn('rep', styles.LAYERS)
        self.assertNotIn('rep', styles.DEFAULT_LAYERS)
        self.assertIn(('rep', 'nm_leg_rep'), styles.LEGEND)
        self.assertNotEqual(styles.edge_style('rep', 'reported').dash, styles.edge_style('ax25', 'reported').dash)
        self.assertFalse(model.normalize_filters({})['rep'])

    def test_own_edge_wins_report_in_tooltip(self):
        g = model.parse_graph(core_answer([_edge('MD2BBB', 'MD1AAA'), _edge('MD2BBB', 'MD4CCC', kind='netrom')]))
        layers = {(e.a, e.b, e.layer) for e in g.edges}
        self.assertIn(('MD1AAA', 'MD2BBB', 'ax25'), layers)
        self.assertNotIn(('MD1AAA', 'MD2BBB', 'rep'), layers)
        self.assertIn(('MD2BBB', 'MD4CCC', 'rep'), layers)
        [hidden] = g.reported[('MD1AAA', 'MD2BBB')]
        self.assertFalse(hidden.shown)
        [shown] = g.reported[('MD2BBB', 'MD4CCC')]
        self.assertEqual((shown.by, shown.kind, shown.state, shown.medium, shown.ok_pct, shown.hops, shown.signed),
                         ('MD3BOX', 'netrom', 'ok', 'R', 90, 2, True))

    def test_view_without_rep_hides_it(self):
        g = model.parse_graph(core_answer([_edge('MD2BBB', 'MD4CCC')]))
        off = model.build_view(g, model.ViewFilter(layers=styles.DEFAULT_LAYERS))
        on = model.build_view(g, model.ViewFilter(layers=styles.DEFAULT_LAYERS | {'rep'}))
        self.assertFalse([e for e in off.edges if e.layer == 'rep'])
        self.assertTrue([e for e in on.edges if e.layer == 'rep'])

    def test_bad_rows_and_foreign_text(self):
        rows = [[1], None, ['MD1AAA', 'MD1AAA', 'fwd', 'MD3BOX'],
                ['MD2BBB', 'MD4CCC', 'fwd', 'MD3\x1bBOXXXXXXXXXXXXX', 'x', 'yes', 'evil', '10.0.0.1', 101, -1, 'k',
                 True]]
        g = model.parse_graph({'stations': [], 'edges': [], 'reported': rows})
        [r] = g.reported[('MD2BBB', 'MD4CCC')]
        self.assertTrue(r.by.isprintable() and len(r.by) <= model.REP_TEXT_MAX)
        self.assertEqual((r.asof, r.signed, r.state, r.medium, r.ok_pct, r.hops), (None, False, 'unknown', '', None,
                                                                                   None))

    def test_reported_capped_when_read(self):
        # SECURITY>CORE-178 KANN: at most REP_PER_PAIR_MAX per pair and REP_ROWS_MAX rows of the net are kept
        row = ['MD2BBB', 'MD4CCC', 'fwd', 'MD3BOX', 0, True, 'ok', 'R', 90, 1, 'k', True]
        g = model.parse_graph({'stations': [], 'edges': [], 'reported': [list(row) for _ in range(50)]})
        self.assertEqual(len(g.reported[('MD2BBB', 'MD4CCC')]), model.REP_PER_PAIR_MAX)
        many = [[f'MD{i % 9}A{i:04d}'[:9], 'MD4CCC', 'fwd', 'MD3BOX', 0, True, 'ok', 'R', 90, 1, 'k', True]
                for i in range(model.REP_ROWS_MAX + 200)]
        g = model.parse_graph({'stations': [], 'edges': [], 'reported': many})
        self.assertLessEqual(sum(len(v) for v in g.reported.values()), model.REP_ROWS_MAX)


@unittest.skipUnless(os.environ.get('DISPLAY'), 'needs a display (xvfb-run)')
class TestFrame(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as ex:
            self.skipTest(f'no display: {ex}')
        self.addCleanup(self.root.destroy)
        from gui.netmap.frames import LagebildFrame
        self.frame = LagebildFrame(self.root, None)
        self.frame.pack()

    def test_asked_only_when_on(self):
        self.assertNotIn('rep', self.frame.query_args()['layers'])
        self.frame.rep_var.set(True)
        self.assertIn('rep', self.frame.query_args()['layers'])
        self.assertTrue(self.frame.current_filters()['rep'])

    def test_tooltips(self):
        f = self.frame
        f.rep_var.set(True)
        with assert_no_logs(self, 'PoPT', 'WARNING'):
            f._done(True, '', core_answer([_edge('MD2BBB', 'MD1AAA', by='MD5OTH'), _edge('MD2BBB', 'MD4CCC')]))
            f.redraw()
            self.root.update()
        rep = next(e for e in f.view.edges if e.layer == 'rep')
        tip = f.tip_text('edge', rep)
        self.assertIn('MD3BOX', tip)
        self.assertIn('90 %', tip)
        own = next(e for e in f.view.edges if e.layer == 'ax25')
        self.assertIn('MD5OTH', f.tip_text('edge', own))           # the hidden report: only in the tooltip
        f.rep_var.set(False)
        self.assertNotIn('MD5OTH', f.tip_text('edge', own))


if __name__ == '__main__':
    unittest.main()
