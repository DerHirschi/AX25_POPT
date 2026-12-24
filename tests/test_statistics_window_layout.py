"""Statistics window layout for views with many panels (found on the security views, PRIO 15): the panel area
scrolls instead of squeezing the charts, one colour per entity in every chart, whole numbers on count axes,
the title clear of the event marks, the heatmap colour bar says what it counts."""
import time
import tkinter as tk
import unittest
from types import SimpleNamespace

from core.statistics.hub import StatisticsHub
from core.statistics.types import PanelDef, ViewDef
from test_statistics_link_views import LINKS, FakeLinkProvider
from stats_facade_fake import stats_facade


class ManyPanelsProvider(FakeLinkProvider):
    def views(self):
        return super().views() + [
            ViewDef('many', 'stat_v_many', [
                PanelDef('timeseries', ['rtt_mean'], {'by_entity': True, 'events': ['link_down']}),
                PanelDef('timeseries', ['rtt_timeouts'], {'by_entity': True}),
                PanelDef('bar', ['rtt_timeouts']),
                PanelDef('timeseries', ['rtt_mean', 'rtt_timeouts'], {'by_entity': True}),
                PanelDef('histogram', ['rtt_hist']),
                PanelDef('table', ['rtt_hist']),
                PanelDef('table', ['rtt_hist'])]),
            ViewDef('stackbar', 'stat_v_stackbar', [
                PanelDef('timeseries', ['rtt_timeouts'], {'by_entity': True}),
                PanelDef('bar', ['rtt_timeouts'], {'by_entity': True})])]


class TestWindowLayout(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as ex:
            self.skipTest(f'no display: {ex}')
        self.root.withdraw()
        self.prov = ManyPanelsProvider()
        self.hub = StatisticsHub(None, factories=())
        self.hub.register(self.prov)
        core = SimpleNamespace(get_statistics=lambda: self.hub)
        root_win = SimpleNamespace(main_win=self.root, toplevel_manager=SimpleNamespace(),
                                   get_PH_mainGUI=lambda: core,
                                   get_ui_client=lambda: stats_facade(core))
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

    def open(self, view, geometry):
        self.win.geometry(geometry)
        self.assertTrue(self.win.model.select('routing', view))
        self.assertTrue(self.pump(lambda: self.win._pending == 0 and self.win._entity_list))
        self.assertTrue(self.pump(lambda: self.win._pending == 0))
        self.root.update()
        return self.win._widgets

    def test_small_window_scrolls_charts_keep_their_height(self):
        widgets = self.open('many', '1000x600+0+0')
        area = self.win._scroll
        self.assertTrue(area.needs_scroll())
        self.assertTrue(area.bar.winfo_ismapped())
        chart = widgets[0]
        self.assertGreaterEqual(chart.winfo_height(), chart.canvas.get_tk_widget().winfo_reqheight() - 2)
        first = area.canvas.yview()[0]
        area._scrolled(SimpleNamespace(num=5, delta=0, widget=chart.canvas.get_tk_widget()))
        self.root.update()
        self.assertGreater(area.canvas.yview()[0], first)                 # wheel over a chart scrolls the area
        self.assertIn(area._tag, chart.canvas.get_tk_widget().bindtags())
        tree = widgets[5].tree.tree
        self.assertNotIn(area._tag, tree.bindtags())                       # tables scroll themselves

    def test_overview_fits_without_scrolling(self):
        # GUI rule B-0400: the main frame does not scroll at 1280x720 / 1536x810, also with many KPI tiles
        from core.statistics.types import Kpi
        kpis = [('routing', Kpi(f'k{n}', 'stat_k_frames', float(n), 'count')) for n in range(30)]
        for geometry, cols_min in (('1280x720+0+0', 6), ('1536x810+0+0', 7)):
            self.win.geometry(geometry)
            self.assertTrue(self.pump(lambda: self.win._pending == 0))
            self.win._tiles.set_data(kpis, None, {'routing': 'Routing'})
            self.root.update()
            body = self.win.body                # the overview has no scroll area: nothing may be cut off
            with self.subTest(geometry=geometry):
                self.assertGreaterEqual(self.win._tiles.cols, cols_min)
                self.assertLessEqual(body.winfo_reqheight(), body.winfo_height())

    def test_earlier_later_buttons_have_tooltips(self):
        # gap audit R42 K: the symbol buttons had neither text nor tooltip
        tr = self.win._getTabStr
        self.assertEqual(self.win._earlier_btn.cget('text'), '◀')
        self.assertEqual(self.win._earlier_tip.text, tr('stat_win_earlier'))
        self.assertEqual(self.win._later_tip.text, tr('stat_win_later'))
        self.assertNotEqual(tr('stat_win_earlier'), tr('stat_win_later'))

    def test_long_kpi_title_does_not_widen_the_window(self):
        # R39 smoke (DEV-APRS): one KPI title wider than a tile pushed every column (uniform) out on the right
        from core.statistics.types import Kpi
        kpis = [('routing', Kpi(f'k{n}', 'stat_k_frames', float(n), 'count')) for n in range(30)]
        kpis[11] = ('routing', Kpi('long', 'A very long KPI title of a new area that is much wider than a tile',
                                   123456.0, 'count'))
        for geometry in ('1280x720+0+0', '1536x810+0+0'):
            self.win.geometry(geometry)
            self.assertTrue(self.pump(lambda: self.win._pending == 0))
            self.win._tiles.set_data(kpis, None, {'routing': 'Routing'})
            self.root.update()
            body = self.win.body
            with self.subTest(geometry=geometry):
                self.assertLessEqual(self.win._tiles.winfo_reqwidth(), body.winfo_width())
                self.assertLessEqual(body.winfo_reqheight(), body.winfo_height())

    def test_big_window_no_bar_panels_fill_it(self):
        self.open('rtt', '1100x900+0+0')
        area = self.win._scroll
        self.assertFalse(area.needs_scroll())
        self.assertFalse(area.bar.winfo_ismapped())
        self.assertGreaterEqual(area.inner.winfo_height(), area.canvas.winfo_height() - 2)

    def test_one_colour_per_entity_in_every_chart(self):
        widgets = self.open('many', '1000x600+0+0')

        def colours(chart):
            return {ln.get_label().split()[0]: ln.get_color() for ln in chart.fig.axes[0].get_lines()
                    if ln.get_label().split() and ln.get_label().split()[0] in LINKS}
        first, second = colours(widgets[0]), colours(widgets[1])
        self.assertTrue(first)
        self.assertEqual(first, {k: v for k, v in second.items() if k in first})
        self.win._apply_entities([link for link in self.win._selected_entities() if link != LINKS[0]])
        # dropped the first: colours stay
        self.assertTrue(self.pump(lambda: self.win._pending == 0))
        after = colours(self.win._widgets[0])
        self.assertEqual(after[LINKS[1]], first[LINKS[1]])
        styles = {ln.get_linestyle() for ln in self.win._widgets[3].fig.axes[0].get_lines()
                  if ln.get_label().startswith(LINKS[1])}
        self.assertEqual(styles, {'-', ':'})                               # two metrics: line style per metric

    def test_bar_by_entity_stacked_same_colours(self):
        widgets = self.open('stackbar', '1000x700+0+0')
        lines = {ln.get_label(): ln.get_color() for ln in widgets[0].fig.axes[0].get_lines()
                 if ln.get_label() in LINKS}
        ax = widgets[1].fig.axes[0]
        handles, labels = ax.get_legend_handles_labels()
        self.assertTrue(labels)
        self.assertTrue(set(labels) <= set(LINKS[:5]))                     # one bar series per chosen entity
        from matplotlib.colors import to_hex
        for handle, label in zip(handles, labels):
            self.assertEqual(to_hex(handle.patches[0].get_facecolor()), to_hex(lines[label]))
        if len(handles) > 1:                                                # stacked: 2nd starts on top of 1st
            first, second = handles[0].patches, handles[1].patches
            self.assertTrue(any(b.get_y() > 0 for b in second) or not any(a.get_height() for a in first))

    def test_count_axis_whole_numbers_and_title_above_marks(self):
        widgets = self.open('many', '1000x600+0+0')
        ticks = widgets[2].fig.axes[0].get_yticks()
        self.assertTrue(all(float(t).is_integer() for t in ticks), ticks)
        chart = widgets[0]
        self.assertTrue(chart.marks)
        pad = chart.fig.axes[0].titleOffsetTrans.get_matrix()[1, 2]       # title moved up (pad 11 pt)
        self.assertGreater(pad, 6 * chart.fig.dpi / 72)

    def test_heatmap_colour_bar_names_metric(self):
        self.win.geometry('1000x700+0+0')
        self.assertTrue(self.win.model.select('routing', 'profile'))
        self.assertTrue(self.pump(lambda: self.win._pending == 0 and self.win._entity_list))
        self.assertTrue(self.pump(lambda: self.win._pending == 0))
        fig = self.win._widgets[0].fig
        self.assertEqual(len(fig.axes), 2)                                  # heatmap + colour bar
        label = fig.axes[1].get_ylabel()
        self.assertTrue(label.startswith(self.win._getTabStr('stat_m_rtt_mean')), label)
        self.assertTrue(label.endswith(self.win._getTabStr('stat_win_hour_mean')), label)


if __name__ == '__main__':
    unittest.main()
