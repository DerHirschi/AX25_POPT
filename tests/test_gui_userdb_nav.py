""" GUI-121 (KOORDINATION, user 22.12.): the user DB window shows its seven pages in the left column of the settings
window (settings_nav.NavNotebook) instead of top tabs. Default theme: test_gui_userdb_mh_fit (DEV-UserDB, 11
languages, +10 %); here the other built-in themes, both rooms, 11 languages, 1.0 and +10 %. """
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import tkinter as tk
import tkinter.font as tkfont
import unittest
from tkinter import ttk
from unittest import mock

from cfg.popt_config import POPT_CFG
from gui.settings.settings_nav import NavNotebook
from tests.test_gui_userdb_mh_fit import FACTORS, LANGS, TestUserDBAndMHFit

THEMES = ('clam', 'alt', 'classic')


class TestUserDBNav(TestUserDBAndMHFit):
    def window(self):
        from gui.UserDB.guiUserDB import UserDB
        win = UserDB(self.rw)
        self.addCleanup(self._close, win)
        win.update_idletasks()
        return win

    def test_left_column_seven_pages(self):
        win = self.window()
        nav = win._page_nav
        self.assertIsInstance(nav, NavNotebook)
        texts = [nav.tab(t, 'text') for t in nav.tabs()]
        self.assertEqual(len(texts), 7)
        self.assertEqual(texts[0], win._getTabStr('main_page').strip())
        self.assertEqual(texts[-1], win._getTabStr('connection_history').strip())
        nav.select(2)
        self.assertEqual(nav.index('current'), 2)

    def test_fits_in_the_themes(self):
        from gui.gui_classes import guiCL_fit
        sizes = {n: tkfont.nametofont(n).cget('size') for n in guiCL_fit.NAMED_FONTS}
        style = ttk.Style(self.root)
        theme0 = style.theme_use()
        bad = []
        try:
            for theme in [t for t in THEMES if t in style.theme_names()]:
                style.theme_use(theme)
                for factor in FACTORS:
                    for name, size in sizes.items():
                        tkfont.nametofont(name).configure(size=size)
                    guiCL_fit.scale_fonts(self.root, factor)
                    for lang in LANGS:
                        with mock.patch.object(POPT_CFG, 'get_guiCFG_language', return_value=lang):
                            win = self.window()
                            bad += [(theme, factor, lang, guiCL_fit.fit_line('userdb', r))
                                    for r in guiCL_fit.fit_report(win)
                                    if '.!gui_prp_rights.' not in r['where']]   # DEV-Rechte's grid, own test
                            self._close(win)
        finally:
            style.theme_use(theme0)
            for name, size in sizes.items():
                tkfont.nametofont(name).configure(size=size)
        self.assertEqual(bad, [], bad[:6])


for _name in [n for n in vars(TestUserDBAndMHFit) if n.startswith('test_')]:
    setattr(TestUserDBNav, _name, None)          # the parent's cases run in their own module
del TestUserDBAndMHFit

if __name__ == '__main__':
    unittest.main()
