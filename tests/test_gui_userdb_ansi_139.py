import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""
USERDB-139: the ANSI choice (auto / yes / no) in the info block of the User-DB window - shows the stored value,
saves the chosen one; fit: in all 11 languages x every theme with 10 % wider fonts the row costs no height and adds
no fit row or scroll bar (below the language, in a row the counts open anyway). Calls invented (MD<n>xxx), temp data dir.
"""
import sys
import tkinter as tk
import tkinter.font as tkfont
from tkinter import ttk
from unittest import mock

from cfg.popt_config import POPT_CFG
from tests import test_gui_userdb_look as look
from tests import test_gui_userdb_mh_fit as fx
from tests.settings_fit_base import all_langs


class TestAnsiRow(look._Base):
    def make(self):
        from gui.UserDB.guiUserDB import UserDB
        return self.open(lambda: UserDB(self.rw))

    def test_shows_and_saves(self):
        from fnc.str_fnc import get_strTab
        win = self.make()
        item = win._tree.get_children()[1]
        call = str(win._tree.item(item, 'values')[0])
        self.udb.db[call].ansi = 'yes'
        win._tree.selection_set([item])
        self.root.update()
        self.rw.ui_collector.drain()
        self.root.update()
        self.assertEqual(call, win.current_ent.call_str)
        self.assertEqual(get_strTab('udb_ansi_yes', 0), win._ansi_var.get())
        win._ansi_var.set(get_strTab('udb_ansi_no', 0))
        win._save_all()
        self.rw.ui_collector.drain()
        self.root.update()
        self.assertEqual('no', self.udb.db[call].ansi)


def _no_desktop(root) -> bool:
    """ Windows service session (session 0, berichte WIN_SESSION0_R82): no window is ever mapped - sizes say nothing """
    if sys.platform != 'win32':
        return False
    probe = tk.Toplevel(root)
    try:
        ttk.Label(probe, text='x').pack()
        root.update()
        return not probe.winfo_ismapped()
    finally:
        probe.destroy()


class TestAnsiFit(fx.TestUserDBAndMHFit):
    def test_all_languages_all_themes(self):
        if _no_desktop(self.root):
            self.skipTest('Windows service session: nothing mapped')
        from gui.gui_classes import guiCL_fit
        from gui.UserDB.guiUserDB import UserDB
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
                    for shown in (False, True):
                        with mock.patch.object(POPT_CFG, 'get_guiCFG_language', return_value=lang):
                            win = UserDB(self.rw)
                            try:
                                if not shown:
                                    for w in win._ansi_row:
                                        w.grid_forget()
                                self.root.update()
                                rows = {guiCL_fit.fit_line('userdb', r) for r in guiCL_fit.fit_report(win)}
                                rows |= {('scroll', str(r['where'])) for r in guiCL_fit.scroll_report(win)
                                         if r['scrolls']}
                                seen[shown] = (win.winfo_reqheight(), win.winfo_reqwidth(), rows)
                            finally:
                                self._close(win)
                    grown = max(seen[True][0] - seen[False][0], seen[True][1] - seen[False][1])
                    worst = max(worst, grown)
                    if grown > 0 or seen[True][2] - seen[False][2]:
                        bad.append((theme, lang, grown, sorted(seen[True][2] - seen[False][2])))
        finally:
            style.theme_use(theme0)
            for font, size in sizes.items():
                tkfont.Font(root=self.root, name=font, exists=True).configure(size=size)
        print(f'[ANSI fit] {len(themes)} themes x {len(all_langs())} languages, the row adds {worst} px at most')
        self.assertEqual([], bad)


for _name in [n for n in dir(fx.TestUserDBAndMHFit) if n.startswith('test_')]:
    setattr(TestAnsiFit, _name, None)
