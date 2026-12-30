import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""E12.58 follow-up (R83): the User-DB window with an own call in the rights tab ('blocked' greyed out) fits
1280x720 and 1536x810 in all eleven languages and every theme (fit_themes: default, clam, alt, classic, awdark,
awlight), normal and 10 % wider fonts, no form scroll bar. The stand-ins of test_gui_userdb_mh_fit; calls invented
(MD<n>xxx). One method per theme (blocks of a few minutes)."""
import tkinter as tk
import unittest
from tkinter import ttk
from unittest import mock

from cfg.popt_config import POPT_CFG
from cfg_tmpdir import TmpDataDirMixin
import test_gui_userdb_mh_fit as F

OWN = 'MD1ABX'
THEMES = ('default', 'clam', 'alt', 'classic', 'awdark', 'awlight')


class OwnCallFit(TmpDataDirMixin, unittest.TestCase):
    _close = staticmethod(F.TestUserDBAndMHFit._close)
    _fit = F.TestUserDBAndMHFit._fit

    def setUp(self):
        super().setUp()
        try:
            self.root = tk.Tk()
        except tk.TclError as ex:
            self.skipTest(f'no display: {ex}')
        self.addCleanup(self.root.destroy)
        from gui.MapView import tkMapView_override as mv
        for p in (mock.patch.object(mv, 'shared_cache', lambda: F._NoTiles()),
                  mock.patch.object(POPT_CFG, 'get_stat_CFG_keys', return_value=[OWN])):
            p.start()
            self.addCleanup(p.stop)
        from UserDB.UserDBmain import UserDB
        self.udb = UserDB()
        F.fill_userdb(self.udb)
        self.rw = F.root_win(self.root, self.udb, F.make_mh())

    def make(self):
        from gui.UserDB.guiUserDB import UserDB
        win = UserDB(self.rw)
        win._select_entry_fm_key(OWN)
        win._rights_tab.on_entry_selected()         # as a click in the list does it
        return win

    def test_box_greyed_out(self):
        win = self.make()
        try:
            self.assertEqual(str(win._rights_tab._blocked_check.cget('state')), 'disabled')
        finally:
            self._close(win)

    def _theme(self, theme):
        style = ttk.Style(self.root)
        ready = __import__('fit_themes').ready(style)
        if theme not in ready:
            self.skipTest(f'theme {theme} not on this host')
        theme0 = style.theme_use()
        style.theme_use(theme)
        try:
            self._fit(f'userdb_own_{theme}', self.make)
        finally:
            style.theme_use(theme0)


for _t in THEMES:
    setattr(OwnCallFit, f'test_fit_{_t}', lambda self, t=_t: self._theme(t))


if __name__ == '__main__':
    unittest.main()
