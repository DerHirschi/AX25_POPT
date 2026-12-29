import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""
N141 (user 23.12., KOORDINATION>GUI-137): user DB window and tree look like the other windows - only the look, no
new function. Tabs stay on top. Window: buttons as in the settings window (fixed widths cut 'Speichern' and
'Abbrechen'), filter above the list, New/Delete below it as plain ttk buttons (deleting still asks), the call as a
heading, main page as a grid (the 'Net' row was cut), numbers in an Info block with translated labels. Tree:
translated title and headings, 640 px high (fits 1280x720 with the title bar), more rows.
Calls invented (MD<n>xxx), temp data dir.
"""
import tkinter as tk
import tkinter.font as tkfont
import unittest
from tkinter import ttk
from unittest import mock

from cfg.popt_config import POPT_CFG
from cfg_tmpdir import TmpDataDirMixin
import UserDB.UserDBmain  # noqa: F401
from tests import test_gui_userdb_mh_fit as fx


def walk(widget):
    yield widget
    for child in widget.winfo_children():
        yield from walk(child)


class _Base(TmpDataDirMixin, unittest.TestCase):
    def setUp(self):
        super().setUp()
        try:
            self.root = tk.Tk()
        except tk.TclError as ex:
            self.skipTest(f'no display: {ex}')
        self.root.withdraw()
        self.addCleanup(self.root.destroy)
        from gui.MapView import tkMapView_override as mv
        for patcher in (mock.patch.object(mv, 'shared_cache', lambda: fx._NoTiles()),
                        mock.patch.object(POPT_CFG, 'get_guiCFG_language', return_value=0)):
            patcher.start()
            self.addCleanup(patcher.stop)
        from UserDB.UserDBmain import UserDB
        self.udb = UserDB()
        fx.fill_userdb(self.udb, 12)
        self.rw = fx.root_win(self.root, self.udb, fx.make_mh(5))

    def open(self, make):
        win = make()
        self.addCleanup(fx.TestUserDBAndMHFit._close, win)
        for _ in range(3):
            self.root.update()
        return win


class TestWindow(_Base):
    def make(self):
        from gui.UserDB.guiUserDB import UserDB
        return self.open(lambda: UserDB(self.rw))

    def test_tabs_on_top_no_page_column(self):
        win = self.make()
        notebooks = [w for w in walk(win) if isinstance(w, ttk.Notebook)]
        self.assertTrue(notebooks)
        self.assertEqual(len(notebooks[0].tabs()), 7)

    def test_buttons_plain_ttk_without_fixed_width(self):
        win = self.make()
        self.assertFalse([w for w in walk(win) if type(w) is tk.Button])       # the red delete button is gone
        texts = {}
        for w in walk(win):
            if isinstance(w, ttk.Button):
                texts[w.cget('text')] = w
        for key in ('OK', 'save', 'cancel', 'new', 'delete'):
            from fnc.str_fnc import get_strTab
            btn = texts.get(get_strTab(key, 0))
            self.assertIsNotNone(btn, key)
            self.assertIn(str(btn.cget('width')), ('', '0'), key)            # text decides: nothing cut
            self.assertGreaterEqual(btn.winfo_width(), btn.winfo_reqwidth(), key)

    def test_main_page_is_a_grid_with_translated_info(self):
        win = self.make()
        from fnc.str_fnc import get_strTab
        labels = [w.cget('text') for w in walk(win) if isinstance(w, ttk.Label)]
        for key in ('udb_conn_count', 'udb_last_conn', 'udb_last_edit', 'udb_net_seen'):
            self.assertIn(get_strTab(key, 0), labels, key)
        for old in ('Connections: ', 'Last Conn: ', 'Last Edit: ', 'Net: '):
            self.assertNotIn(old, labels)
        info = [w for w in walk(win) if isinstance(w, ttk.LabelFrame) and w.cget('text') == get_strTab('udb_info', 0)]
        self.assertEqual(len(info), 1)
        self.assertEqual(info[0].winfo_manager(), 'grid')


class TestTree(_Base):
    def make(self):
        from gui.UserDB.guiUserDBoverview import UserDBtreeview
        return self.open(lambda: UserDBtreeview(self.rw))

    def test_title_headings_and_height(self):
        from fnc.str_fnc import get_strTab
        win = self.make()
        self.assertEqual(win.title(), get_strTab('mb_userdb_tree', 0))
        heads = [win._tree.heading(c, 'text') for c in win._tree['columns']]
        for key in ('udb_col_type', 'udb_col_dist', 'udb_col_country', 'udb_last_conn'):
            self.assertIn(get_strTab(key, 0), heads, key)
        for old in ('Typ', 'Distance', 'Land', 'Last Conn'):
            if old not in (get_strTab('udb_col_type', 0), get_strTab('udb_col_country', 0)):
                self.assertNotIn(old, heads)
        self.assertLessEqual(int(win.geometry().split('x')[1].split('+')[0]), 690)    # + title bar <= 720
        self.assertEqual(int(win._tree.cget('height')), 14)


class TestThemes(_Base):
    """ the rule 'no scrolling, nothing cut' in every theme: clam/alt/classic pad buttons and tabs more (+10 % fonts,
        French - among the longest texts); covers all pages, the rights page of DEV-Rechte included (tabs on top) """
    LANG_FR = 3

    def test_window_and_tree_fit_in_all_themes(self):
        from gui.gui_classes import guiCL_fit
        from gui.UserDB.guiUserDB import UserDB
        from gui.UserDB.guiUserDBoverview import UserDBtreeview
        style = ttk.Style(self.root)
        theme0 = style.theme_use()
        sizes = {}
        for font in guiCL_fit.NAMED_FONTS:
            try:
                sizes[font] = tkfont.Font(root=self.root, name=font, exists=True).cget('size')
            except tk.TclError:
                continue
        bad = []
        try:
            guiCL_fit.scale_fonts(self.root, 1.1)
            for theme in [t for t in __import__('fit_themes').ready(style) if t != 'default']:      # TESTWACHE-174: + aw
                style.theme_use(theme)
                for name, make in (('userdb', lambda: UserDB(self.rw)), ('tree', lambda: UserDBtreeview(self.rw))):
                    with mock.patch.object(POPT_CFG, 'get_guiCFG_language', return_value=self.LANG_FR):
                        win = make()
                        try:
                            bad += [(theme, guiCL_fit.fit_line(name, r)) for r in guiCL_fit.fit_report(win)]
                            bad += [(theme, name, 'scroll', r['where']) for r in guiCL_fit.scroll_report(win)
                                    if r['scrolls']]
                        finally:
                            fx.TestUserDBAndMHFit._close(win)
        finally:
            style.theme_use(theme0)
            for font, size in sizes.items():
                tkfont.Font(root=self.root, name=font, exists=True).configure(size=size)
        self.assertEqual([], bad)


if __name__ == '__main__':
    unittest.main()
