import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""NETX 3.5.1 (KOORDINATION>CORE-240 full fit): the Lagebild of the route audit window with the new switch
"gemeldet von" in its filter row - every language x every theme, fonts +10 %, in the rooms of the settings fit
(1280x720 and 1536x810 minus the navigation column and the bars). Nothing cut, no scroll bar of the form; the
smallest rest of the two bars is printed for the report (FIT_REST lines)."""
import unittest
from tkinter import ttk
from unittest.mock import MagicMock, patch

import settings_fit_base as base
from settings_fit_base import PageFitTest, all_langs
from fit_themes import THEMES, ready as themes_ready


def _page():
    from gui.netmap.frames import LagebildWinFrame
    return LagebildWinFrame


class TestLagebildFit(PageFitTest):
    def prepare(self, page):
        page.rep_var.set(True)
        page.legend_var.set(False)

    def test_fits_wider_fonts_in_every_theme(self):
        with patch('gui.guiMain.ui_access.core_query_async', return_value=0):
            self.assertFitsWiderFonts(_page(), owner=MagicMock(), prepare=self.prepare, langs=all_langs(),
                                      themes=THEMES)

    def test_fit_rest_of_the_bars(self):
        """ the smallest width left in the two bars (view/mode bar, filter row) over all languages and themes """
        from cfg.popt_config import POPT_CFG
        from gui.gui_classes import guiCL_fit
        import tkinter.font as tkfont
        sizes = {n: tkfont.nametofont(n).cget('size') for n in guiCL_fit.NAMED_FONTS}
        style = ttk.Style(self.root)
        theme0 = style.theme_use()
        worst = None
        try:
            guiCL_fit.scale_fonts(self.root, 1.1)
            with patch('gui.guiMain.ui_access.core_query_async', return_value=0):
                for theme in [t for t in THEMES if t in themes_ready(style)]:
                    style.theme_use(theme)
                    for lang in all_langs():
                        with patch.object(POPT_CFG, 'get_guiCFG_language', return_value=lang):
                            for width, height in base.ROOMS:
                                top, page = self.build(_page(), width, height, MagicMock())
                                self.prepare(page)
                                top.update()
                                for bar in [c for c in page.pack_slaves() if isinstance(c, ttk.Frame)][:2]:
                                    rest = bar.winfo_width() - bar.winfo_reqwidth()
                                    if worst is None or rest < worst[0]:
                                        worst = (rest, theme, lang, width)
                                top.destroy()
        finally:
            style.theme_use(theme0)
            for name, size in sizes.items():
                tkfont.nametofont(name).configure(size=size)
        print(f'\nFIT_REST lagebild bars: {worst[0]} px (theme {worst[1]}, lang {worst[2]}, room {worst[3]})')
        self.assertGreaterEqual(worst[0], 0)


if __name__ == '__main__':
    unittest.main()
