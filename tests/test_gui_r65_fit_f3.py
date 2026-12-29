import cli  # noqa: F401  (import order: avoids circular imports)
""" R65 F3 (KOORDINATION, stress finding GUI-364): the QSO status bar at 1280x720 has ~280 px with the factory divider
(gui_parm_main_pan_ratio 0.286) and needs ~400 px; pack cut time and encoding off without a word. Now the tail
(time, encoding, 'Next') goes to a second line only then; wide enough, it is one line. And the fit report marks the
accepted height of Set/Mon in the upper side frame 'known' (N149/GUI-2-49), width stays a finding. """
import tkinter as tk
import unittest
from tkinter import ttk
from unittest import mock

from gui.gui_classes import guiCL_fit
from gui.guiMain.frames import guiMain_ConnStatusFrame as M
from tests.test_gui_main_status_bars import _Gui


class TestConBarWrap(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError:
            self.skipTest('Tk not available')
        self.addCleanup(self.root.destroy)

    def bar(self, room, theme='default'):
        _style = ttk.Style(self.root)
        __import__('fit_themes').ready(_style)          # GUI-2-101: awdark/awlight loaded
        _style.theme_use(theme)
        holder = ttk.Frame(self.root, width=room, height=60)
        holder.pack_propagate(False)
        holder.pack(anchor='w')
        bar = M.ConnStatusBar(_Gui(self.root), holder)
        bar.pack(fill='x')
        with mock.patch.object(M, 'core_query', return_value=None):
            bar.update_station_info()
        bar._stat_info_timer_var.set('00:00:00')
        self.root.update()
        bar.apply_size()
        self.root.update()
        return bar

    def visible(self, bar):
        enc = bar._tail.winfo_children()[1]
        time_f = bar._tail.winfo_children()[0]
        return time_f.winfo_ismapped() and enc.winfo_ismapped() \
            and bar._tail.winfo_rootx() + bar._tail.winfo_width() <= bar.winfo_rootx() + bar.winfo_width() + 1

    def test_narrow_two_lines_time_and_encoding_visible(self):
        for theme in ('default', 'classic'):
            bar = self.bar(280, theme)
            self.assertTrue(bar.wrapped, theme)
            self.assertTrue(self.visible(bar), theme)
            self.assertLessEqual(bar.winfo_reqwidth(), 280 + guiCL_fit.TOLERANCE, theme)
            bar.master.destroy()

    def test_wide_one_line(self):
        bar = self.bar(536)                     # 1536x810 with the factory divider
        self.assertFalse(bar.wrapped)
        self.assertTrue(self.visible(bar))
        self.assertEqual(bar._head.winfo_rooty(), bar._tail.winfo_rooty())

    def test_back_to_one_line_after_resize(self):
        bar = self.bar(280)
        self.assertTrue(bar.wrapped)
        bar.master.configure(width=600)
        self.root.update()
        bar.apply_size()
        self.assertFalse(bar.wrapped)

    def test_resize_switches_once_per_crossing(self):
        """ a resize crossing the one-line width switches at once (the fit report measures right after a
            geometry change); resizes on the same side do not switch again (no flicker while dragging) """
        bar = self.bar(536)
        calls = []
        real = bar._set_wrap
        with mock.patch.object(bar, '_set_wrap', side_effect=lambda w: (calls.append(w), real(w))):
            for room in (520, 500, 280, 270, 260):
                bar.master.configure(width=room)
                self.root.update()
        self.assertEqual(calls, [True])
        self.assertTrue(bar.wrapped)
        self.assertTrue(self.visible(bar))


class TestKnownHeight(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError:
            self.skipTest('Tk not available')
        self.addCleanup(self.root.destroy)

    def test_marked_height_known_width_not(self):
        page = ttk.Frame(self.root)
        inner = ttk.Frame(page)
        guiCL_fit.mark_known_height(page, 'N149/GUI-2-49')
        self.assertEqual(guiCL_fit.known_height(self.root, str(inner), 0), 'N149/GUI-2-49')
        self.assertEqual(guiCL_fit.known_height(self.root, str(inner), 30), '')        # wider: a finding
        self.assertEqual(guiCL_fit.known_height(self.root, f'window({inner})', 0), 'N149/GUI-2-49')
        other = ttk.Frame(self.root)                                                    # counter check
        self.assertEqual(guiCL_fit.known_height(self.root, str(other), 0), '')
        line = guiCL_fit.fit_line('main', {'size': '1280x720', 'tab': 'Set', 'where': str(inner), 'dx': 0,
                                           'dy': 121, 'known': 'N149/GUI-2-49'})
        self.assertTrue(line.endswith('known (N149/GUI-2-49)'), line)

    def test_only_set_and_mon_of_the_upper_side_frame(self):
        import inspect
        from gui.guiMain import guiMain
        src = inspect.getsource(guiMain)
        self.assertIn("self.tabbed_sideFrame.mark_fit_known(('settings', 'monitor'), 'N149/GUI-2-49')", src)
        self.assertNotIn('tabbed_sideFrame2.mark_fit_known', src)
