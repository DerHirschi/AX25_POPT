import cli  # noqa: F401  (import order: avoids circular imports)
"""Statistics window without cut widgets at 1280x720 and 1536x810 in all GUI languages, normal and with 10 %
wider fonts (Fehlerjagd 22.12.): every area and view of the port provider and a provider with many panels,
the overview and the audit area. The panel area scrolls on purpose (many panels, B-0400): its content is left
to it. No string of the window may lack its text in a language (the menu 'Data' did in CZ/PL/IT/RU/UA).
Invented calls and ports only."""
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
from test_statistics_port_provider import FakeMH, _port
from test_statistics_window_layout import ManyPanelsProvider

SIZES = ((1280, 720), (1536, 810))
LANG = 'gui.guiToplevelBase.POPT_CFG.get_guiCFG_language'


@unittest.skipUnless(os.environ.get('DISPLAY'), 'needs a display (xvfb-run)')
class TestStatWindowFits(unittest.TestCase):
    maxDiff = None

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
                                       get_PH_mainGUI=lambda: core)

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
        for lang in range(len(LANG_IND)):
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
