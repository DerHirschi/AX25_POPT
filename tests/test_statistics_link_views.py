"""Statistics window S5 (link run times, SKIZZE_LINK_LAUFZEIT.md) under xvfb against an invented 'routing'
provider in the form agreed with DEV-NetRom (spec statistics_provider.txt section 7): link selection, one line
per link with a min..max band, event marks, histogram and the daily profile of one link."""
import time
import tkinter as tk
import unittest
from types import SimpleNamespace

from core.statistics.hub import StatisticsHub
from core.statistics.provider import StatProvider
from core.statistics.types import (ColumnDef, Entity, Event, MetricDef, PanelDef, Series, SeriesSet, Table,
                                   TableDef, ViewDef)

LINKS = ['MD1AAA', 'MD2BBB', 'MD3CCC', 'MD4DDD', 'MD5EEE', 'MD6FFF', 'MD7GGG']     # invented (B-0041)
CLASSES = ['<0.1s', '<0.2s', '<0.5s', '<1s', '<2s', '<5s', '<10s', '>=10s']


class FakeLinkProvider(StatProvider):
    id = 'routing'
    title_key = 'stat_area_routing'
    order = 40
    public = False

    def __init__(self, clock=time.time):
        self._clock = clock
        self.queries = []
        self.many_events = 0            # > 0: that many extra link_down events of MD1AAA
        self.zero = False               # rtt_timeouts only zeros

    def metrics(self):
        return [MetricDef('rtt_mean', 'stat_m_rtt_mean', 'ms', 'gauge', 'link', resolutions=['hour', 'day']),
                MetricDef('rtt_timeouts', 'stat_m_rtt_timeouts', 'count', 'counter', 'link')]

    def tables(self):
        return [TableDef('rtt_hist', 'stat_t_rtt_hist', [ColumnDef('link', 'stat_c_link', 'text')] +
                         [ColumnDef(f'c{i}', f'stat_c_rtt_c{i}', 'count', cli_label=c) for i, c in enumerate(CLASSES)],
                         entity_type='link', public=False)]

    def views(self):
        return [ViewDef('rtt', 'stat_v_rtt', [
                    PanelDef('timeseries', ['rtt_mean'], {'by_entity': True, 'events': ['link_down', 'rtt_timeout']}),
                    PanelDef('bar', ['rtt_timeouts'])]),
                ViewDef('profile', 'stat_v_profile', [PanelDef('heatmap', ['rtt_mean'], {'single_entity': True})]),
                ViewDef('dist', 'stat_v_dist', [PanelDef('histogram', ['rtt_hist'])]),
                ViewDef('tiles', 'stat_v_tiles', [PanelDef('kpi', ['rtt_timeouts'])])]

    def entities(self, entity_type, start, end):
        return [Entity(c, c) for c in LINKS] if entity_type == 'link' else []      # worst first

    @staticmethod
    def _rtt(idx, ts):
        return 200.0 * (idx + 1) + 50.0 * ((int(ts // 3600) % 24) // 6)           # ms, by hour of day

    def series(self, query):
        self.queries.append(query)
        res = 'hour' if query.resolution in ('minute', 'auto') else query.resolution
        step = 3600.0 if res == 'hour' else 86400.0
        buckets = []
        ts = query.start - query.start % step
        while ts < query.end:
            buckets.append(ts)
            ts += step
        out = []
        for idx, link in enumerate(LINKS):
            if query.entity_ids is not None and link not in query.entity_ids:
                continue
            for mid in query.metric_ids:
                if mid == 'rtt_mean':
                    vals = [self._rtt(idx, b) for b in buckets]
                    out.append(Series(mid, vals, link, vmin=[v * 0.5 for v in vals], vmax=[v * 2 for v in vals]))
                else:
                    out.append(Series(mid, [0.0 if self.zero else float(idx % 2) for _b in buckets], link))
        return SeriesSet(res, buckets, out)

    def table(self, table_id, start, end, entity_ids=None, limit=200):
        if table_id != 'rtt_hist':
            return None
        rows = [[link] + [(idx + c) % 5 for c in range(len(CLASSES))] for idx, link in enumerate(LINKS)
                if entity_ids is None or link in entity_ids]
        return Table('rtt_hist', rows)

    def events(self, start, end, kinds=None):
        mid = (start + end) / 2
        evs = [Event(mid, 'link_down', 'stat_e_link_down', {'link': 'MD1AAA'}, 'MD1AAA', 'alarm'),
               Event(mid + 3600, 'rtt_timeout', 'stat_e_rtt_timeout', {'link': 'MD7GGG'}, 'MD7GGG', 'warn')]
        evs += [Event(start + 600 * (i + 1), 'link_down', 'stat_e_link_down', {}, 'MD1AAA', 'alarm')
                for i in range(self.many_events)]
        return [e for e in evs if kinds is None or e.kind in kinds]


class TestLinkViews(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as ex:
            self.skipTest(f'no display: {ex}')
        self.root.withdraw()
        self.prov = FakeLinkProvider()
        self.hub = StatisticsHub(None, factories=())
        self.hub.register(self.prov)
        core = SimpleNamespace(get_statistics=lambda: self.hub)
        root_win = SimpleNamespace(main_win=self.root, toplevel_manager=SimpleNamespace(),
                                   get_PH_mainGUI=lambda: core)
        from gui.plots.statistic.window import StatWindow
        self.win = StatWindow(root_win)

    def tearDown(self):
        if hasattr(self, 'win'):
            self.win.destroy_win()
            self.hub.stop(timeout=2.0)
            self.root.destroy()

    def pump(self, until, timeout=5.0):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            self.root.update()
            if until():
                return True
            time.sleep(0.02)
        return False

    def open(self, view):
        self.assertTrue(self.win.model.select('routing', view))
        self.assertTrue(self.pump(lambda: self.win._pending == 0 and self.win._entity_list))
        self.assertTrue(self.pump(lambda: self.win._pending == 0))
        return self.win._widgets

    def test_first_five_preselected_lines_band_and_marks(self):
        widgets = self.open('rtt')
        self.assertEqual(self.win.model.entities(), sorted(LINKS[:5]))
        self.assertEqual(sorted(self.win._ent_vars), sorted(LINKS))
        self.assertEqual([e for e, v in self.win._ent_vars.items() if v.get()], LINKS[:5])
        self.assertEqual(self.prov.queries[-1].entity_ids, sorted(LINKS[:5]))
        chart = widgets[0]
        ax = chart.fig.axes[0]
        lines = [ln for ln in ax.get_lines() if ln.get_label() in LINKS]
        self.assertEqual([ln.get_label() for ln in lines], LINKS[:5])            # provider order, labels
        self.assertEqual(len(ax.collections), 0)                                  # 5 lines: no bands
        self.assertEqual([(k, e) for _pos, k, e in chart.marks], [('link_down', 'MD1AAA')])    # MD7GGG not chosen
        bar = widgets[1]
        self.assertTrue(bar.fig.axes[0].patches)

    def test_many_marks_only_triangles(self):
        from gui.plots.statistic.panels import MARKS_WITH_LINES
        self.prov.many_events = MARKS_WITH_LINES + 8
        ax = self.open('rtt')[0].fig.axes[0]
        vlines = [ln for ln in ax.get_lines() if list(ln.get_ydata()) == [0, 1]]
        triangles = [ln for ln in ax.get_lines() if ln.get_marker() == 'v']
        self.assertEqual(vlines, [])
        self.assertGreater(len(triangles), MARKS_WITH_LINES)

    def test_few_marks_with_lines(self):
        ax = self.open('rtt')[0].fig.axes[0]
        self.assertEqual(len([ln for ln in ax.get_lines() if list(ln.get_ydata()) == [0, 1]]), 1)

    def test_only_zeros_axis_from_zero(self):
        self.prov.zero = True
        bar = self.open('rtt')[1]
        self.assertEqual(tuple(bar.fig.axes[0].get_ylim()), (0.0, 1.0))

    def test_x_labels_fit_the_width(self):
        chart = self.open('rtt')[0]
        ax = chart.fig.axes[0]
        chart._place_ticks()                # the layout may change the axes width after the first placing
        labels = [t.get_text() for t in ax.get_xticklabels()]
        self.assertLessEqual(len(labels), chart._max_ticks(ax, labels))
        chart.fig.set_size_inches(2.0, 2.0)
        self.assertLessEqual(chart._max_ticks(ax, ['13.12.26'] * 30), 3)          # 2 inch: a few labels

    def test_kpi_panel_does_not_ask_for_a_selection(self):
        self.assertTrue(self.win.model.select('routing', 'tiles'))
        self.assertIsNone(self.win.model.entity_type())
        self.assertTrue(self.win.model.select('routing', 'rtt'))
        self.assertEqual(self.win.model.entity_type(), 'link')

    def test_toggle_and_all(self):
        self.open('rtt')
        self.win._ent_vars['MD2BBB'].set(False)
        self.win._entities_toggled()
        self.assertEqual(self.win.model.entities(), sorted(['MD1AAA', 'MD3CCC', 'MD4DDD', 'MD5EEE']))
        self.assertTrue(self.pump(lambda: self.win._pending == 0))
        labels = [ln.get_label() for ln in self.win._widgets[0].fig.axes[0].get_lines()]
        self.assertNotIn('MD2BBB', labels)
        for link, var in self.win._ent_vars.items():
            var.set(link in ('MD1AAA', 'MD3CCC'))
        self.win._entities_toggled()
        self.assertTrue(self.pump(lambda: self.win._pending == 0))
        self.assertEqual(len(self.win._widgets[0].fig.axes[0].collections), 2)  # 2 lines: one band each
        for var in self.win._ent_vars.values():
            var.set(True)
        self.win._entities_toggled()                                              # all ticked = all
        self.assertIsNone(self.win.model.entities())
        self.assertTrue(self.pump(lambda: self.win._pending == 0))
        self.assertEqual(len([ln for ln in self.win._widgets[0].fig.axes[0].get_lines()
                              if ln.get_label() in LINKS]), 7)
        self.assertEqual(len(self.win._widgets[0].marks), 2)                      # now MD7GGG's timeout too

    def test_profile_of_one_link_is_a_mean(self):
        widgets = self.open('profile')
        chart = widgets[0]
        self.assertIn('MD1AAA', chart.fig.axes[0].get_title())
        cells = [v for row in chart.matrix for v in row if v is not None]
        self.assertTrue(cells)
        self.assertLessEqual(max(cells), 200.0 + 3 * 50.0)          # MD1AAA alone, averaged, not summed

    def test_histogram_grouped_bars_with_class_labels(self):
        widgets = self.open('dist')
        ax = widgets[0].fig.axes[0]
        self.assertEqual(len(ax.patches), 5 * len(CLASSES))
        self.assertEqual([t.get_text() for t in ax.get_xticklabels()], CLASSES)


if __name__ == '__main__':
    unittest.main()
