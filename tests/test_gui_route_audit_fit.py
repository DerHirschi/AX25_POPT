import cli  # noqa: F401  (import order: avoids circular imports)
"""Route audit window without cut widgets at 1280x720 and 1536x810, normal and with 10 % wider fonts, in all
GUI languages (GUI-2>STATISTIK-1: the top bar was 37 px too wide in FR with +10 %; the export now sits in the
row of the sub tabs). Areas: overview, the AX.25 routes and the suggestions (R6). Invented calls only."""
import os
import tkinter as tk
import tkinter.font as tkfont
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from cfg.constant import LANG_IND
from core.statistics.hub import StatisticsHub
from tests.test_route_audit import FakeMH, provider

SIZES = ((1280, 720), (1536, 810))
THEMES = ('default', 'clam', 'alt', 'classic')     # built in (GUI-2>STATISTIK-2: the themes need more room)
LANG = 'gui.guiToplevelBase.POPT_CFG.get_guiCFG_language'


@unittest.skipUnless(os.environ.get('DISPLAY'), 'needs a display (xvfb-run)')
class TestRouteAuditFits(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        try:
            cls.root = tk.Tk()
        except tk.TclError:
            raise unittest.SkipTest('Tk not available')
        cls.root.withdraw()
        cls.hub = StatisticsHub(None, factories=())
        cls.hub.register(provider(FakeMH()))
        core = SimpleNamespace(get_statistics=lambda: cls.hub)
        cls.root_win = SimpleNamespace(main_win=cls.root, toplevel_manager=SimpleNamespace(),
                                       get_PH_mainGUI=lambda: core)

    @classmethod
    def tearDownClass(cls):
        cls.hub.stop(timeout=2.0)
        cls.root.destroy()

    def misfits(self, sizes=SIZES):
        from gui.gui_classes import guiCL_fit
        from gui.route_audit.window import RouteAuditWindow
        rows = []
        for lang in range(len(LANG_IND)):
            with patch(LANG, return_value=lang):
                win = RouteAuditWindow(self.root_win)
                try:
                    for width, height in sizes:
                        win.geometry(f'{width}x{height}+0+0')
                        for area in win._nav.get_children(''):
                            win._nav.selection_set(area)
                            for _ in range(3):
                                win.update()
                            rows += [(lang, width, area, r) for r in guiCL_fit.overflow(win)]
                finally:
                    win.destroy_win()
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

    def test_fits_in_builtin_themes_with_wider_fonts(self):
        # GUI-2 fit audit R42: status line +11 px (default, +10 %), +25 px in other themes at 1280x720
        from tkinter import ttk
        from gui.gui_classes import guiCL_fit
        style = ttk.Style(self.root)
        theme0 = style.theme_use()
        sizes = {n: tkfont.nametofont(n).cget('size') for n in guiCL_fit.NAMED_FONTS}
        rows = []
        try:
            guiCL_fit.scale_fonts(self.root, 1.1)
            for theme in [t for t in THEMES if t in style.theme_names()]:
                style.theme_use(theme)
                rows += [(theme,) + r for r in self.misfits(sizes=SIZES[:1])]
        finally:
            style.theme_use(theme0)
            for name, size in sizes.items():
                tkfont.nametofont(name).configure(size=size)
        self.assertEqual(rows, [])


if __name__ == '__main__':
    unittest.main()
