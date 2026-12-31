"""GUI-297 (KOORDINATION, BBS>KOORDINATION-548, Testwache B32): in the remote GUI as viewer or operator the message
center and the forward queue opened with NoClient errors ('no connection') - their bbs.* queries are for admin.
ToplevelManager.WINDOW_NEEDS names the query a window needs; when the remote login does not offer it the window does
not open and one message says why (11 languages). Local (no login list) and for a remote admin nothing changes."""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import unittest
from types import SimpleNamespace
from unittest import mock

from cfg.string_tab import STR_TABLE
from gui.guiMain import guiMain_ToplevelManager as tm
from gui.guiMain import ui_access

BASE = {'mh.list', 'port.list', 'cfg.get'}
ROLES = {
    'viewer': frozenset(BASE),
    'operator': frozenset(BASE | {'bbs.rubrics'}),
    # P184 c; PRIO 120: bbs.events for the BBS window, open to a remote admin with the names of KOORDINATION BBS-590
    'admin': frozenset(BASE | {'bbs.msg_list', 'bbs.fwd_q_state', 'bbs.rubrics', 'cmdlog.page', 'bbs.events'}),
}


class _Client:
    def __init__(self, names):
        self.query_names = names


def manager():
    """ the manager without its window: open_window over a stand-in (only what the refusal path touches) """
    cls = next(v for v in vars(tm).values() if isinstance(v, type) and hasattr(v, 'open_window')
               and hasattr(v, '_say_needs_admin'))
    class Bare(cls):
        def __getattr__(self, name):        # the window attributes of the table: no window open
            if name.startswith('__'):
                raise AttributeError(name)
            return None

    obj = Bare.__new__(Bare)
    obj._gui_root = SimpleNamespace(main_win=None)
    obj.module_hidden = lambda _k: False
    return obj


class TestNeeds(unittest.TestCase):
    def setUp(self):
        self.addCleanup(ui_access.note_main_client, None)

    def login(self, role):
        ui_access.note_main_client(_Client(ROLES[role]) if role else SimpleNamespace())

    def test_refused_below_admin_only_remote(self):
        for role, refused in (('viewer', True), ('operator', True), ('admin', False), (None, False)):
            self.login(role)
            for key in tm.WINDOW_NEEDS:
                self.assertEqual(tm.window_refused(key), refused, (role, key))
            self.assertFalse(tm.window_refused('mh_win'), role)        # a window without a need: never

    def test_refused_window_says_why_and_builds_nothing(self):
        for role in ('viewer', 'operator', 'admin'):
            self.login(role)
            man = manager()
            # GCV-31/36 (KOORDINATION>GUI-2-185): the refused window opens as a small note window of its title
            # (the shared note line) instead of a message box - nothing of the real window is built
            with mock.patch.object(tm, '_build_window') as build, \
                    mock.patch('tkinter.messagebox.showinfo') as info, \
                    mock.patch('gui.guiMain.unread_note.RoleNoteWin') as note:
                man.open_window('pms_msg_center')
                man.open_window('pms_fwq_q')
            if role == 'admin':
                self.assertEqual((build.call_count, info.call_count, note.call_count), (2, 0, 0), role)
            else:
                self.assertEqual((build.call_count, info.call_count, note.call_count), (0, 0, 2), role)
                titles = [c[0][1] for c in note.call_args_list]
                from cfg.popt_config import POPT_CFG
                lang = POPT_CFG.get_guiCFG_language()
                # PRIO 120: the old key pms_fwq_q opens the BBS window, so its note carries the BBS window title
                self.assertEqual(titles, [STR_TABLE['mc_title'][lang], STR_TABLE['bw_title'][lang]])

    def test_local_without_login_list_unchanged(self):
        ui_access.note_main_client(SimpleNamespace())          # a local client: no query_names
        self.assertIsNone(ui_access.login_offers('bbs.msg_list'))
        man = manager()
        with mock.patch.object(tm, '_build_window') as build, mock.patch('tkinter.messagebox.showinfo') as info:
            man.open_window('pms_msg_center')
        self.assertEqual((build.call_count, info.call_count), (1, 0))

    def test_message_in_eleven_languages(self):
        for key in ('win_need_admin', 'win_need_admin_title'):
            row = STR_TABLE[key]
            self.assertEqual(len(row), 11, key)
            self.assertTrue(all(row), key)
        self.assertEqual(len(set(STR_TABLE['win_need_admin'])), 11)          # no English fallback
        self.assertTrue(all('admin' in t for t in STR_TABLE['win_need_admin']))


if __name__ == '__main__':
    unittest.main()
