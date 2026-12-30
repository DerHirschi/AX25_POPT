import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""
B22 fit (rule KOORDINATION>USERDB-132): the game invitation in the heading row of the User-DB window costs no
height and cuts nothing, in all 11 languages x every theme with 10 % wider fonts: per theme and language the
window with the line shown is as tall as without it and has no fit row or scroll bar more. (The window without it
was 10 px over 690 in one case already - reported as a finding of its own, not B22.)
"""
import tkinter as tk
import tkinter.font as tkfont
from tkinter import ttk
from unittest import mock

from cfg.popt_config import POPT_CFG
from tests import test_gui_userdb_mh_fit as fx
from tests.settings_fit_base import all_langs


class TestGameInviteFit(fx.TestUserDBAndMHFit):
    def _open(self, level):
        from gui.UserDB.guiUserDB import UserDB
        win = UserDB(self.rw)
        self.root.update()
        win._show_game_invite(level)
        self.root.update()
        return win

    def test_all_languages_all_themes(self):
        from gui.gui_classes import guiCL_fit
        style = ttk.Style(self.root)
        themes = __import__('fit_themes').ready(style)
        theme0 = style.theme_use()
        sizes = {}
        for font in guiCL_fit.NAMED_FONTS:
            try:
                sizes[font] = tkfont.Font(root=self.root, name=font, exists=True).cget('size')
            except tk.TclError:
                continue
        bad, worst = [], 0
        try:
            guiCL_fit.scale_fonts(self.root, 1.1)
            for theme in themes:
                style.theme_use(theme)
                for lang in all_langs():
                    seen = {}
                    for level in ('off', 'pn'):
                        with mock.patch.object(POPT_CFG, 'get_guiCFG_language', return_value=lang):
                            win = self._open(level)
                            try:
                                if level == 'pn':
                                    self.assertTrue(win._game_frame.winfo_ismapped(), (theme, lang))
                                rows = {guiCL_fit.fit_line('userdb', r) for r in guiCL_fit.fit_report(win)}
                                rows |= {('scroll', str(r['where'])) for r in guiCL_fit.scroll_report(win)
                                         if r['scrolls']}
                                seen[level] = (win.winfo_reqheight(), rows)
                            finally:
                                self._close(win)
                    grown = seen['pn'][0] - seen['off'][0]
                    worst = max(worst, grown)
                    if grown > 0 or seen['pn'][1] - seen['off'][1]:
                        bad.append((theme, lang, grown, sorted(seen['pn'][1] - seen['off'][1])))
        finally:
            style.theme_use(theme0)
            for font, size in sizes.items():
                tkfont.Font(root=self.root, name=font, exists=True).configure(size=size)
        print(f'[B22 fit] {len(themes)} themes x {len(all_langs())} languages, the line adds {worst} px at most')
        self.assertEqual([], bad)


for _name in [n for n in dir(fx.TestUserDBAndMHFit) if n.startswith('test_')]:
    setattr(TestGameInviteFit, _name, None)
