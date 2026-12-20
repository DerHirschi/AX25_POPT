"""Compact matplotlib toolbar (gui/plots/compact_toolbar.py, PRIO 24) under xvfb: few small ttk buttons, theme
colours and recoloured icons under a dark theme, zoom/pan modes, the user's zoom kept over a redraw, save; and its
use in the statistics window's ChartPanel (period selection by dragging off while the toolbar zooms)."""
import os
import tempfile
import tkinter as tk
import unittest
from tkinter import ttk
from unittest import mock

from matplotlib.figure import Figure

from core.statistics.types import Series, SeriesSet
from gui import FigureCanvasTkAgg
from gui.guiToplevelBase import apply_theme_background, theme_mismatches
from gui.plots import compact_toolbar
from gui.plots.compact_toolbar import CompactToolbar
from gui.plots.statistic.panels import ChartPanel


def _photo_pixels(widget, photo) -> set:
    """ colours of the opaque pixels (every second one) """
    name = str(photo)
    size = photo.width()
    found = set()
    for x in range(0, size, 2):
        for y in range(0, size, 2):
            if widget.tk.getboolean(widget.tk.call(name, 'transparency', 'get', x, y)):
                continue
            rgb = widget.tk.call(name, 'get', x, y)
            if isinstance(rgb, str):
                rgb = rgb.split()
            found.add(tuple(int(v) for v in rgb[:3]))
    return found


class _Base(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.root = tk.Tk()
        cls.root.withdraw()

    @classmethod
    def tearDownClass(cls):
        cls.root.destroy()

    def setUp(self):
        ttk.Style(self.root).theme_use('clam')
        ttk.Style(self.root).configure('TFrame', background='#dcdad5')
        ttk.Style(self.root).configure('TLabel', foreground='#000000')
        self.top = tk.Toplevel(self.root)

    def tearDown(self):
        self.top.destroy()

    def _chart(self, **kwargs):
        fig = Figure(figsize=(3, 2), dpi=72)
        ax = fig.add_subplot(111)
        ax.plot(range(10), range(10))
        canvas = FigureCanvasTkAgg(fig, master=self.top)
        bar = CompactToolbar(canvas, self.top, tr=lambda k: k, **kwargs)
        bar.pack(side=tk.TOP)
        canvas.get_tk_widget().pack()
        canvas.draw()
        return fig, ax, canvas, bar


class TestCompactToolbar(_Base):
    def test_default_buttons_small_and_ttk(self):
        _fig, _ax, _canvas, bar = self._chart()
        self.assertEqual(list(bar._buttons), ['back', 'pan', 'zoom', 'save'])
        self.assertTrue(all(b.winfo_class() in ('TButton', 'TCheckbutton') for b in bar._buttons.values()))
        self.assertTrue(all(str(b.cget('style')) == 'Toolbutton' for b in bar._buttons.values()))
        for photo in bar._images.values():
            self.assertLessEqual(photo.width(), compact_toolbar.ICON_PX_MAX)
        self.top.update_idletasks()
        self.assertLess(bar.winfo_reqheight(), 32)              # one small icon row, no message line
        self.assertIn('disabled', bar._buttons['back'].state())  # nothing to go back to

    def test_chosen_buttons_unknown_ignored(self):
        _fig, _ax, _canvas, bar = self._chart(buttons=('home', 'zoom', 'nonsense'))
        self.assertEqual(list(bar._buttons), ['home', 'zoom'])

    def test_fixed_icon_size(self):
        _fig, _ax, _canvas, bar = self._chart(icon_px=12)
        self.assertEqual({p.width() for p in bar._images.values()}, {12})

    def test_dark_theme_colours_and_light_icons(self):
        style = ttk.Style(self.root)
        style.configure('TFrame', background='#33393b')
        style.configure('TLabel', foreground='#ffffff')
        apply_theme_background(self.root)
        _fig, _ax, _canvas, bar = self._chart()
        self.assertEqual(theme_mismatches(bar), [])
        pixels = _photo_pixels(self.top, bar._images['zoom'])
        self.assertTrue(any(min(p) > 150 for p in pixels), pixels)          # drawing in the light text colour
        self.assertFalse(any(max(p) < 80 for p in pixels), pixels)          # no black drawing left

    def test_light_theme_keeps_dark_icons(self):
        _fig, _ax, _canvas, bar = self._chart()
        pixels = _photo_pixels(self.top, bar._images['zoom'])
        self.assertTrue(any(max(p) < 80 for p in pixels), pixels)

    def test_modes_toggle_and_report(self):
        modes = []
        _fig, _ax, _canvas, bar = self._chart(on_mode=modes.append)
        bar.zoom()
        self.assertEqual(bar.mode_name(), 'zoom')
        self.assertTrue(bar._toggles['zoom'].get())
        bar.pan()
        self.assertEqual(bar.mode_name(), 'pan')
        self.assertEqual((bar._toggles['zoom'].get(), bar._toggles['pan'].get()), (False, True))
        bar.pan()
        self.assertEqual(bar.mode_name(), '')
        self.assertEqual(modes, ['zoom', 'pan', ''])

    def test_back_after_zoom(self):
        _fig, ax, _canvas, bar = self._chart()
        bar.push_current()
        ax.set_xlim(2, 4)
        bar.push_current()                      # what a zoom rectangle does
        self.assertTrue(bar.has_user_view())
        self.assertNotIn('disabled', bar._buttons['back'].state())
        bar.back()
        self.assertEqual(tuple(round(v) for v in ax.get_xlim()), (0, 9))
        self.assertFalse(bar.has_user_view())

    def test_keep_view_over_redraw(self):
        fig, ax, _canvas, bar = self._chart()
        self.assertIsNone(bar.keep_view())     # not zoomed: a redraw shows the whole chart
        bar.push_current()
        ax.set_xlim(2, 4)
        bar.push_current()
        views = bar.keep_view()
        fig.clear()
        ax2 = fig.add_subplot(111)
        ax2.plot(range(10), range(10))
        bar.reset(views)
        self.assertEqual(tuple(ax2.get_xlim()), (2, 4))
        bar.back()                              # home is the new full chart
        self.assertEqual(tuple(round(v) for v in ax2.get_xlim()), (0, 9))

    def test_shared_time_axis_kept_and_home(self):
        """ APRS weather graphs: several axes on one time axis, Home after a live redraw """
        fig = Figure(figsize=(3, 3), dpi=72)
        canvas = FigureCanvasTkAgg(fig, master=self.top)
        bar = CompactToolbar(canvas, self.top, buttons=('home', 'back', 'pan', 'zoom', 'save'), tr=lambda k: k)
        bar.pack()
        canvas.get_tk_widget().pack()

        def plot():
            fig.clear()
            axes = fig.subplots(2, 1, sharex=True)
            for ax in axes:
                ax.plot(range(10), range(10))
            return axes
        plot()
        bar.reset(None)
        self.assertIn('disabled', bar._buttons['home'].state())
        axes = fig.get_axes()
        axes[0].set_xlim(2, 4)                  # shared: the other axis follows
        bar.push_current()
        self.assertEqual(tuple(axes[1].get_xlim()), (2, 4))
        views = bar.keep_view()
        axes = plot()                           # live redraw with new data
        bar.reset(views)
        self.assertEqual([tuple(ax.get_xlim()) for ax in axes], [(2, 4), (2, 4)])
        self.assertNotIn('disabled', bar._buttons['home'].state())
        bar.home()
        self.assertEqual([tuple(round(v) for v in ax.get_xlim()) for ax in axes], [(0, 9), (0, 9)])

    def test_reset_without_views_clears_history(self):
        _fig, ax, _canvas, bar = self._chart()
        bar.push_current()
        ax.set_xlim(2, 4)
        bar.push_current()
        bar.reset(None)
        self.assertFalse(bar.has_user_view())
        self.assertIn('disabled', bar._buttons['back'].state())

    def test_save_png(self):
        _fig, _ax, _canvas, bar = self._chart(save_name='popt stat/x')
        with tempfile.TemporaryDirectory() as tmp:
            target = os.path.join(tmp, 'chart.png')
            with mock.patch.object(compact_toolbar.filedialog, 'asksaveasfilename',
                                   return_value=target) as ask:
                self.assertEqual(bar.save_figure(), target)
            self.assertEqual(ask.call_args.kwargs['initialfile'], 'popt_stat_x.png')
            with open(target, 'rb') as f:
                self.assertEqual(f.read(4), b'\x89PNG')
            with mock.patch.object(compact_toolbar.filedialog, 'asksaveasfilename', return_value=''):
                self.assertIsNone(bar.save_figure())        # cancelled

    def test_rubberband_drawn_and_removed(self):
        _fig, _ax, canvas, bar = self._chart()
        bar.draw_rubberband(None, 10, 10, 50, 40)
        self.assertEqual(len(canvas.get_tk_widget().find_all()), 2)     # figure image + rectangle
        bar.remove_rubberband()
        self.assertEqual(len(canvas.get_tk_widget().find_all()), 1)


class TestChartPanelToolbar(_Base):
    METRICS = {'m': {'id': 'm', 'title_key': 'm', 'unit': 'count', 'kind': 'gauge'}}

    def _panel(self):
        panel = ChartPanel(self.top, {'type': 'timeseries', 'refs': ['m'], 'options': {}}, self.METRICS,
                           lambda k: k, on_zoom=lambda start, end: None)
        panel.pack(fill=tk.BOTH, expand=True)
        return panel

    @staticmethod
    def _result(n, step=3600.0):
        buckets = [1_800_000_000.0 + i * step for i in range(n)]
        return SeriesSet('hour', buckets, [Series('m', [float(i % 5) for i in range(n)], None)])

    def test_toolbar_on_every_chart(self):
        panel = self._panel()
        self.assertIsInstance(panel.toolbar, CompactToolbar)
        self.assertTrue(panel.toolbar._save_name.startswith('popt_stat_timeseries_m'))
        panel.update_idletasks()           # pending draw_idle before the canvas goes
        panel.dispose()

    def test_toolbar_zoom_switches_period_drag_off(self):
        panel = self._panel()
        panel.result = self._result(24)
        panel.draw()
        self.assertTrue(panel._selector.get_active())
        panel.toolbar.zoom()
        self.assertFalse(panel._selector.get_active())
        panel.draw()                                    # a refresh keeps it off while the mode is on
        self.assertFalse(panel._selector.get_active())
        panel.toolbar.zoom()
        self.assertTrue(panel._selector.get_active())
        panel.update_idletasks()           # pending draw_idle before the canvas goes
        panel.dispose()

    def test_zoom_kept_on_refresh_dropped_on_new_period(self):
        panel = self._panel()
        panel.result = self._result(24)
        panel.draw()
        ax = panel.fig.get_axes()[0]
        ax.set_xlim(3, 8)
        panel.toolbar.push_current()
        panel.result = self._result(24)                 # refresh, same period
        panel.draw()
        self.assertEqual(tuple(panel.fig.get_axes()[0].get_xlim()), (3, 8))
        panel.result = self._result(7, step=86400.0)    # other period
        panel.draw()
        self.assertEqual(tuple(panel.fig.get_axes()[0].get_xlim()), (-0.5, 6.5))
        self.assertFalse(panel.toolbar.has_user_view())
        panel.update_idletasks()           # pending draw_idle before the canvas goes
        panel.dispose()


    def test_x_labels_follow_resize_and_zoom(self):
        """ review R16 nit: the number of x labels follows the chart width and the toolbar zoom """
        panel = self._panel()
        panel.result = self._result(168)                # 7 days in hours
        panel.draw()
        ax = panel.fig.get_axes()[0]

        def ticks():
            return [t for t in ax.get_xticks() if ax.get_xlim()[0] <= t <= ax.get_xlim()[1]]
        panel.fig.set_size_inches(2.0, 2.0)
        panel._resized()
        narrow = len(ticks())
        panel.fig.set_size_inches(9.0, 2.0)
        panel._resized()
        wide = len(ticks())
        self.assertGreater(wide, narrow)
        ax.set_xlim(100, 112)                           # what a toolbar zoom does
        zoomed = ticks()
        self.assertGreaterEqual(len(zoomed), 3)         # labels inside the zoomed part, not 1 or none
        self.assertTrue(all(100 <= t <= 112 for t in zoomed))
        panel.update_idletasks()
        panel.dispose()

if __name__ == '__main__':
    unittest.main()
