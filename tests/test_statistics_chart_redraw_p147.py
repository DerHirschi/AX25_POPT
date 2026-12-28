""" TW-P147-8 (R75): ChartPanel.set_data(keep=True) rebuilds the figure only when something it shows changed
(result object, compare, events, entity labels/order, size, theme, title); the picture stays the same. """
import tkinter as tk
import unittest
from unittest import mock

import numpy as np

from core.statistics.types import Event, Series, SeriesSet, Table
from gui.plots.statistic.panels import ChartPanel

T0 = 1_800_000_000.0
METRICS = {'a': {'id': 'a', 'title_key': 'a', 'unit': 'count', 'kind': 'counter'}}
TABLES = {'t': {'id': 't', 'columns': [{'id': 'name', 'title_key': 'n', 'unit': 'text'},
                                       {'id': 'x', 'title_key': 'x', 'unit': 'count'}]}}


def sset(scale=1.0):
    buckets = [T0 + i * 60.0 for i in range(120)]
    return SeriesSet('minute', buckets, [Series('a', [scale * (i % 7) for i in range(120)], e) for e in ('1', '2')])


class RedrawTest(unittest.TestCase):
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

    def tearDown(self):
        self.top.destroy()

    def panel(self, ptype='timeseries', refs=('a',), options=None):
        p = ChartPanel(self.top, {'type': ptype, 'refs': list(refs), 'options': dict(options or {'by_entity': True})},
                       METRICS, lambda k: k, on_zoom=lambda s, e: None, tables=TABLES)
        p.pack(fill=tk.BOTH, expand=True)
        p.entity_labels = {'1': 'Port 1', '2': 'Port 2'}
        self.root.update()
        return p

    def pixels(self, p):
        p.canvas.draw()
        return np.asarray(p.canvas.buffer_rgba()).copy()

    def test_unchanged_skips_and_looks_the_same(self):
        p = self.panel()
        p.set_data(sset())
        self.root.update()
        before = self.pixels(p)
        with mock.patch.object(p, 'draw', wraps=p.draw) as draw:
            p.set_data(keep=True)
            p.set_data(keep=True)
            self.assertEqual(draw.call_count, 0)
        self.assertTrue(np.array_equal(before, self.pixels(p)))
        p.destroy()
        fresh = self.panel()                    # the full way with the same data (same window size): same picture
        fresh.set_data(sset())
        self.root.update()
        self.assertTrue(np.array_equal(before, self.pixels(fresh)))

    def test_every_change_draws(self):
        p = self.panel(options={'by_entity': True, 'events': True})
        p.set_data(sset())
        changes = (
            lambda: setattr(p, 'result', sset(2.0)),                        # a refresh with new values
            lambda: setattr(p, 'compare', sset(0.5)),
            lambda: setattr(p, 'events', [('x', Event(T0 + 600.0, 'link_down', 'k', {}, '1', 'alarm'))]),
            lambda: setattr(p, 'entity_labels', {'1': 'Port 1', '2': 'Port B'}),
            lambda: setattr(p, 'entity_order', ['2']),
            lambda: p.fig.set_size_inches(4.0, 2.0),
            lambda: setattr(p, 'fg', '#123456'),
        )
        for change in changes:
            change()
            with mock.patch.object(p, 'draw', wraps=p.draw) as draw:
                p.set_data(keep=True)
                p.set_data(keep=True)
                self.assertEqual(draw.call_count, 1)

    def test_same_values_new_object_skips(self):
        """ the facade makes a new object with every answer: equal values draw nothing (DEV-GUI review) """
        p = self.panel()
        p.set_data(sset())
        p.result = sset()
        with mock.patch.object(p, 'draw', wraps=p.draw) as draw:
            p.set_data(keep=True)
            self.assertEqual(draw.call_count, 0)

    def test_without_keep_always_draws(self):
        p = self.panel('pie', ('t',), {})
        table = Table('t', [['A', 3], ['B', 4]])
        p.set_data(table)
        with mock.patch.object(p, 'draw', wraps=p.draw) as draw:
            p.set_data(table)
            self.assertEqual(draw.call_count, 1)


if __name__ == '__main__':
    unittest.main()
