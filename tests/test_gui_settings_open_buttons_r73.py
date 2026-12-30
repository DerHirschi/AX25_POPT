"""
R73 (user, 2.127.91): Settings > Remote GUI "Open user DB" did nothing - it looked for open_user_db_win on the main
window, which has it on its toplevel_manager only, and kept silent. Through the real click way: the real settings
window (tests/test_gui_settings_nav), the page's own button, the real ToplevelManager.open_user_db_win; only the
User DB window itself is a stand-in Toplevel. The window comes in front at Remote Rights > access (System-Web, as
the page's hint says); without a way the reason shows instead of silence. Calls invented (MD<n>xxx).
"""
import os
import tkinter as tk
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from gui.guiMain.guiMain_ToplevelManager import ToplevelManager
from gui.settings import open_from_page

try:
    from tests.test_gui_settings_nav import _Window
except ImportError:
    from test_gui_settings_nav import _Window

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def read(*parts):
    with open(os.path.join(ROOT, *parts), encoding='utf-8') as fh:
        return fh.read()


class TestTheMainWindow(unittest.TestCase):
    def test_the_main_window_has_no_open_user_db_win_its_manager_has(self):
        """ the cause: the main window class has no such method (so a fake with one hid the bug) """
        from gui.guiMain.guiMain import PoPT_GUI_Main
        self.assertFalse(hasattr(PoPT_GUI_Main, 'open_user_db_win'))
        self.assertTrue(callable(getattr(ToplevelManager, 'open_user_db_win', None)))
        self.assertTrue(callable(getattr(ToplevelManager, 'open_security_win', None)))


class TestRealClickWay(_Window):

    def setUp(self):
        super().setUp()
        self.root.deiconify()                           # windows stacked: shown ones only
        self.addCleanup(self.root.withdraw)
        self.made = []
        test = self

        class FakeUserDB(tk.Toplevel):                  # the real window needs the user DB of the core
            def __init__(self, root, key):
                tk.Toplevel.__init__(self, master=root.main_win)
                self.title('User DB')
                self.shown = []
                test.made.append(key)
                test.addCleanup(lambda: self.winfo_exists() and self.destroy())

            def show_rights(self):
                self.shown.append('rights')

            def show_access(self):
                self.shown.append('access')

            def lift(self, ent_key=''):             # as UserDB.lift: an entry key, not aboveThis
                tk.Toplevel.lift(self)
        for p in (patch('gui.guiMain.guiMain_ToplevelManager.UserDB', FakeUserDB),
                  patch('gui.guiMain.guiMain_ToplevelManager.channel_snap', lambda r, c: {'to_call': 'MD3ABC'})):
            p.start()
            self.addCleanup(p.stop)

    def settings(self):
        win = self.window()
        main = win._root_win
        del main.open_user_db_win                       # as the real main window: not there (TestTheMainWindow)
        manager = ToplevelManager.__new__(ToplevelManager)
        manager.userdb_win = None
        manager._gui_root = SimpleNamespace(main_win=self.root, channel_index=1)
        main.toplevel_manager = manager
        win._tabControl.select('remote_gui_settings')
        win.update()
        return win, win._tab_list['remote_gui_settings'], manager

    def test_the_button_opens_the_user_db_in_front_at_the_access_page(self):
        win, page, manager = self.settings()
        with patch('gui.settings.open_from_page.messagebox.showwarning') as warn:
            page._userdb_btn.invoke()
        win.update()
        warn.assert_not_called()
        self.assertEqual(self.made, ['MD3ABC'])
        db = manager.userdb_win
        self.assertEqual(db.shown, ['access'])
        self.assertTrue(db.winfo_viewable())
        order = [str(w) for w in self.root.tk.splitlist(self.root.tk.call('wm', 'stackorder', '.'))]
        self.assertGreater(order.index(str(db)), order.index(str(win)))      # above the settings window
        db.withdraw()
        with patch('gui.settings.open_from_page.messagebox.showwarning') as warn:
            page._userdb_btn.invoke()                   # open already: lifted again, same window
        self.assertIs(manager.userdb_win, db)
        self.assertEqual(db.shown, ['access', 'access'])
        self.assertTrue(db.winfo_viewable())

    def test_no_way_says_why_instead_of_silence(self):
        _win, page, _manager = self.settings()
        page._settings_win._root_win.toplevel_manager = None
        page._settings_win._root_win = None
        with patch('gui.settings.open_from_page.messagebox.showwarning') as warn, \
                patch('gui.settings.open_from_page.logger.warning') as log:
            page._userdb_btn.invoke()
            page._wl_btn.invoke()
        self.assertEqual((warn.call_count, log.call_count), (2, 2))
        for call in warn.call_args_list:
            self.assertIn('no main window', call.args[1])

    def test_whitelist_button_through_the_real_way(self):
        _win, page, manager = self.settings()
        calls = []
        manager.security_win = SimpleNamespace(show=lambda *a, **kw: calls.append((a, kw)))
        manager.open_security_win = lambda tab='': calls.append(('open', tab))
        with patch('gui.settings.open_from_page.messagebox.showwarning') as warn:
            page._wl_btn.invoke()
        warn.assert_not_called()
        self.assertEqual(calls, [('open', 'rules'), (('rules',), {'section': 'protect', 'service': 'gui'})])


class TestAccessPage(unittest.TestCase):
    def test_user_db_shows_rights_then_its_access_page(self):
        from gui.UserDB.guiUserDB import UserDB
        from gui.UserDB.guiUserDB_rights import GUI_PRP_Rights
        sel = []
        rights = GUI_PRP_Rights.__new__(GUI_PRP_Rights)
        rights._cmd_tab, rights._access_page = SimpleNamespace(select=sel.append), 'access_f'
        win = UserDB.__new__(UserDB)
        win._tab_ctl, win._rights_page, win._rights_tab = SimpleNamespace(select=sel.append), 'tab5', rights
        win.show_access()
        self.assertEqual(sel, ['tab5', 'access_f'])
        src = read('gui', 'UserDB', 'guiUserDB_rights.py')
        self.assertIn("self._cmd_tab, self._access_page = cmd_tab, access_f", src)
        # the access page is the one with the System-Web frame the remote GUI page's hint names
        self.assertLess(src.index('self._access_page = cmd_tab, access_f'), src.index('SysWebAccessFrame('))   # R78: in a row

    def test_manager_passes_access(self):
        calls = []
        tm = ToplevelManager.__new__(ToplevelManager)
        tm.userdb_win = SimpleNamespace(lift=lambda key='': calls.append('lift'), show_access=lambda: calls.append('a'),
                                        show_rights=lambda: calls.append('r'))
        tm.open_user_db_win(tab='access')
        self.assertEqual(calls, ['lift', 'a'])


class TestNoSilentOpeners(unittest.TestCase):
    def test_settings_pages_open_windows_through_open_from_page(self):
        """ no "open" button of a settings page looks for an opener with a silent getattr / hasattr any more """
        import re
        pat = re.compile(r"(getattr|hasattr)\([^)]*'open_(user_db|security)_win'")
        for name in os.listdir(os.path.join(ROOT, 'gui', 'settings')):
            if name.endswith('.py') and name != 'open_from_page.py':
                self.assertIsNone(pat.search(read('gui', 'settings', name)), name)

    def test_the_reason_text_in_all_languages(self):
        from fnc.str_fnc import get_strTab
        for lang in range(11):
            text = get_strTab('cfg_open_failed', lang)
            self.assertEqual(text.count('{}'), 2, lang)
            self.assertIn('MD9XYZ', text.format('MD9XYZ', 'r'))


if __name__ == '__main__':
    unittest.main()
