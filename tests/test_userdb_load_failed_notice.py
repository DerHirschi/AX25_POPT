"""L5 (Lücken-Audit R42 T2, KOORDINATION>USERDB-29): a user DB file that could not be read at start (empty DB,
saving off until the next start) reaches the sysop: once at start in the monitor and as a warning box, a hint in
the user DB window, and Save/OK no longer report 'saved'. Calls invented (MD<n>xxx)."""
import unittest
from types import SimpleNamespace
from unittest import mock

import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
from cfg.constant import LANG_IND
from cfg.string_tab_userdb import STR_TABLE_USERDB
from cfg_tmpdir import TmpDataDirMixin
from fnc.str_fnc import get_strTab
import UserDB.UserDBmain, userdb_boot  # noqa: F401  the USER_DB singleton loads here, not in a test's temp dir


class _Gui:
    def __init__(self):
        self.monitor, self.later = [], []
        self.main_win = SimpleNamespace(after=lambda ms, fn: self.later.append((ms, fn)))

    def sysMsg_to_monitor(self, text):
        self.monitor.append(text)


class CoreFlagTest(TmpDataDirMixin, unittest.TestCase):
    def test_unreadable_file_sets_save_blocked(self):
        from UserDB.UserDBmain import UserDB
        with open('data/UserDB.json', 'w') as f:
            f.write('{}')
        real_open = open

        def fake_open(path, *args, **kwargs):
            if path == 'data/UserDB.json' and 'r' in (args[0] if args else kwargs.get('mode', 'r')):
                raise PermissionError(13, 'Permission denied')
            return real_open(path, *args, **kwargs)
        with mock.patch('builtins.open', fake_open):
            db = UserDB()
        self.assertTrue(db.save_blocked)
        self.assertFalse(UserDB().save_blocked)


class StartNoticeTest(unittest.TestCase):
    def test_blocked_shows_monitor_line_and_box_once(self):
        from gui.UserDB import userdb_notice as n
        gui = _Gui()
        self.assertTrue(n.show_startup_notice(gui, SimpleNamespace(save_blocked=True), 1))
        self.assertEqual(1, len(gui.monitor))
        self.assertIn('UserDB.json', gui.monitor[0])
        self.assertIn('not readable', gui.monitor[0])
        self.assertEqual(1, len(gui.later))
        with mock.patch('gui.guiMsgBoxes.WarningMsg') as box:
            gui.later[0][1]()
        box.assert_called_once_with(get_strTab('user_db', 1), gui.monitor[0])

    def test_readable_shows_nothing(self):
        from gui.UserDB import userdb_notice as n
        gui = _Gui()
        for db in (SimpleNamespace(save_blocked=False), mock.MagicMock(), None):
            self.assertFalse(n.show_startup_notice(gui, db, 0))
        self.assertEqual(([], []), (gui.monitor, gui.later))

    def test_strings_in_eleven_languages(self):
        for key in ('userdb_load_failed', 'userdb_save_off'):
            texts = STR_TABLE_USERDB[key]
            self.assertEqual(len(LANG_IND), len(texts), key)
            self.assertEqual(len(set(texts)), len(texts), key)
        self.assertTrue(all(t.count('{}') == 1 for t in STR_TABLE_USERDB['userdb_load_failed']))


class WindowSaveTest(unittest.TestCase):
    def _window(self, blocked):
        from gui.UserDB import guiUserDB
        win = guiUserDB.UserDB.__new__(guiUserDB.UserDB)
        win.current_ent = SimpleNamespace(call_str='MD2XYZ')
        win._user_db = SimpleNamespace(save_blocked=lambda: blocked)       # Fern-S2 order 7: asked from the core
        win._root_win = mock.MagicMock()
        win._getTabStr = lambda key: get_strTab(key, 0)
        win._quit = False
        for name in ('_update_map', '_draw_connection', '_reload_entry', 'destroy_win'):
            setattr(win, name, mock.MagicMock())
        # the file is written in the core; its job_done calls after(ok) - here at once
        win._save_all = mock.MagicMock(side_effect=lambda after=None, distances=False: after(True) if after else None)
        return win

    def test_save_and_ok_say_not_saved(self):
        for cmd in ('_save_btn_cmd', '_ok_btn_cmd'):
            win = self._window(True)
            getattr(win, cmd)()
            win._root_win.sysMsg_to_monitor.assert_called_once_with(get_strTab('userdb_save_off', 0))

    def test_save_normal_unchanged(self):
        win = self._window(False)
        win._save_btn_cmd()
        win._root_win.sysMsg_to_monitor.assert_called_once_with(get_strTab('userdb_save_hint', 0).format('MD2XYZ'))


if __name__ == '__main__':
    unittest.main()
