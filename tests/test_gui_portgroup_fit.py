"""Port group window (gui/portgroup) without cut widgets at 1280x720 and 1536x810, also with 10 % wider fonts, in
all eleven GUI languages and the built-in themes (R42 fit audit, DEV-GUI-2; GUI>GUI-2-23): the tab Settings was
64 px too wide in FR with the theme alt and +10 % (in a 1060 px window up to 270 px in every language) and,
with the advanced values below, up to 38 px too high: TX values one per row, advanced values on their own tab."""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import os
import tkinter as tk
import tkinter.font as tkfont
import unittest
from tkinter import ttk
from unittest import mock

from cfg.constant import LANG_IND
from cfg.popt_config import POPT_CFG
from tests.test_gui_portgroup_window import PORTS, FakeGroup

SIZES = ((1280, 720), (1536, 810))
from fit_themes import THEMES  # noqa: E402  built in + awdark/awlight where the host has awthemes (GUI-2-101)
from tests.display_ok import display_ok


@unittest.skipUnless(display_ok(), 'needs a display (xvfb-run)')
class TestPortGroupFits(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        try:
            cls.root = tk.Tk()
        except tk.TclError:
            raise unittest.SkipTest('Tk not available')
        cls.root.withdraw()

    @classmethod
    def tearDownClass(cls):
        cls.root.destroy()

    def setUp(self):
        self.lang = 0
        groups = {1: dict(primary=1, members=[1, 2], name='Ost', tx_mode='distance')}
        live = {1: FakeGroup(1)}
        port_manager = mock.Mock(get_port_groups=lambda: dict(live))
        self.root_win = mock.Mock(main_win=self.root, toplevel_manager=mock.Mock(port_group_win=None),
                                  get_PH_mainGUI=lambda: mock.Mock(port_manager=port_manager))
        for patch in (mock.patch.object(POPT_CFG, 'get_portGroup_CFG', lambda: dict(groups)),
                      mock.patch.object(POPT_CFG, 'get_port_CFGs', lambda: dict(PORTS)),
                      mock.patch.object(POPT_CFG, 'get_guiCFG_language', lambda: self.lang)):
            patch.start()
            self.addCleanup(patch.stop)

    def build(self, width, height):
        from gui.portgroup import window as w
        win = w.PortGroupWin(self.root_win)
        win.geometry(f'{min(1060, width)}x{min(660, height - 60)}+0+0')
        for _ in range(3):
            win.update()
        return win

    def misfits(self):
        from gui.gui_classes import guiCL_fit
        style = ttk.Style(self.root)
        __import__('fit_themes').ready(style)          # GUI-2-101: awdark/awlight loaded
        theme0 = style.theme_use()
        rows = []
        try:
            for theme in [t for t in THEMES if t in style.theme_names()]:
                style.theme_use(theme)
                for lang in range(len(LANG_IND)):
                    self.lang = lang
                    for width, height in SIZES:
                        win = self.build(width, height)
                        for path in guiCL_fit.each_tab(win):
                            win.update()
                            rows += [(theme, lang, width, path, r) for r in guiCL_fit.overflow(win)]
                        win.destroy_win()
        finally:
            style.theme_use(theme0)
        return rows

    def test_fits(self):
        self.assertEqual(self.misfits(), [])

    def test_fits_with_ten_percent_wider_fonts(self):
        from gui.gui_classes import guiCL_fit
        sizes = {n: tkfont.nametofont(n).cget('size') for n in guiCL_fit.NAMED_FONTS}
        try:
            guiCL_fit.scale_fonts(self.root, 1.1)
            self.assertEqual(self.misfits(), [])
        finally:
            for name, size in sizes.items():
                tkfont.nametofont(name).configure(size=size)

    def test_advanced_values_on_their_own_tab(self):
        win = self.build(*SIZES[0])
        page = win.settings.adv_page
        self.assertIn(str(page), win.tabs.tabs())
        self.assertEqual(win.tabs.index(page), win.tabs.index(win.settings) + 1)
        for key in ('dedup_ms', 'echo_ms', 'tx_guard_ms'):
            self.assertTrue(str(win.settings.num_widgets[key]).startswith(str(page)), key)
        for key in ('hold_idle_s', 'best_window_min'):
            self.assertTrue(str(win.settings.num_widgets[key]).startswith(str(win.settings)), key)
        win.destroy_win()

    def test_tx_values_one_per_row(self):
        win = self.build(*SIZES[0])
        s = win.settings
        rows = [int(w.grid_info()['row']) for w in (s.mode_cb, s.fixed_cb, s.fallback_cb,
                                                     s.num_widgets['hold_idle_s'], s.num_widgets['best_window_min'])]
        self.assertEqual(len(set(rows)), 5)
        self.assertEqual({int(w.grid_info()['column']) for w in (s.mode_cb, s.fixed_cb, s.fallback_cb)}, {1})
        win.destroy_win()


if __name__ == '__main__':
    unittest.main()
