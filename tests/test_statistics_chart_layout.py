"""Statistics window, chart layout (user find R43, Ports > Traffic): with every port unticked the stacked chart
'frames by type' got narrower until it was a strip of about 50 px, the title was cut on the left, the legend
stuck out of the plot and the x labels overlapped. Cause: tight_layout counted the legend (4 columns, wider
than the axes) and fig.clear() kept the margins of the last layout, so one draw narrowed the next one."""
import tkinter as tk
import unittest

from core.statistics.types import Series, SeriesSet, Table
from gui.plots.statistic.panels import LEGEND_NCOL, ChartPanel

T0 = 1_800_000_000.0
TYPES = ('DM', 'DISC', 'RR', 'UI')
METRICS = {f'n_{t}': {'id': f'n_{t}', 'title_key': f'{t} count', 'unit': 'count', 'kind': 'counter'}
           for t in TYPES}
TABLES = {'t': {'id': 't', 'columns': [{'id': 'name', 'title_key': 'n', 'unit': 'text'},
                                       {'id': 'x', 'title_key': 'x', 'unit': 'count'},
                                       {'id': 'y', 'title_key': 'y', 'unit': 'count'}]}}


def traffic(n_types: int) -> SeriesSet:
    """ 1 h at one minute, data in the last 11 minutes; n_types frame types with data (fewer ports ticked:
    fewer types) """
    buckets = [T0 + i * 60.0 for i in range(60)]
    series = []
    for j, mid in enumerate(METRICS):
        values = [float((i * (j + 1)) % 5 + 1) if i > 48 and j < n_types else None for i in range(60)]
        series.append(Series(mid, values, None))
    return SeriesSet('minute', buckets, series)


class _Base(unittest.TestCase):
    WIDTH = 250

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
        self.top.geometry(f'{self.WIDTH}x260')

    def tearDown(self):
        self.top.destroy()

    def panel(self, ptype='stacked', refs=None, tables=None):
        p = ChartPanel(self.top, {'type': ptype, 'refs': refs or list(METRICS), 'options': {'stack_by': 'type'},
                                  'title_key': 'Frames by type'}, METRICS, lambda k: k,
                       on_zoom=lambda s, e: None, tables=tables)
        p.pack(fill=tk.BOTH, expand=True)
        self.root.update()
        return p

    def show(self, p, result):
        p.set_data(result)
        self.root.update()
        return p.fig.axes[0]

    def renderer(self, p):
        return p.fig.canvas.get_renderer()


class TestAxesWidth(_Base):
    def test_axes_keep_their_width_when_ports_are_toggled(self):
        p = self.panel()
        widths = []
        for _cycle in range(5):                     # 5x port off and on again
            for n in (4, 3, 2, 1):
                widths.append(round(self.show(p, traffic(n)).get_position().width, 2))
            ax = self.show(p, traffic(4))
            widths.append(round(ax.get_position().width, 2))
        first = widths[:5]
        self.assertEqual(widths, first * 5, 'the same data gives the same width in every cycle')
        self.assertGreater(min(widths), 0.7, f'the axes stay nearly as wide as the panel: {widths}')

    def test_counter_check_the_old_layout_squeezed_the_axes(self):
        """ the legend as part of the layout (as before): the axes get narrower than half the panel """
        p = self.panel()
        p._legend = _legend_in_layout(p._legend)
        ax = self.show(p, traffic(4))
        self.assertLess(ax.get_position().width, 0.5)

    def test_margins_do_not_carry_over(self):
        p = self.panel()
        ax = self.show(p, traffic(4))
        before = ax.get_position().bounds
        p.fig.subplots_adjust(left=0.45, right=0.5)      # a squeezed layout left by an earlier draw
        ax = self.show(p, traffic(4))
        self.assertEqual([round(v, 3) for v in ax.get_position().bounds], [round(v, 3) for v in before])


class TestLegendTitleTicks(_Base):
    def test_legend_fits_the_axes(self):
        p = self.panel()
        for n in (4, 3, 2, 1, 4):
            ax = self.show(p, traffic(n))
            legend = ax.get_legend()
            self.assertIsNotNone(legend)
            self.assertFalse(legend.get_in_layout())
            self.assertLessEqual(legend.get_window_extent(self.renderer(p)).width,
                                 ax.get_window_extent(self.renderer(p)).width + 1)

    def test_wide_panel_keeps_four_columns(self):
        self.top.geometry('900x260')
        p = self.panel()
        self.show(p, traffic(4))
        self.assertEqual(p._legends[p.fig.axes[0]][1], LEGEND_NCOL)

    def test_legend_columns_follow_the_panel_width(self):
        self.top.geometry('900x260')
        p = self.panel()
        ax = self.show(p, traffic(4))
        self.top.geometry('250x260')
        self.root.update()
        self.assertLess(p._legends[ax][1], LEGEND_NCOL, 'narrower: fewer columns')
        self.top.geometry('900x260')
        self.root.update()
        self.assertEqual(p._legends[ax][1], LEGEND_NCOL, 'wide again: all columns again')

    def test_title_inside_the_figure(self):
        p = self.panel()
        for n in (4, 1, 4):
            ax = self.show(p, traffic(n))
            box = ax.title.get_window_extent(self.renderer(p))
            self.assertGreaterEqual(box.x0, 0)
            self.assertLessEqual(box.x1, p.fig.bbox.width + 1)

    def test_x_labels_do_not_overlap(self):
        p = self.panel()
        for n in (4, 2, 4):
            ax = self.show(p, traffic(n))
            boxes = sorted((lb.get_window_extent(self.renderer(p)) for lb in ax.get_xticklabels()
                            if lb.get_visible() and lb.get_text()), key=lambda b: b.x0)
            self.assertGreater(len(boxes), 1)
            for left, right in zip(boxes, boxes[1:]):
                self.assertLessEqual(left.x1, right.x0, 'x labels side by side, not on top of each other')

    def test_histogram_legend_not_in_the_layout(self):
        p = self.panel('histogram', ['t'], TABLES)
        ax = self.show(p, Table('t', [['p', 3, 1], ['q', 2, 4]]))
        self.assertFalse(ax.get_legend().get_in_layout())


def _legend_in_layout(make):
    def legend(ax, loc, ncol, most=None):
        out = make(ax, loc, ncol, most)
        out.set_in_layout(True)
        return out
    return legend


if __name__ == '__main__':
    unittest.main()
