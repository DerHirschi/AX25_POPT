import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""R49 (KOORDINATION, VERGABE): routing tab 'Route check' with the flap damping (NETROM-110) fits without a window
scroll: 1280x720 and 1536x810, +10 % fonts, 11 languages, all themes. Old finding of DEV-NetRom: the top band
(switches | limits | lock) was too wide at 1280 px in 8 of 11 languages, also at 1536 px in RU/UA.
Built as in the routing window: an area notebook with a sub notebook in a window of that size."""
import os
import time
import tkinter as tk
import tkinter.font as tkfont
import unittest
from tkinter import ttk
from unittest import mock

from cfg.constant import LANG_IND
from tests.test_gui_side_pages import _themes
from tests.display_ok import display_ok

LANG = 'gui.routing.tab_check.POPT_CFG.get_guiCFG_language'
SIZES = ((1280, 720), (1536, 810))


def _snap():
    now = time.time()
    flap = {'cfg': {'on': True, 'flaps': 3, 'window': 30, 'step': 60, 'factor': 2, 'factor_max': 16},
            'rows': [{'call': f'MD{n}XYZ', 'factor': 4} for n in range(1, 8)]}
    pairs = [{'dest': 'MD2ABC', 'nbr': 'MD3ABC', 'state': 'dead', 'fails': 3, 'since': now - 600,
              'last_check': now - 60, 'last': 'timeout', 'until': now + 600}]
    return {'check': {'flap': flap, 'cfg': {}, 'used': 1234, 'budget': 10000, 'sent': {'auto': 3, 'manual': 1},
                      'pause': None, 'next_auto': now + 300, 'pairs': pairs, 'manual': []}, 'peers': []}


class TestLockRangeInTooltip(unittest.TestCase):
    def test_every_lock_value_names_its_range(self):
        """ KOORDINATION (R49): the lock values lost their 'low…high' column, so their tooltip must name the
        range, in every language """
        from core.routing.config import CHECK_LIMITS
        from gui.routing.check_model import LOCK_LIMITS
        from gui.routing.param_tips import tip, check_key
        for key in LOCK_LIMITS:
            _default, low, high = CHECK_LIMITS[key]
            for lang in range(len(LANG_IND)):
                text = tip(check_key(key), lang)
                self.assertIn(f'{low}–{high}', text, (key, lang))


@unittest.skipUnless(display_ok(), 'needs a display (xvfb-run)')
class TestCheckTabFits(unittest.TestCase):
    maxDiff = 0
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as e:
            self.skipTest(f'no display: {e}')
        self.root.withdraw()

    def tearDown(self):
        self.root.destroy()

    def build(self, width, height):
        from gui.routing.tab_check import CheckTab
        top = tk.Toplevel(self.root)
        top.geometry(f'{width}x{height}+0+0')
        ttk.Label(top, text='status').pack(side=tk.BOTTOM, fill=tk.X, padx=6, pady=(0, 4))
        areas = ttk.Notebook(top)
        areas.pack(fill=tk.BOTH, expand=True, padx=4, pady=4)
        sub = ttk.Notebook(areas)
        areas.add(sub, text='Area')
        tab = CheckTab(sub, mock.MagicMock())
        sub.add(tab, text='Tab')
        try:
            tab.update_snapshot(_snap())
        except Exception:           # noqa: BLE001 - the fit is what counts here, the snapshot only fills texts
            pass
        for _ in range(3):
            top.update()
        return top, tab

    def misfits(self):
        from gui.gui_classes import guiCL_fit
        rows = []
        for theme in _themes(self.root):
            _style = ttk.Style(self.root)
            __import__('fit_themes').ready(_style)          # GUI-2-101: awdark/awlight loaded
            _style.theme_use(theme)
            for lang in range(len(LANG_IND)):
                with mock.patch(LANG, return_value=lang):
                    for width, height in SIZES:
                        top, tab = self.build(width, height)
                        rows += [(theme, lang, width, r) for r in guiCL_fit.overflow(top)]
                        top.destroy()
        return rows

    def check(self):
        rows = self.misfits()
        self.assertEqual(rows, [], '\n'.join(f'{t} lang {lang} {w}px: {r[0][-70:]} {r[1]}x{r[2]}'
                                             for t, lang, w, r in rows))

    def test_fits(self):
        self.check()

    def test_fits_with_ten_percent_wider_fonts(self):
        from gui.gui_classes import guiCL_fit
        sizes = {n: tkfont.nametofont(n).cget('size') for n in guiCL_fit.NAMED_FONTS}
        try:
            guiCL_fit.scale_fonts(self.root, 1.1)
            self.check()
        finally:
            for name, size in sizes.items():
                tkfont.nametofont(name).configure(size=size)


if __name__ == '__main__':
    unittest.main()
