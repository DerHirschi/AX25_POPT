import cli  # noqa: F401  (import order: avoids circular imports)
"""Statistics window without cut widgets at 1280x720 and 1536x810 in all GUI languages, normal and with 10 %
wider fonts (Fehlerjagd 22.12.): every area and view of the port provider and a provider with many panels,
the overview and the audit area. The panel area scrolls on purpose (many panels, B-0400): its content is left
to it. No string of the window may lack its text in a language (the menu 'Data' did in CZ/PL/IT/RU/UA).
Invented calls and ports only.
Split into PARTS modules (KOORDINATION>GUI-2-61): the window tests by language, the overview by font scale and
theme; this one runs part 1, test_statistics_window_fit_p2 ... _p4 the others, see fit_parts."""
import logging
import os
import time
import tkinter as tk
import tkinter.font as tkfont
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from cfg.constant import LANG_IND
from core.statistics.hub import StatisticsHub
from core.statistics.port_provider import PortStatProvider
from core.statistics.provider import StatProvider
from core.statistics.types import Kpi
from fit_parts import check_parts, part
from test_statistics_port_provider import FakeMH, _port
from test_statistics_window_layout import ManyPanelsProvider
from stats_facade_fake import stats_facade

SIZES = ((1280, 720), (1536, 810))
from fit_themes import THEMES  # noqa: E402  built in + awdark/awlight where the host has awthemes (GUI-2-101)
from tests.display_ok import display_ok
LONG_LANGS = ('CZ', 'PT', 'IT', 'RU', 'FR')        # longest texts in the GUI-2 fit audit R42
LANG = 'gui.guiToplevelBase.POPT_CFG.get_guiCFG_language'
PARTS = 4


@unittest.skipUnless(display_ok(), 'needs a display (xvfb-run)')
class TestStatWindowFits(unittest.TestCase):
    maxDiff = None
    PART = (0, PARTS)       # the _p<n> modules run the other parts

    @classmethod
    def setUpClass(cls):
        try:
            cls.root = tk.Tk()
        except tk.TclError:
            raise unittest.SkipTest('Tk not available')
        cls.root.withdraw()
        cls.hub = StatisticsHub(None, factories=())
        mh = FakeMH()
        mh.heard_calls_since = MagicMock(return_value={'MD1AAA', 'MD2BBB'})
        cls.hub.register(PortStatProvider(lambda: mh, lambda: {0: _port('DW 1200'), 1: _port('AXIP')},
                                          get_port_cfgs=lambda: {0: {'parm_baud': 1200}, 1: {'parm_baud': 9600}}))
        cls.hub.register(ManyPanelsProvider())
        core = SimpleNamespace(get_statistics=lambda: cls.hub)
        cls.root_win = SimpleNamespace(main_win=cls.root, toplevel_manager=SimpleNamespace(),
                                       get_PH_mainGUI=lambda: core,
                                       get_ui_client=lambda: stats_facade(core))

    @classmethod
    def tearDownClass(cls):
        cls.hub.stop(timeout=2.0)
        cls.root.destroy()

    def pump(self, win, timeout=3.0):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            self.root.update()
            if not win._pending:
                break
            time.sleep(0.02)
        for _ in range(3):
            self.root.update()

    def misfits(self, sizes=SIZES):
        from gui.gui_classes import guiCL_fit
        from gui.plots.statistic.window import StatWindow
        rows = []
        for lang in part(range(len(LANG_IND)), self.PART):
            with patch(LANG, return_value=lang):
                win = StatWindow(self.root_win)
                try:
                    targets = [(a['id'], v['id']) for a in win.model.nav() if a['available']
                               for v in (a['views'] or [{'id': ''}])]
                    for width, height in sizes:
                        win.geometry(f'{width}x{height}+0+0')
                        for area, view in targets:
                            self.assertTrue(win.model.select(area, view), (area, view))
                            self.pump(win)
                            rows += [(lang, width, area, view, r) for r in guiCL_fit.overflow(win)
                                     if '.!scrollarea' not in str(r[0])]
                finally:
                    win.destroy_win()
        return rows

    def test_fits(self):
        texts = _NoText()
        logging.getLogger('PoPT').addHandler(texts)
        try:
            rows = self.misfits()
        finally:
            logging.getLogger('PoPT').removeHandler(texts)
        self.assertEqual(rows, [])
        self.assertEqual(sorted(set(texts.lines)), [])

    def test_fits_with_ten_percent_wider_fonts(self):
        from gui.gui_classes import guiCL_fit
        sizes = {n: tkfont.nametofont(n).cget('size') for n in guiCL_fit.NAMED_FONTS}
        try:
            guiCL_fit.scale_fonts(self.root, 1.1)
            self.assertEqual(self.misfits(sizes=SIZES[:1]), [])
        finally:
            for name, size in sizes.items():
                tkfont.nametofont(name).configure(size=size)


class ManyKpisProvider(StatProvider):
    """ one area with as many KPIs as all areas of the real app together (overview: 40 tiles) """
    id = 'kpimany'
    title_key = 'stat_area_ports'
    order = 90

    def kpis(self, start, end):
        return [Kpi(f'k{i}', 'stat_k_busy_max', 1234.5 * i, unit='count') for i in range(40)]


@unittest.skipUnless(display_ok(), 'needs a display (xvfb-run)')
class TestOverviewFitsInThemes(unittest.TestCase):
    PART = (0, PARTS)       # the _p<n> modules run the other parts
    """ GUI-2 fit audit R42: the overview with the KPIs of all areas was 91 px too high at 1280x720 (default),
    up to 214 px in clam; now the KPIs become a list when the tiles do not fit """

    @classmethod
    def setUpClass(cls):
        try:
            cls.root = tk.Tk()
        except tk.TclError:
            raise unittest.SkipTest('Tk not available')
        cls.root.withdraw()
        cls.hub = StatisticsHub(None, factories=())
        cls.hub.register(ManyKpisProvider())
        core = SimpleNamespace(get_statistics=lambda: cls.hub)
        cls.root_win = SimpleNamespace(main_win=cls.root, toplevel_manager=SimpleNamespace(),
                                       get_PH_mainGUI=lambda: core,
                                       get_ui_client=lambda: stats_facade(core))

    @classmethod
    def tearDownClass(cls):
        cls.hub.stop(timeout=2.0)
        cls.root.destroy()

    def overview(self, lang, width, height):
        from gui.plots.statistic.window import StatWindow
        from gui.plots.statistic.model import OVERVIEW
        with patch(LANG, return_value=lang):
            win = StatWindow(self.root_win)
        win.geometry(f'{width}x{height}+0+0')
        win.model.select(OVERVIEW, '')
        end = time.monotonic() + 3.0
        while time.monotonic() < end:
            self.root.update()
            if not win._pending and win._tiles.tiles:
                break
            time.sleep(0.02)
        for _ in range(3):
            self.root.update()
        return win

    def test_overview_fits_in_builtin_themes(self):
        from tkinter import ttk
        from gui.gui_classes import guiCL_fit
        style = ttk.Style(self.root)
        __import__('fit_themes').ready(style)          # GUI-2-101: awdark/awlight loaded
        theme0 = style.theme_use()
        sizes = {n: tkfont.nametofont(n).cget('size') for n in guiCL_fit.NAMED_FONTS}
        rows, modes = [], set()
        langs = [LANG_IND[k] for k in LONG_LANGS if k in LANG_IND]
        try:
            combos = part([(s, t) for s in (1.0, 1.1) for t in __import__('fit_themes').ready(style)], self.PART)
            for scale, theme in combos:
                for name, size in sizes.items():        # scale_fonts multiplies: from the sizes at start
                    tkfont.nametofont(name).configure(size=size)
                guiCL_fit.scale_fonts(self.root, scale)
                style.theme_use(theme)
                for lang in langs:
                    for width, height in SIZES:
                        win = self.overview(lang, width, height)
                        try:
                            self.assertEqual(len(win._tiles.tiles), 40)
                            modes.add(win._tiles._list is not None)
                            rows += [(scale, theme, lang, width, r) for r in guiCL_fit.overflow(win)]
                        finally:
                            win.destroy_win()
        finally:
            style.theme_use(theme0)
            for name, size in sizes.items():
                tkfont.nametofont(name).configure(size=size)
        self.assertEqual(rows, [])
        self.assertIn(True, modes)                  # 40 KPIs: the list was used at least at 1280x720
        self.assertTrue(combos)

    def test_few_kpis_stay_tiles(self):
        if self.PART[0]:
            self.skipTest('runs in part 1 only')
        win = self.overview(LANG_IND['DE'], 1536, 810)
        try:
            win._tiles.set_data([('kpimany', Kpi('a', 'stat_k_busy_max', 1.0))])
            self.root.update()
            self.assertIsNone(win._tiles._list)
            self.assertEqual(len(win._tiles._frames), 1)
        finally:
            win.destroy_win()


class TestParts(unittest.TestCase):
    def test_all_parts_there(self):
        check_parts(self, 'test_statistics_window_fit', PARTS)


class _NoText(logging.Handler):
    """ collects 'String table: key ... has no text' warnings """
    def __init__(self):
        super().__init__(logging.WARNING)
        self.lines = []

    def emit(self, record):
        msg = record.getMessage()
        if 'has no text' in msg:
            self.lines.append(msg)


if __name__ == '__main__':
    unittest.main()
