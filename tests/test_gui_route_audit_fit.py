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
from tests.stats_facade_fake import stats_facade

SIZES = ((1280, 720), (1536, 810))
from fit_themes import THEMES  # noqa: E402  built in + awdark/awlight where the host has awthemes (GUI-2-101)
from tests.display_ok import display_ok
LANG = 'gui.guiToplevelBase.POPT_CFG.get_guiCFG_language'


class TestRoutesFromPlain(unittest.TestCase):
    """ R64: stats.cached 'routes' is a Table at the hub (provider.routes); FacadeHub rebuilds it, else the route
        audit window (getattr(table, 'rows')) showed no route over the facade """

    def test_routes_table(self):
        from core.statistics.stats_ui_port import to_plain
        from core.statistics.types import Table
        from gui.plots.statistic.facade_hub import from_plain
        got = from_plain('routes', to_plain(Table('routes', [['MD1AAA', 1], ['MD2BBB', 2]])))
        self.assertIsInstance(got, Table)
        self.assertEqual(got.rows, [['MD1AAA', 1], ['MD2BBB', 2]])
        self.assertIsNone(from_plain('routes', None))

    def test_suggestions_with_attributes(self):
        """ the window reads sug.id, sug.risk ... of core/route_audit Suggestion objects """
        from core.route_audit.rules import Suggestion
        from core.statistics.stats_ui_port import to_plain
        from gui.plots.statistic.facade_hub import from_plain
        sug = Suggestion('A3|ax25|MD2DIG', 'ax25', 'A3', 'ra_s_a3', {'digi': 'MD2DIG'}, 'ra_s_a3_reason', {},
                         'ra_s_a3_benefit', 'low', since=5.0)
        got = from_plain('suggestions', to_plain({'time': 1.0, 'open': [sug], 'hidden': [], 'counts': {'low': 1}}))
        self.assertEqual((got['open'][0].id, got['open'][0].risk, got['open'][0].since), (sug.id, 'low', 5.0))
        self.assertEqual((got['hidden'], got['counts'], got['time']), ([], {'low': 1}, 1.0))
        self.assertIsNone(from_plain('suggestions', None))


@unittest.skipUnless(display_ok(), 'needs a display (xvfb-run)')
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
        cls.core = core = SimpleNamespace(get_statistics=lambda: cls.hub)
        # R64 S2: the window takes the hub over the facade stats.* (FacadeHub), never the live core
        cls.root_win = SimpleNamespace(main_win=cls.root, toplevel_manager=SimpleNamespace(),
                                       get_ui_client=lambda: stats_facade(core),
                                       get_PH_mainGUI=lambda: cls.fail(cls, 'live core asked'))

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

    def shown(self, win, timeout=10.0):
        """ the route rows the window shows once every request is answered (the hub thread works meanwhile) """
        import time
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            win.update()
            if win.model is not None and not win._pending and win._rows:
                break
            time.sleep(0.02)
        tree = win._table.tree
        return [list(tree.item(i, 'values')) for i in tree.get_children('')]

    def test_same_routes_over_the_facade(self):
        """ R64 S2: the AX.25 routes table over FacadeHub (stats.*) shows what the live StatisticsHub showed """
        from gui.route_audit.window import RouteAuditWindow
        got = {}
        for name, hub in (('live', self.hub), ('facade', None)):
            win = RouteAuditWindow(self.root_win, hub=hub)
            try:
                areas = [a for a in win._nav.get_children('') if a not in ('overview', 'suggestions')]
                self.assertTrue(areas, win._nav.get_children(''))
                win._nav.selection_set(areas[0])
                rows = self.shown(win)
                tree = win._table.tree
                tree.selection_set(tree.get_children('')[0])           # the chain and connects of one route
                detail = []
                for _ in range(200):
                    win.update()
                    detail = [list(win._detail.tree.item(i, 'values')) for i in win._detail.tree.get_children('')]
                    if detail and not win._pending:
                        break
                    __import__('time').sleep(0.02)
                chain = [w.cget('text') for w in win._chain.winfo_children()]
                got[name] = (rows, detail, chain)
            finally:
                win.destroy_win()
        self.assertTrue(all(got['live']), got['live'])
        self.assertEqual(got['facade'], got['live'])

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
        __import__('fit_themes').ready(style)          # GUI-2-101: awdark/awlight loaded
        theme0 = style.theme_use()
        sizes = {n: tkfont.nametofont(n).cget('size') for n in guiCL_fit.NAMED_FONTS}
        rows = []
        try:
            guiCL_fit.scale_fonts(self.root, 1.1)
            for theme in list(__import__('fit_themes').ready(style)):
                style.theme_use(theme)
                # KOORDINATION>GUI-2-175 (R82): both rooms - the Lagebild filter row was 48 px too wide in classic
                rows += [(theme,) + r for r in self.misfits()]
        finally:
            style.theme_use(theme0)
            for name, size in sizes.items():
                tkfont.nametofont(name).configure(size=size)
        self.assertEqual(rows, [])

    def test_lagebild_filter_row_rest(self):
        """ GUI-2-175: the smallest width left in the Lagebild filter row of the pane over every language and theme
            at 1280 px, fonts +10 % (FIT-REST in the log); at least 8 px """
        import sys
        from tkinter import ttk
        from gui.gui_classes import guiCL_fit
        from gui.route_audit.window import RouteAuditWindow
        style = ttk.Style(self.root)
        themes = list(__import__('fit_themes').ready(style))
        theme0 = style.theme_use()
        sizes = {n: tkfont.nametofont(n).cget('size') for n in guiCL_fit.NAMED_FONTS}
        rests = []
        try:
            guiCL_fit.scale_fonts(self.root, 1.1)
            for theme in themes:
                style.theme_use(theme)
                for lang in range(len(LANG_IND)):
                    with patch(LANG, return_value=lang):
                        win = RouteAuditWindow(self.root_win)
                        try:
                            win.geometry('1280x720+0+0')
                            win._nav.selection_set('net_lagebild')
                            for _ in range(3):
                                win.update()
                            row = _find(win, 'lagebildwinframe').filter_row
                            rests.append((row.winfo_width() - row.winfo_reqwidth(), theme, lang))
                        finally:
                            win.destroy_win()
        finally:
            style.theme_use(theme0)
            for name, size in sizes.items():
                tkfont.nametofont(name).configure(size=size)
        rest = min(rests)
        print(f'\nFIT-REST route audit > Lagebild filter row: tightest rest {rest[0]} px wide ({rest[1]}, lang '
              f'{rest[2]}, 1280)', file=sys.stderr)
        self.assertGreaterEqual(rest[0], 8, sorted(rests)[:5])


def _find(widget, name):
    """ the first widget under widget whose last path part contains name """
    stack = [widget]
    while stack:
        w = stack.pop()
        if name in str(w).split('.')[-1]:
            return w
        stack += w.winfo_children()
    raise LookupError(name)


if __name__ == '__main__':
    unittest.main()
