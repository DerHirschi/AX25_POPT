""" R77 (TW-P147-8 rest): a new result of a stacked or pie chart with the same shape updates the artists in place
(no fig.clear, no tight_layout); any other change still builds the chart anew. Invented values. """
import tkinter as tk
import unittest
from unittest import mock

from core.statistics.types import Series, SeriesSet, Table
from gui.plots.statistic.panels import ChartPanel

T0 = 1_800_000_000.0
METRICS = {m: {'id': m, 'title_key': m, 'unit': 'count', 'kind': 'counter'} for m in ('a', 'b')}
TABLES = {'t': {'id': 't', 'columns': [{'id': 'name', 'title_key': 'n', 'unit': 'text'},
                                       {'id': 'x', 'title_key': 'x', 'unit': 'count'}]}}


def sset(a=1.0, b=1.0, n=60, shift=0):
    buckets = [T0 + (i + shift) * 60.0 for i in range(n)]
    return SeriesSet('minute', buckets, [Series('a', [a * (1 + i % 5) for i in range(n)], None),
                                         Series('b', [b * 2.0 for _ in range(n)], None)])


def table(*values):
    return Table('t', [[f'MD{i + 1}ABC', v] for i, v in enumerate(values)])


class InPlaceTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            cls.root = tk.Tk()
        except tk.TclError as ex:
            raise unittest.SkipTest(f'no display: {ex}')
        cls.root.withdraw()

    @classmethod
    def tearDownClass(cls):
        cls.root.destroy()

    def setUp(self):
        self.top = tk.Toplevel(self.root)
        self.top.geometry('360x220')
        self.addCleanup(self.top.destroy)

    @staticmethod
    def refresh(p, result, compare=None):
        """ as the window hands in a new answer """
        p.result = result
        p.compare = compare
        p.set_data(keep=True)

    def panel(self, ptype, refs, options=None):
        p = ChartPanel(self.top, {'type': ptype, 'refs': list(refs), 'options': dict(options or {})},
                       METRICS, lambda k: k, on_zoom=lambda s, e: None, tables=TABLES)
        p.pack(fill=tk.BOTH, expand=True)
        self.root.update()
        return p

    def test_stacked_new_values_in_place(self):
        p = self.panel('stacked', ('a', 'b'))
        p.set_data(sset())
        self.assertEqual(p._live[0], 'stacked')
        polys = p._live[4]
        with mock.patch.object(p, 'draw', wraps=p.draw) as draw:
            self.refresh(p, sset(a=1.2))                 # 7 -> 8: same y label width
            self.assertEqual(draw.call_count, 0)
        verts = polys[1].get_paths()[0].vertices
        self.assertAlmostEqual(max(verts[:, 1]), 1.2 * 5 + 2.0)  # top of the stack: a + b
        self.assertAlmostEqual(p.fig.axes[0].get_ylim()[1], (1.2 * 5 + 2.0) * 1.05)
        self.assertIs(p._live[4], polys)

    def test_stacked_moved_buckets_new_labels(self):
        p = self.panel('stacked', ('a', 'b'))
        p.set_data(sset())
        with mock.patch.object(p, 'draw', wraps=p.draw) as draw:
            self.refresh(p, sset(shift=1))
            self.assertEqual(draw.call_count, 0)
        self.assertEqual(p._buckets[0], T0 + 60.0)

    def test_stacked_shape_change_draws_anew(self):
        p = self.panel('stacked', ('a', 'b'))
        p.set_data(sset())
        for label, new in (('a series gone', sset(b=0.0)), ('fewer buckets', sset(n=30)),
                           ('y labels wider', sset(a=100.0))):
            with self.subTest(label):
                p.set_data(sset())
                with mock.patch.object(p, 'draw', wraps=p.draw) as draw:
                    self.refresh(p, new)
                    self.assertEqual(draw.call_count, 1)

    def test_stacked_compare_draws_anew(self):
        p = self.panel('stacked', ('a', 'b'))
        p.set_data(sset())
        with mock.patch.object(p, 'draw', wraps=p.draw) as draw:
            self.refresh(p, sset(a=1.1), compare=sset())
            self.assertEqual(draw.call_count, 1)

    def test_pie_new_values_in_place(self):
        p = self.panel('pie', ('t',))
        p.set_data(table(5, 3, 2))
        wedges, autos = p._live[2], p._live[4]
        with mock.patch.object(p, 'draw', wraps=p.draw) as draw:
            self.refresh(p, table(6, 3, 1))
            self.assertEqual(draw.call_count, 0)
        self.assertAlmostEqual(wedges[0].theta1, 90.0)
        self.assertAlmostEqual(wedges[0].theta2, 90.0 + 360.0 * 0.6)
        self.assertEqual([a.get_text() for a in autos], ['60%', '30%', '10%'])

    def test_pie_same_as_full_draw(self):
        p = self.panel('pie', ('t',))
        p.set_data(table(5, 3, 2))
        self.refresh(p, table(6, 3, 1))             # in place
        got = [(round(w.theta1, 3), round(w.theta2, 3)) for w in p._live[2]]
        txt = [(t.get_text(), tuple(round(c, 3) for c in t.get_position()), t.get_ha()) for t in p._live[3]]
        p.draw()                                    # the full way
        self.assertEqual(got, [(round(w.theta1, 3), round(w.theta2, 3)) for w in p._live[2]])
        self.assertEqual(txt, [(t.get_text(), tuple(round(c, 3) for c in t.get_position()), t.get_ha())
                               for t in p._live[3]])

    def test_pie_order_change_draws_anew(self):
        p = self.panel('pie', ('t',))
        p.set_data(table(5, 3, 2))
        with mock.patch.object(p, 'draw', wraps=p.draw) as draw:
            self.refresh(p, table(1, 3, 2))
            self.assertEqual(draw.call_count, 1)

    def test_without_keep_builds_anew(self):
        p = self.panel('pie', ('t',))
        p.set_data(table(5, 3, 2))
        with mock.patch.object(p, 'draw', wraps=p.draw) as draw:
            p.set_data(table(6, 3, 1))
            self.assertEqual(draw.call_count, 1)

    def test_dispose_forgets(self):
        p = self.panel('pie', ('t',))
        p.set_data(table(5, 3, 2))
        p.dispose()
        self.assertIsNone(p._live)


if __name__ == '__main__':
    unittest.main()
