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


if __name__ == '__main__':
    unittest.main()
