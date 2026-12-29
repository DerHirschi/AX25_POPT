import cli  # noqa: F401  (import order: avoids circular imports)
""" GUI-255 (KOORDINATION>GUI-257, Mac Tk 9 aqua, report DEV-GUI/berichte/messung_gui255): V1 the list of monospace
fonts of the settings is kept per Tk interpreter (built again when the installed families change) and filled only
when the box opens - before, every settings window made a Font and metrics('fixed') for each installed family
(Mac 2.2 s, Linux 0.5 s). V2 the overload line of the GUI tasker names the redraw share (its own update_idletasks,
where windows opened between two rounds are drawn); the first picture after the start is INFO only. V3 the
connection path graph of the MH window starts without axes (as it is always drawn): the canvas draws the empty
figure with the window's first picture, its ticks and labels cost most of it (ws2 0.2 s). """
import logging
import time
import tkinter as tk
import unittest
from unittest import mock

from gui.guiMain.frames import text_font as tf
from gui.settings.guiGeneralSettings import font_values
from log_assert import assert_no_logs
from test_gui_tasker_overload_log import SLOW, make_tasker, overload_lines


class TestFontChoicesKept(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError:
            self.skipTest('Tk not available')
        self.root.withdraw()
        tf.forget()
        self.addCleanup(self.root.destroy)
        self.addCleanup(tf.forget)

    def count_fonts(self):
        made = []
        real = tf.tkfont.Font

        def font(*a, **k):
            made.append(k.get('family'))
            return real(*a, **k)
        return made, mock.patch.object(tf.tkfont, 'Font', font)

    def test_second_time_no_font_made_same_list(self):
        made, patch = self.count_fonts()
        with patch:
            first = tf.choices(self.root)
            n_first = len(made)
            second = tf.choices(self.root)
        self.assertGreater(n_first, 0)
        self.assertEqual(len(made), n_first, 'kept: no Font the second time')
        self.assertEqual(first, second)
        second.append('x')
        self.assertNotIn('x', tf.choices(self.root), 'a copy: the caller cannot change the kept list')

    def test_counter_check_new_font_installed_or_forget_builds_again(self):
        base = tuple(tf.tkfont.families(self.root))
        made, patch = self.count_fonts()
        with patch:
            tf.choices(self.root)
            n = len(made)
            with mock.patch.object(tf.tkfont, 'families', return_value=base + ('Courier New',)):
                tf.choices(self.root)              # the families changed: built again
            self.assertGreater(len(made), n)
            n = len(made)
            tf.forget()                                # the setting changed
            tf.choices(self.root)
            self.assertGreater(len(made), n)

    def test_box_values(self):
        self.assertEqual(font_values('auto (A)', 'auto (A)', ['B', 'C']), ['auto (A)', 'B', 'C'])
        self.assertEqual(font_values('auto (A)', 'Gone', ['B']), ['auto (A)', 'B', 'Gone'])   # stays selectable


class TestConnPathEmptyPicture(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError:
            self.skipTest('Tk not available')
        self.root.withdraw()
        self.addCleanup(self.root.destroy)

    def test_empty_figure_without_axes_cheap(self):
        from types import SimpleNamespace
        from tkinter import ttk
        from matplotlib.backends.backend_agg import FigureCanvasAgg
        from gui.guiMH.gui_ConnPath_plot import ConnPathsPlot
        plot = ConnPathsPlot(ttk.Frame(self.root), SimpleNamespace(get_mh=lambda: None))
        self.addCleanup(plot.destroy)
        self.assertFalse(plot._plot1.axison, 'no axes before the first graph')
        self.assertFalse(plot.first_drawn, 'nothing of the data drawn yet')
        made = []
        real = plot._plot1.xaxis.draw
        with mock.patch.object(plot._plot1.xaxis, 'draw', lambda *a, **k: made.append(1) or real(*a, **k)):
            FigureCanvasAgg.draw(plot._canvas)
        self.assertEqual(made, [], 'the empty picture draws no axis')


class TestOverloadRedraw(unittest.TestCase):
    def tasker(self, draw_s=0.0, window_s=0.0):
        tasker = make_tasker(window_s=window_s)
        tasker._gui_main_win.update_idletasks.side_effect = lambda: time.sleep(draw_s)
        tasker._tasker_025_sec = lambda: True          # a round that draws
        return tasker

    def gui_lines(self, tasker):
        return [(lvl, m) for lvl, m in overload_lines(tasker) if m.startswith('GUI-Tasker: overload')]

    def test_first_picture_is_info_with_the_redraw_share(self):
        tasker = self.tasker(draw_s=SLOW)
        with assert_no_logs(self, 'PoPT', level='WARNING'):
            lines = self.gui_lines(tasker)
        self.assertEqual(len(lines), 1, lines)
        level, msg = lines[0]
        self.assertEqual(level, 'INFO')
        self.assertIn('slowest=update_idletasks ', msg)
        self.assertTrue(msg.endswith(', first picture after start'), msg)
        self.assertGreaterEqual(float(msg.split('redraw=')[1].split(' s')[0]), round(SLOW, 2) - 0.01)

    def test_later_redraw_overload_is_a_warning_with_the_share(self):
        tasker = self.tasker(draw_s=SLOW)
        overload_lines(tasker)                                      # the first picture
        lines = self.gui_lines(tasker)
        self.assertEqual([lvl for lvl, _m in lines], ['WARNING'], lines)
        self.assertNotIn('first picture', lines[0][1])
        self.assertIn('redraw=', lines[0][1])

    def test_first_picture_after_cheap_rounds_still_info(self):
        """ mac measurement: rounds before the splash goes draw nothing (cheap), the first picture comes later """
        tasker = self.tasker(draw_s=0.0)
        overload_lines(tasker)
        tasker._gui_main_win.update_idletasks.side_effect = lambda: time.sleep(SLOW)
        lines = self.gui_lines(tasker)
        self.assertEqual([lvl for lvl, _m in lines], ['INFO'], lines)

    def test_counter_check_late_slow_redraw_is_a_warning(self):
        from gui.guiMain import guiMain_Tasker as gt
        tasker = self.tasker(draw_s=SLOW)
        tasker._t_started = time.time() - gt.FIRST_PICTURE_S - 1
        lines = self.gui_lines(tasker)
        self.assertEqual([lvl for lvl, _m in lines], ['WARNING'], lines)

    def test_counter_check_first_round_slow_elsewhere_stays_warning(self):
        lines = self.gui_lines(self.tasker(window_s=SLOW))
        self.assertEqual([lvl for lvl, _m in lines], ['WARNING'], lines)
        self.assertIn(', slowest=toplevel_prio ', lines[0][1])
        self.assertIn(', redraw=0.0 s', lines[0][1])


if __name__ == '__main__':
    unittest.main()
