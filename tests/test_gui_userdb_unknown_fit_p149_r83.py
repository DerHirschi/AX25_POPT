import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""P149 (R83, user finding): the User-DB window opened for a call without entry shows an empty form and the hint
'<call> is not in the user DB' in the heading row (no extra row) - it fits 1280x720 and 1536x810 in all eleven languages and every theme (fit_themes:
default, clam, alt, classic, awdark, awlight), normal and 10 % wider fonts, no form scroll bar. The stand-ins of
test_gui_userdb_mh_fit; calls invented (MD<n>xxx). One method per theme (blocks of a few minutes)."""
import tkinter as tk
import unittest
from tkinter import ttk
from unittest import mock

from cfg_tmpdir import TmpDataDirMixin
import test_gui_userdb_mh_fit as F

KNOWN = 'MD0AAX'            # an entry of fill_userdb (its first)
UNKNOWN = 'MD9ZZZ-15'       # longest form of a call: no entry, no base entry
THEMES = ('default', 'clam', 'alt', 'classic', 'awdark', 'awlight')


class UnknownCallFit(TmpDataDirMixin, unittest.TestCase):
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
        p = mock.patch.object(mv, 'shared_cache', lambda: F._NoTiles())
        p.start()
        self.addCleanup(p.stop)
        from UserDB.UserDBmain import UserDB
        self.udb = UserDB()
        F.fill_userdb(self.udb)
        self.rw = F.root_win(self.root, self.udb, F.make_mh())

    def make(self, first=KNOWN):
        from gui.UserDB.guiUserDB import UserDB
        win = UserDB(self.rw, first)
        win._select_entry_fm_key(UNKNOWN)
        win.update_idletasks()
        return win

    def test_empty_form_and_hint_not_the_entry_before(self):
        win = self.make()
        try:
            self.assertIsNone(win.current_ent)
            self.assertEqual(win._name_var.get(), '')
            self.assertEqual(win._call_label_var.get(), '')
            self.assertIn(UNKNOWN, win._software_var.get())             # the hint in the heading row
            win._select_entry_fm_key(KNOWN)                 # a known entry again: the hint goes
            self.assertEqual(win.current_ent.call_str, KNOWN)
            self.assertNotIn(UNKNOWN, win._software_var.get())
        finally:
            self._close(win)

    def test_base_call_still_found(self):
        win = self.make()
        try:
            win._select_entry_fm_key(KNOWN + '-7')          # SSID, entry without: the entry (RM1)
            self.assertEqual(win.current_ent.call_str, KNOWN)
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
            self._fit(f'userdb_unknown_{theme}', self.make)
        finally:
            style.theme_use(theme0)


for _t in THEMES:
    setattr(UnknownCallFit, f'test_fit_{_t}', lambda self, t=_t: self._theme(t))


if __name__ == '__main__':
    unittest.main()
