import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""
GCV-30/31/36 (DEV-GUI-2, KOORDINATION>GUI-2-182/185): the shared helper for a remote window / page whose data the
login's role may not read - gui/guiMain/unread_note.py:
  role_text(what, lang=None) -> str         'Not released remotely for this role: <what>.' (11 languages)
  role_refused(win, what) -> bool           that line in the window's GCV-20 note line (NOTE_NAME), joined, kept
  RoleNoteWin(gui_root, title)              a small window of a refused window: title, the line, Close
and the rule for snapshots (gui/guiMain/ui_access.login_reads_snapshot: the core's may_read_snapshot without the
net_admin table; queries: ui_access.login_offers). The caller decides; nothing is locked. Tk where needed.
"""
import tkinter as tk
import unittest
from tkinter import ttk
from types import SimpleNamespace as NS
from unittest import mock


def _login(test, role, names=frozenset({'channels'})):
    from gui.guiMain import ui_access
    p = mock.patch.object(ui_access, '_MAIN_CLIENT', [NS(query_names=names, role=role)])
    p.start()
    test.addCleanup(p.stop)


class TestRoleNote(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as ex:
            self.skipTest(f'no display: {ex}')
        self.root.withdraw()
        self.addCleanup(self.root.destroy)

    def note(self, top):
        from gui.guiMain.unread_note import NOTE_NAME
        lbl = top.children.get(NOTE_NAME)
        return None if lbl is None else str(lbl.cget('text'))

    def test_note_line_joined_and_kept(self):
        from gui.guiMain import unread_note as un
        top = tk.Toplevel(self.root)
        ttk.Label(top, text='content').pack()
        self.assertTrue(un.role_refused(top, 'Statistics'))
        self.assertEqual(self.note(top), un.role_text('Statistics'))
        self.assertFalse(un.role_refused(top, 'Statistics'))            # once
        self.assertTrue(un.role_refused(top, 'User-DB'))
        self.assertEqual(self.note(top), un.role_text('Statistics, User-DB'))
        un._note(top, 'GCV-20 note')                                    # mark() after the build: both stay
        self.assertEqual(self.note(top), 'GCV-20 note\n' + un.role_text('Statistics, User-DB'))

    def test_existing_gcv20_note_stays(self):
        from gui.guiMain import unread_note as un
        top = tk.Toplevel(self.root)
        un._note(top, 'GCV-20 note')
        un.role_refused(top, 'APRS')
        self.assertEqual(self.note(top), 'GCV-20 note\n' + un.role_text('APRS'))

    def test_note_window(self):
        from gui.guiMain import unread_note as un
        win = un.RoleNoteWin(NS(main_win=self.root), 'FWD')
        self.addCleanup(win.destroy)
        self.assertEqual((win.title(), self.note(win)), ('FWD', un.role_text('FWD')))

    def test_text_eleven_languages(self):
        from cfg.string_tab_gui_r83 import STR_TABLE_GUI_R83
        row = STR_TABLE_GUI_R83['remote_role_refused']
        self.assertEqual(len(row), 11)
        self.assertTrue(all('{what}' in t for t in row))


class TestSnapshotRights(unittest.TestCase):
    """ GCV-27 (CORE-GCV26): connections is local_only (operator), channels open to viewer - the GUI's rule is the
    core's (may_read_snapshot) without the net_admin table """
    def test_rule_as_the_core(self):
        from gui.guiMain.ui_access import login_reads_snapshot
        from core.ui_port.queries import may_read_snapshot
        for role in ('viewer', 'operator'):
            _login(self, role)
            for name in ('connections', 'channels', 'channel_states', 'mh_recent'):
                self.assertEqual(login_reads_snapshot(name), may_read_snapshot(name, 'net', role), (role, name))
        _login(self, 'admin')
        self.assertTrue(login_reads_snapshot('connections'))

    def test_local_none(self):
        from gui.guiMain import ui_access
        with mock.patch.object(ui_access, '_MAIN_CLIENT', []):
            self.assertIsNone(ui_access.login_reads_snapshot('connections'))



# the titles / page names role_refused gets from its callers (GCV-30/31/34/36): the longest per language is measured
WHAT_KEYS = ('stat_win_title', 'user_db', 'aprs_mw_title', 'ra_win_title', 'rt_win_title', 'mc_title', 'fwd_list',
             'cl_win_title', 'bw_title', 'rt_side_tab', 'bbs_side_tab', 'prp_settings')
THEMES = ('default', 'clam', 'alt', 'classic', 'awdark', 'awlight')


class TestFit(unittest.TestCase):
    """ RoleNoteWin (its own 520x160) and the note line of a window with the longest what - and three joined - in
    11 languages x 6 themes, +10 %, 1280x720 / 1536x810 (guiCL_fit.fit_report, scroll_report) """
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as ex:
            self.skipTest(f'no display: {ex}')
        self.root.withdraw()
        self.addCleanup(self.root.destroy)

    def _whats(self, lang):
        from fnc.str_fnc import get_strTab
        return sorted((get_strTab(k, lang).strip() for k in WHAT_KEYS), key=len, reverse=True)

    def note_win(self, lang):
        from gui.guiMain.unread_note import RoleNoteWin
        return RoleNoteWin(NS(main_win=self.root), self._whats(lang)[0]), ((520, 160),)

    def note_line(self, lang):
        from gui.guiMain.unread_note import role_refused
        top = tk.Toplevel(self.root)
        ttk.Label(top, text='content').pack(fill=tk.BOTH, expand=True)
        for what in self._whats(lang)[:3]:
            role_refused(top, what)
        return top, ()

    def _theme(self, theme):
        import tkinter.font as tkfont
        from cfg.constant import LANG_IND
        from cfg.popt_config import POPT_CFG
        from gui.gui_classes import guiCL_fit
        style = ttk.Style(self.root)
        if theme not in __import__('fit_themes').ready(style):
            self.skipTest(f'theme {theme} not on this host')
        theme0 = style.theme_use()
        style.theme_use(theme)
        self.addCleanup(style.theme_use, theme0)
        sizes = {}
        for font in guiCL_fit.NAMED_FONTS:
            try:
                sizes[font] = tkfont.Font(root=self.root, name=font, exists=True).cget('size')
            except tk.TclError:
                continue
        bad = []
        try:
            for factor in (1.0, 1.1):
                for font, size in sizes.items():
                    tkfont.Font(root=self.root, name=font, exists=True).configure(size=size)
                guiCL_fit.scale_fonts(self.root, factor)
                for lang in range(len(LANG_IND)):
                    with mock.patch.object(POPT_CFG, 'get_guiCFG_language', return_value=lang):
                        for name, make in (('role_note_win', self.note_win), ('role_note_line', self.note_line)):
                            win, own = make(lang)
                            try:
                                win.update_idletasks()
                                rows = guiCL_fit.fit_report(win, sizes=own + guiCL_fit.SIZES)
                                bad += [(theme, factor, lang, guiCL_fit.fit_line(name, r)) for r in rows]
                                bad += [(theme, factor, lang, name, 'scroll', r['where'])
                                        for r in guiCL_fit.scroll_report(win) if r['scrolls']]
                            finally:
                                win.destroy()
        finally:
            for font, size in sizes.items():
                tkfont.Font(root=self.root, name=font, exists=True).configure(size=size)
        self.assertEqual([], bad)


for _t in THEMES:
    setattr(TestFit, f'test_fit_{_t}', lambda self, t=_t: self._theme(t))


if __name__ == '__main__':
    unittest.main()
