"""Statistics window: every chart type with empty, all-None, all-zero, NaN/inf and odd data must draw without
an exception (user crash 20.12.: stacked chart with only zeros -> stackplot without series raised ValueError
in panels.py), the safety nets in ChartPanel.draw and StatWindow.show_result, and fmt.is_finite."""
import math
import tkinter as tk
import unittest
from types import SimpleNamespace
from tkinter import ttk
from unittest import mock

from core.statistics.types import Event, Kpi, Series, SeriesSet, Table
from gui.plots.statistic import fmt
from gui.plots.statistic.panels import ChartPanel, KpiTiles, TablePanel

T0 = 1_800_000_000.0
NAN, INF = float('nan'), float('inf')
METRICS = {
    'a': {'id': 'a', 'title_key': 'a', 'unit': 'count', 'kind': 'counter'},
    'b': {'id': 'b', 'title_key': 'b', 'unit': 'temperature', 'kind': 'gauge'},
}
TABLES = {'t': {'id': 't', 'columns': [{'id': 'name', 'title_key': 'n', 'unit': 'text'},
                                       {'id': 'x', 'title_key': 'x', 'unit': 'count'},
                                       {'id': 'y', 'title_key': 'y', 'unit': 'count'}]}}

# (type, refs, options)
CHARTS = [
    ('timeseries', ['a'], {}),
    ('timeseries', ['a', 'b'], {}),
    ('timeseries', ['a'], {'by_entity': True, 'events': True}),
    ('stacked', ['a', 'b'], {}),
    ('stacked', ['a'], {}),
    ('bar', ['a'], {}),
    ('bar', ['a', 'b'], {}),
    ('bar', ['a'], {'by_entity': True}),
    ('heatmap', ['a'], {}),
    ('heatmap', ['b'], {}),
    ('profile', ['a'], {}),
    ('profile', ['b'], {}),
]
TABLE_CHARTS = [('pie', ['t'], {}), ('histogram', ['t'], {})]


def series_set(values_a, values_b=None, n=None, entities=(None,)):
    n = len(values_a) if n is None else n
    buckets = [T0 + i * 3600.0 for i in range(n)]
    out = []
    for ent in entities:
        out.append(Series('a', list(values_a), ent))
        out.append(Series('b', list(values_b if values_b is not None else values_a), ent,
                          vmin=list(values_a), vmax=list(values_a)))
    return SeriesSet('hour', buckets, out)


N = 48
SERIES_CASES = {
    'no_buckets': SeriesSet('hour', [], []),
    'no_series': SeriesSet('hour', [T0 + i * 3600.0 for i in range(N)], []),
    'all_none': series_set([None] * N),
    'all_zero': series_set([0.0] * N),                 # the user's crash (stacked)
    'all_nan': series_set([NAN] * N),
    'inf': series_set([INF, -INF] + [1.0] * (N - 2)),
    'mixed': series_set([None, 0.0, NAN, 3.0, -2.0, INF] * (N // 6)),
    'zero_and_none': series_set([0.0, None] * (N // 2), [None] * N),
    'short_values': series_set([1.0, 2.0], n=N),       # fewer values than buckets
    'one_bucket': series_set([5.0]),
    'by_entity_zero': series_set([0.0] * N, entities=('1', '2')),
    'by_entity_nan': series_set([NAN, None, 2.0] * (N // 3), entities=('1', '2')),
    'text_values': series_set(['x', True] * (N // 2)),
}
COMPARE_CASES = ('all_zero', 'mixed', 'by_entity_nan')     # with a comparison period as well
TABLE_CASES = {
    'empty': Table('t', []),
    'zeros': Table('t', [['p', 0, 0], ['q', 0, 0]]),
    'nan': Table('t', [['p', NAN, NAN], ['q', INF, 1]]),
    'negative': Table('t', [['p', -5, 2], ['q', 3, -1]]),
    'short_rows': Table('t', [['p'], ['q', 2]]),
    'text': Table('t', [['p', 'x', None], ['q', None, 'y']]),
    'ok': Table('t', [['p', 3, 1], ['q', 2, 4]]),
}


class _Base(unittest.TestCase):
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
        self.top.geometry('320x200')

    def tearDown(self):
        self.top.destroy()

    def panel(self, ptype, refs, options):
        p = ChartPanel(self.top, {'type': ptype, 'refs': refs, 'options': dict(options)}, METRICS, lambda k: k,
                       on_zoom=lambda s, e: None, tables=TABLES)
        p.pack(fill=tk.BOTH, expand=True)
        p.entity_labels = {'1': 'Port 1', '2': 'Port 2'}
        p.events = [('x', Event(T0 + 7200.0, 'link_down', 'k', {}, '1', 'alarm'))]
        return p


class TestIsFinite(unittest.TestCase):
    def test_values(self):
        for v in (0, 1, -2.5, 1e300):
            self.assertTrue(fmt.is_finite(v), v)
        for v in (None, NAN, INF, -INF, True, False, 'x', '1', [1]):
            self.assertFalse(fmt.is_finite(v), v)
        self.assertIsNone(fmt.to_display(NAN, 'count'))
        self.assertIsNone(fmt.to_display(INF, 'temperature'))
        self.assertEqual(fmt.to_display(0, 'count'), 0)


class TestTotalsBar(_Base):
    def test_period_totals_of_counts_have_whole_ticks(self):       # security 'bans, unbans, alerts' (PRIO 15)
        panel = self.panel('bar', ['a', 'b'], {})
        panel.set_data(series_set([1.0, 0.0, 1.0], [0.0, 0.0, 1.0]), None)
        self.root.update_idletasks()
        panel.canvas.draw()
        ticks = panel.fig.axes[0].get_yticks()
        self.assertTrue(all(float(t).is_integer() for t in ticks), list(ticks))
        panel.destroy()

    def test_period_totals_all_zero(self):
        panel = self.panel('bar', ['a', 'b'], {})
        panel.set_data(series_set([0.0, 0.0]), None)
        self.root.update_idletasks()
        panel.canvas.draw()
        self.assertEqual(panel.fig.axes[0].get_ylim(), (0.0, 1.0))
        panel.destroy()


class TestEveryChartWithOddData(_Base):
    def test_time_charts(self):
        for ptype, refs, options in CHARTS:
            for case, result in SERIES_CASES.items():
                compares = (None, SERIES_CASES['all_zero'], SERIES_CASES['all_nan']) if case in COMPARE_CASES else (None,)
                for compare in compares:
                    with self.subTest(ptype=ptype, refs=refs, options=options, case=case,
                                      compare=compare is not None):
                        panel = self.panel(ptype, refs, options)
                        with mock.patch('gui.plots.statistic.panels.logger') as log:
                            panel.set_data(result, compare)
                            self.root.update_idletasks()
                            panel.canvas.draw()                 # the real drawing, not only draw_idle
                        log.warning.assert_not_called()         # handled, not caught by the safety net
                        panel.destroy()

    def test_table_charts(self):
        for ptype, refs, options in TABLE_CHARTS:
            for case, table in TABLE_CASES.items():
                with self.subTest(ptype=ptype, case=case):
                    panel = self.panel(ptype, refs, options)
                    with mock.patch('gui.plots.statistic.panels.logger') as log:
                        panel.set_data(table)
                        panel.canvas.draw()
                    log.warning.assert_not_called()
                    panel.destroy()

    def test_all_zero_stacked_draws_a_zero_line(self):
        panel = self.panel('stacked', ['a', 'b'], {})
        panel.set_data(SERIES_CASES['all_zero'])
        ax = panel.fig.axes[0]
        self.assertEqual(len(ax.lines), 1)
        self.assertEqual(ax.get_ylim(), (0.0, 1.0))
        self.assertFalse(ax.collections)                       # no stack areas

    def test_pie_ignores_non_positive_and_nan(self):
        panel = self.panel('pie', ['t'], {})
        panel.set_data(Table('t', [['p', NAN, 0], ['q', 3, 0], ['r', -1, 0], ['s', 0, 0]]))
        wedges = [p for p in panel.fig.axes[0].patches]
        self.assertEqual(len(wedges), 1)                       # only q

    def test_safety_net(self):
        panel = self.panel('timeseries', ['a'], {})
        with mock.patch.object(ChartPanel, '_draw_time', side_effect=ValueError('boom')), \
                mock.patch('gui.plots.statistic.panels.logger') as log:
            panel.set_data(SERIES_CASES['mixed'])
        log.warning.assert_called_once()
        ax = panel.fig.axes[0]
        self.assertEqual([t.get_text() for t in ax.texts], ['stat_win_no_data'])
        panel.canvas.draw()


class TestTablesAndTilesWithOddData(_Base):
    def test_table_panel(self):
        tdef = {'id': 't', 'columns': [{'id': 'n', 'title_key': 'n', 'unit': 'text'},
                                       {'id': 'x', 'title_key': 'x', 'unit': 'count'},
                                       {'id': 'y', 'title_key': 'y', 'unit': 'ms'},
                                       {'id': 'k', 'title_key': 'k', 'unit': 'key'}]}
        panel = TablePanel(self.top, tdef, lambda k: k)
        panel.pack()
        panel.set_data(Table('t', [['p', NAN, INF, None], ['q', None, 'x', 'stat_x'], ['r'], []],
                             total=['Total', NAN, None, '']))
        panel.set_data(None)
        panel.set_data(Table('t', []))

    def test_kpi_tiles(self):
        tiles = KpiTiles(self.top, lambda k: k)
        tiles.pack()
        kpis = [('p', Kpi('a', 'a', NAN, 'count')), ('p', Kpi('b', 'b', INF, 'ms')),
                ('p', Kpi('c', 'c', None, 'percent')), ('p', Kpi('d', 'd', 0.0, 'bytes'))]
        tiles.set_data(kpis, compare=[('p', Kpi('a', 'a', 0.0, 'count')), ('p', Kpi('d', 'd', NAN, 'bytes'))])
        tiles.set_data([], None)


class TestShowResultSafetyNet(unittest.TestCase):
    def test_exception_in_a_panel_is_logged(self):
        from gui.plots.statistic import window
        fake = SimpleNamespace(_show_result=mock.Mock(side_effect=ValueError('boom')))
        req = SimpleNamespace(kind='series', panel=3)
        with mock.patch.object(window, 'logger') as log:
            window.StatWindow.show_result(fake, req, None)
        log.warning.assert_called_once()
        self.assertIn('panel 3', log.warning.call_args[0][0])


if __name__ == '__main__':
    unittest.main()
