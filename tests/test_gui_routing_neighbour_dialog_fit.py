import cli  # noqa: F401  (import order: avoids circular imports)
"""PRP-135 (R82): the dialog 'Neighbour check ...' (gui/routing/neighbour_dialog.py) fits a screen of 1280x720 (and
so 1536x810) - not resizable, no scroll: every widget inside, the dialog not larger than the screen without its
title bar. Every GUI language, all 6 themes of the fit rule (fit_themes.ready), normal and 10 % wider fonts, with
eight ports and long call lists."""
import tkinter as tk
import tkinter.font as tkfont
import unittest
from tkinter import ttk
from unittest.mock import patch

from cfg.constant import LANG_IND
from tests.display_ok import display_ok

LANG = 'gui.routing.neighbour_dialog.POPT_CFG.get_guiCFG_language'
PORTS = {i: (f'PORT{i}AXIP', 'AXIP' if i % 2 else 'KISS') for i in range(8)}
CALLS = [f'MD{i}ABC-1{i}' for i in range(10)]
TITLE_BAR = 40           # px window decoration
SCREENS = ((1280, 720), (1536, 810))


def cfg():
    from core.routing.config import getNew_routing_cfg
    out = getNew_routing_cfg()
    out['reach'].update(exempt=list(CALLS), ports={3: False})
    out['stability'].update(quarantine=True, quarantine_calls=list(CALLS), sysop_pn=True)
    return out


@unittest.skipUnless(display_ok(), 'needs a display (xvfb-run)')
class TestNeighbourDialogFits(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            cls.root = tk.Tk()
        except tk.TclError:
            raise unittest.SkipTest('Tk not available')
        cls.root.withdraw()
        cls.style = ttk.Style(cls.root)
        cls.themes = list(__import__('fit_themes').ready(cls.style))
        cls.theme = cls.style.theme_use()

    @classmethod
    def tearDownClass(cls):
        cls.style.theme_use(cls.theme)
        cls.root.destroy()

    def misfits(self, editable=True):
        from gui.gui_classes import guiCL_fit
        from gui.routing.neighbour_dialog import NeighbourCheckDialog
        rows = []
        for theme in self.themes:
            self.style.theme_use(theme)
            for lang in range(len(LANG_IND)):
                with patch(LANG, return_value=lang):
                    dlg = NeighbourCheckDialog(self.root, cfg(), PORTS, lambda *_a: None, editable=editable)
                dlg.update_idletasks()
                width, height = dlg.winfo_reqwidth(), dlg.winfo_reqheight()
                dlg.geometry(f'{width}x{height}+0+0')
                for _ in range(2):
                    dlg.update()
                for screen_w, screen_h in SCREENS:
                    if width > screen_w or height > screen_h - TITLE_BAR:
                        rows.append((theme, lang, screen_w, 'size', width, height))
                rows += [(theme, lang, 'cut', r) for r in guiCL_fit.overflow(dlg)]
                dlg.destroy()
        return rows

    def test_the_themes_of_the_fit_rule(self):
        self.assertGreaterEqual(len(self.themes), 4)

    def test_fits(self):
        self.assertEqual(self.misfits(), [])

    def test_fits_read_only(self):
        self.assertEqual(self.misfits(editable=False), [])

    def test_fits_with_ten_percent_wider_fonts(self):
        from gui.gui_classes import guiCL_fit
        sizes = {n: tkfont.nametofont(n).cget('size') for n in guiCL_fit.NAMED_FONTS}
        try:
            guiCL_fit.scale_fonts(self.root, 1.1)
            self.assertEqual(self.misfits(), [])
        finally:
            for name, size in sizes.items():
                tkfont.nametofont(name).configure(size=size)


if __name__ == '__main__':
    unittest.main()
