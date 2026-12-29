"""GUI-2-150 (user 29.12., Statistics > Routing > Availability, chart 'link available'): the legend sat in the upper
left of the plot, where the lines run at 100 % - for an availability the normal case, so it covered the data. Time
and grouped bar charts now put the legend in the head, between title and plot: its box ends above the plot's upper
edge (y = 100 % and every other value stay free), the title stays above it and inside the figure, with 6+ stations
and long calls and when the panel gets narrower (more legend rows). Counter-check: the old place inside the plot
covers the 100 % line."""
import tkinter as tk
import unittest
from tkinter import ttk

from core.statistics.types import Series, SeriesSet, Table
from gui.plots.statistic.panels import LEGEND_ABOVE, ChartPanel

T0 = 1_800_000_000.0
CALLS = [f'MD{n}ABC-{n + 9}' for n in range(1, 8)]          # 7 stations, long calls
METRICS = {f'avail_{c}': {'id': f'avail_{c}', 'title_key': f'Link verfügbar {c}', 'unit': 'percent',
                          'kind': 'gauge'} for c in CALLS}
TABLES = {'t': {'id': 't', 'columns': [{'id': 'name', 'title_key': 'n', 'unit': 'text'},
                                       {'id': 'x', 'title_key': 'up', 'unit': 'percent'},
                                       {'id': 'y', 'title_key': 'rx ok', 'unit': 'percent'}]}}


def availability(n: int = len(CALLS)) -> SeriesSet:
    """ 24 h at one hour, nearly always 100 % """
    buckets = [T0 + i * 3600.0 for i in range(24)]
    series = [Series(mid, [100.0 if (i + j) % 9 else 96.0 for i in range(24)], None)
              for j, mid in enumerate(list(METRICS)[:n])]
    return SeriesSet('hour', buckets, series)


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
        self.top.geometry('520x300')
        self.addCleanup(self.top.destroy)

    def panel(self, ptype='timeseries', refs=None, tables=None):
        p = ChartPanel(self.top, {'type': ptype, 'refs': refs or list(METRICS), 'title_key': 'Link verfügbar'},
                       METRICS, lambda k: k, on_zoom=lambda s, e: None, tables=tables)
        p.pack(fill=tk.BOTH, expand=True)
        self.root.update()
        return p

    def show(self, p, result):
        p.set_data(result)
        self.root.update()
        return p.fig.axes[0]

    @staticmethod
    def boxes(p, ax):
        r = p.fig.canvas.get_renderer()
        return (ax.get_legend().get_window_extent(r), ax.get_window_extent(r), ax.title.get_window_extent(r),
                ax.transData.transform((0, 100.0))[1])

    def assert_head(self, p, ax):
        legend, plot, title, y100 = self.boxes(p, ax)
        self.assertGreaterEqual(legend.y0, plot.y1, 'legend above the plot area')
        self.assertGreaterEqual(legend.y0, y100, 'the 100 % line is not covered')
        self.assertLessEqual(legend.y1, title.y0 + 0.5, 'the title stays above the legend')
        self.assertLessEqual(title.y1, p.fig.bbox.height + 1, 'the title inside the figure')
        self.assertLessEqual(legend.width, plot.width + 1)
        self.assertGreater(plot.height, 40, 'the plot keeps a usable height')


class TestHeadLegend(_Base):
    def test_seven_stations_long_calls(self):
        p = self.panel()
        ax = self.show(p, availability())
        self.assertEqual(p._legends[ax][0], LEGEND_ABOVE)
        self.assert_head(p, ax)

    def test_narrower_more_rows_and_back_no_drift(self):
        p = self.panel()
        ax = self.show(p, availability())
        top_wide = ax.get_position().y1
        for geo in ('330x300', '520x300', '330x300', '520x300'):
            self.top.geometry(geo)
            self.root.update()
            p.canvas.draw()
            self.assert_head(p, ax)
        self.assertAlmostEqual(ax.get_position().y1, top_wide, places=3, msg='a resize never adds up')

    def test_redraw_same_place(self):
        p = self.panel()
        first = self.show(p, availability()).get_position().bounds
        for n in (2, 7, 3, 7):
            ax = self.show(p, availability(n))
            self.assert_head(p, ax)
        self.assertEqual([round(v, 3) for v in ax.get_position().bounds], [round(v, 3) for v in first])

    def test_grouped_bars_too(self):
        p = self.panel('histogram', ['t'], TABLES)
        ax = self.show(p, Table('t', [[c, 100.0, 99.0] for c in CALLS[:6]]))
        legend, plot, _title, _y = self.boxes(p, ax)
        self.assertGreaterEqual(legend.y0, plot.y1)
        self.assertFalse(ax.get_legend().get_in_layout())

    def test_too_small_goes_back_into_the_plot(self):
        self.top.geometry('200x150')
        p = self.panel()
        ax = self.show(p, availability())
        legend = ax.get_legend()
        self.assertIsNotNone(legend)
        legend_box, _plot, title, _y = self.boxes(p, ax)
        self.assertLessEqual(title.y1, p.fig.bbox.height + 1)

    def test_legend_colours_follow_the_theme(self):
        style = ttk.Style(self.root)
        __import__('fit_themes').ready(style)
        theme0 = style.theme_use()
        try:
            for theme in ('awdark', 'awlight', 'clam'):
                if theme not in style.theme_names():
                    continue
                style.theme_use(theme)
                p = self.panel()
                ax = self.show(p, availability())
                frame = ax.get_legend().get_frame()
                from matplotlib.colors import to_hex
                self.assertEqual(to_hex(frame.get_facecolor()), to_hex(p.bg), theme)
                self.assertEqual(to_hex(ax.get_legend().get_texts()[0].get_color()), to_hex(p.fg), theme)
                self.assert_head(p, ax)
                p.destroy()
        finally:
            style.theme_use(theme0)

    def test_counter_check_inside_covered_the_100_line(self):
        p = self.panel()
        ax = self.show(p, availability())
        p._legend(ax, 'upper left', 4)
        p.canvas.draw()
        legend, _plot, _title, y100 = self.boxes(p, ax)
        self.assertLess(legend.y0, y100, 'inside the plot the legend lies over the 100 % line')


if __name__ == '__main__':
    unittest.main()
