import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""
GCV-31 (TESTWACHE-204, KOORDINATION>GUI-2-182, the user's decision 31.12.: only a note, no new rights): the remote
GUI's statistics window (all 33 rows) and User-DB window stayed empty for operator and viewer - stats.* and userdb.*
are local for them - without an update and without a word; the User-DB map asked again every 30 s into the refusal.
Now both windows show the note of GCV-20's line (unread_note.role_refused, NOTE_NAME 'gcv20_unread_note': the P176
harness sees it), 'Not released remotely for this role: <window>.'; the statistics window makes no hub (nothing is
asked), the User-DB map is not asked and a lasting refusal is not asked again. Locally and for the admin as before.
Fit: the note in both windows, 11 languages x 6 themes, +10 %, 1280x720 / 1536x810 (the fit report of guiCL_fit).
Counter-check: the old windows showed no note and asked on. Calls MD<n>xxx.
"""
import tkinter as tk
import unittest
from tkinter import ttk
from types import SimpleNamespace as NS
from unittest import mock

from cfg_tmpdir import TmpDataDirMixin
from gui.guiMain import ui_access
import test_gui_userdb_mh_fit as F

THEMES = ('default', 'clam', 'alt', 'classic', 'awdark', 'awlight')


def login(test, names):
    client = NS(query_names=None if names is None else frozenset(names))
    p = mock.patch.object(ui_access, '_MAIN_CLIENT', [client])
    p.start()
    test.addCleanup(p.stop)


class _Tk(unittest.TestCase):
    def setUp(self):
        super().setUp()
        try:
            self.root = tk.Tk()
        except tk.TclError as ex:
            self.skipTest(f'no display: {ex}')
        self.root.withdraw()
        self.addCleanup(self.root.destroy)


class TestRoleNote(_Tk):
    def note(self, top):
        from gui.guiMain.unread_note import NOTE_NAME
        lbl = top.children.get(NOTE_NAME)
        return None if lbl is None else str(lbl.cget('text'))

    def test_refused_window_note_window(self):
        """ GCV-36: the FWD queue (WINDOW_NEEDS) for a remote operator: a note window of its title, a second
        click lifts the same window, nothing of the real window is built """
        from types import SimpleNamespace
        from gui.guiMain import guiMain_ToplevelManager as tm
        from gui.guiMain import unread_note as un
        from cfg.string_tab import STR_TABLE
        cls = next(v for v in vars(tm).values() if isinstance(v, type) and hasattr(v, '_open_role_note'))
        man = cls.__new__(cls)
        man._gui_root = SimpleNamespace(main_win=self.root)
        man._open_role_note('pms_fwq_q')
        win = man._role_note_pms_fwq_q
        self.addCleanup(win.destroy)
        from cfg.popt_config import POPT_CFG
        title = STR_TABLE['fwd_list'][POPT_CFG.get_guiCFG_language()]
        self.assertEqual(win.title(), title)
        self.assertEqual(self.note(win), un.role_text(title))
        man._open_role_note('pms_fwq_q')
        self.assertIs(man._role_note_pms_fwq_q, win)

    def test_route_audit_admin_and_local_keep_the_hub(self):
        """ GCV-34: only a login without stats.providers loses the hub - admin (offers it) and local (None) not """
        from gui.route_audit import window as ra
        for offers in (True, None):
            with mock.patch('gui.guiMain.ui_access.login_offers', lambda name, o=offers: o), \
                    mock.patch.object(ra, 'get_facade_hub', return_value=None) as hub, \
                    mock.patch.object(ra.PoPTToplevel, '__init__', side_effect=RuntimeError('stop')):
                with self.assertRaises(RuntimeError):
                    ra.RouteAuditWindow(NS(main_win=self.root))
            hub.assert_called_once()

class TestStatistics(_Tk):
    def open(self):
        from gui.plots.statistic import window as sw
        made = []
        rw = NS(main_win=self.root, toplevel_manager=NS(), get_ui_client=lambda: None, ui_client=None)
        with mock.patch.object(sw, 'get_facade_hub', lambda r: made.append(r) or None):
            win = sw.StatWindow(rw)
        self.addCleanup(win.destroy_win)
        return win, made

    def test_operator_viewer_note_no_hub_no_poll(self):
        login(self, {'channels'})
        win, made = self.open()
        from gui.guiMain.unread_note import NOTE_NAME
        self.assertEqual(made, [])                  # no hub: nothing asked that is refused for sure
        self.assertIsNone(win._poll_id)
        self.assertIn(NOTE_NAME, win.children)

    def test_admin_and_local_as_before(self):
        for names in ({'stats.cached', 'stats.providers'}, None):
            login(self, names)
            _win, made = self.open()
            self.assertEqual(len(made), 1)


class _UserDb(TmpDataDirMixin, unittest.TestCase):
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

    def make(self):
        from gui.UserDB.guiUserDB import UserDB
        with mock.patch('gui.UserDB.userdb_access.UserDbAccess.role_locked', lambda self: True):
            win = UserDB(self.rw)
            win.update_idletasks()
        return win


class TestUserDb(_UserDb):
    def test_note_and_no_map_asked(self):
        from gui.guiMain.unread_note import NOTE_NAME
        win = self.make()
        try:
            self.assertIn(NOTE_NAME, win.children)
            asked = []
            with mock.patch('gui.UserDB.userdb_access.UserDbAccess.role_locked', lambda self: True), \
                    mock.patch('gui.UserDB.userdb_access.UserDbAccess.map_points_async',
                               lambda self, *a, **k: asked.append(1) or 1):
                win._ask_map_points()
            self.assertEqual(asked, [])
        finally:
            self._close(win)

    def test_role_locked_is_the_login_list(self):
        from gui.UserDB.userdb_access import UserDbAccess
        acc = UserDbAccess(NS())
        login(self, {'channels'})
        self.assertTrue(acc.role_locked())
        login(self, {'userdb.calls_page'})
        self.assertFalse(acc.role_locked())
        login(self, None)
        self.assertFalse(acc.role_locked())

    def test_lasting_refusal_not_asked_again(self):
        from gui.UserDB import guiUserDB as g
        self.assertTrue(g.ui_access_local_only('userdb.map_points: only from the local user interface'))
        self.assertFalse(g.ui_access_local_only('timeout'))

    def _theme(self, theme):
        style = ttk.Style(self.root)
        ready = __import__('fit_themes').ready(style)
        if theme not in ready:
            self.skipTest(f'theme {theme} not on this host')
        theme0 = style.theme_use()
        style.theme_use(theme)
        try:
            self._fit(f'userdb_role_{theme}', self.make)
        finally:
            style.theme_use(theme0)


class TestWindowsFit(_UserDb):
    """ the statistics and APRS message window of a refused role with the note line, the note window of a refused
    window (GCV-36): 11 languages, +10 %,
    1280x720 / 1536x810 (fit_report), one method per theme """
    def stat(self):
        from gui.plots.statistic import window as sw
        rw = NS(main_win=self.root, toplevel_manager=NS(), get_ui_client=lambda: None, ui_client=None)
        with mock.patch.object(sw, 'stats_role_locked', lambda: True):
            win = sw.StatWindow(rw)
        win.update_idletasks()
        return win

    def aprs(self):
        from gui.aprs.guiAPRS_SMS.guiAPRS_msg_win import APRSMessageWindow
        from gui.guiMain.unread_note import NOTE_NAME
        mgr = NS(aprs_pn_msg_win=None, aprs_pn_msg_frame=[])
        main = NS(main_win=self.root, style=None, style_name='default', toplevel_manager=mgr)
        with mock.patch('gui.aprs.aprs_ui.not_offered', lambda w, n: True):
            win = APRSMessageWindow(main)
            win._refresh()
        win.update_idletasks()
        self.assertIn(NOTE_NAME, win.children)
        return win

    def audit(self):
        """ GCV-34: the route audit window of a remote operator / viewer (stats.providers local_only) """
        from gui.route_audit import window as ra
        from gui.guiMain.unread_note import NOTE_NAME
        rw = NS(main_win=self.root, toplevel_manager=NS(), get_ui_client=lambda: None, ui_client=None)
        with mock.patch('gui.guiMain.ui_access.login_offers', lambda name: False), \
                mock.patch.object(ra, 'get_facade_hub') as hub:
            win = ra.RouteAuditWindow(rw)
        hub.assert_not_called()                     # nothing asked that is refused for sure
        self.assertIsNone(win.model)
        self.assertIn(NOTE_NAME, win.children)
        win.update_idletasks()
        return win

    def notes(self):
        """ GCV-36: the note window of a refused window (the longest title of WINDOW_TITLES) """
        from gui.guiMain import guiMain_ToplevelManager as tm
        from gui.guiMain.unread_note import RoleNoteWin
        from fnc.str_fnc import get_strTab
        from cfg.popt_config import POPT_CFG
        lang = POPT_CFG.get_guiCFG_language()
        title = max((get_strTab(k, lang) for k in tm.WINDOW_TITLES.values()), key=len)
        win = RoleNoteWin(NS(main_win=self.root), title)
        win.update_idletasks()
        return win

    def _both(self, theme):
        style = ttk.Style(self.root)
        ready = __import__('fit_themes').ready(style)
        if theme not in ready:
            self.skipTest(f'theme {theme} not on this host')
        theme0 = style.theme_use()
        style.theme_use(theme)
        try:
            self._fit(f'stat_role_{theme}', self.stat)
            self._fit(f'aprs_role_{theme}', self.aprs)
            self._fit(f'note_win_{theme}', self.notes)
            self._fit(f'audit_role_{theme}', self.audit)
        finally:
            style.theme_use(theme0)


for _t in THEMES:
    setattr(TestUserDb, f'test_fit_{_t}', lambda self, t=_t: self._theme(t))
    setattr(TestWindowsFit, f'test_fit_{_t}', lambda self, t=_t: self._both(t))


if __name__ == '__main__':
    unittest.main()
