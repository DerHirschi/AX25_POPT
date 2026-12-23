"""B6 (Lücken-Audit R42, KOORDINATION>USERDB-27): system profiles reach the sysop and the login.
- UserDB.login_profile_id(): sysop choice > detection > 'bpq' (the behaviour before the profiles).
- User DB window, tab login: field 'System profile' ('automatic' or a profile id) and the last detection.
Profiles are the shipped cfg/sysprofile files. Calls invented (MD<n>xxx)."""
import tkinter as tk
import unittest
from unittest import mock

import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
from cfg.constant import LANG_IND
from cfg.string_tab_userdb import STR_TABLE_USERDB
from cfg_tmpdir import TmpDataDirMixin
from fnc.str_fnc import get_strTab
import UserDB.UserDBmain  # noqa: F401  the USER_DB singleton loads here, not in a test's temp dir
from UserDB import sysprofile_detect as sd


class LoginProfileTest(TmpDataDirMixin, unittest.TestCase):
    def setUp(self):
        super().setUp()
        from UserDB.UserDBmain import UserDB
        self.db = UserDB()
        self.db.get_entry('MD1ABC', add_new=True)

    def test_nothing_known_is_bpq_as_before(self):
        self.assertEqual('bpq', self.db.login_profile_id('MD1ABC'))
        self.assertEqual('bpq', self.db.login_profile_id('MD9ZZZ'))         # no entry
        self.assertEqual('bpq', self.db.login_profile_id('MD1ABC', sd.DetectInput(banner_lines=('hello',))))

    def test_sysop_choice_decides(self):
        self.assertTrue(self.db.set_sys_profile('MD1ABC', 'tnn'))
        self.assertEqual('tnn', self.db.login_profile_id('MD1ABC'))
        self.db.set_sys_profile('MD1ABC', 'gone-profile')                   # missing file: detection, then bpq
        self.assertEqual('bpq', self.db.login_profile_id('MD1ABC'))

    def test_detection_without_choice(self):
        from core.sysprofile import load_profiles
        inp = sd.DetectInput(ident='GammaNode')
        fake = sd.DetectResult('fbb', '7.0', 80, ('ident',))
        with mock.patch.object(sd, 'detect', return_value=fake) as det:
            self.assertEqual('fbb', self.db.login_profile_id('MD1ABC', inp))
        self.assertEqual(inp, det.call_args[0][1])
        self.assertTrue(any(p.id == 'fbb' for p in load_profiles()))

    def test_error_keeps_bpq(self):
        with mock.patch.object(self.db, 'resolve_profile', side_effect=RuntimeError('x')):
            self.assertEqual('bpq', self.db.login_profile_id('MD1ABC'))

    def test_strings(self):
        for key in ('userdb_sys_profile', 'userdb_sys_profile_auto', 'userdb_sys_profile_seen'):
            self.assertEqual(len(LANG_IND), len(STR_TABLE_USERDB[key]), key)


class WindowFieldTest(TmpDataDirMixin, unittest.TestCase):
    def setUp(self):
        super().setUp()
        try:
            self.root = tk.Tk()
        except tk.TclError as ex:
            self.skipTest(f'no display: {ex}')
        self.addCleanup(self.root.destroy)
        self.root.withdraw()
        from UserDB.UserDBmain import UserDB
        self.db = UserDB()
        self.ent = self.db.get_entry('MD1ABC', add_new=True)

    def _win(self):
        from gui.UserDB import guiUserDB
        win = guiUserDB.UserDB.__new__(guiUserDB.UserDB)
        win._user_db = self.db
        win.current_ent = self.ent
        win._getTabStr = lambda key: get_strTab(key, 1)
        win._sys_profile_var = tk.StringVar(self.root)
        win._sys_profile_seen_var = tk.StringVar(self.root)
        return win

    def test_show_and_save(self):
        win = self._win()
        win._show_sys_profile()
        self.assertEqual(('automatic', ''), (win._sys_profile_var.get(), win._sys_profile_seen_var.get()))
        self.assertIn('tnn', win._sys_profile_choices(''))
        self.assertEqual('automatic', win._sys_profile_choices('')[0])
        win._sys_profile_var.set('tnn')
        win._save_sys_profile()
        self.assertEqual('tnn', self.db.get_sys_profile('MD1ABC'))
        self.ent.sys_profile_seen = 'fbb 7.0'
        win._show_sys_profile()
        self.assertEqual(('tnn', 'Detected: fbb 7.0'), (win._sys_profile_var.get(), win._sys_profile_seen_var.get()))
        win._sys_profile_var.set('automatic')
        win._save_sys_profile()
        self.assertEqual('', self.db.get_sys_profile('MD1ABC'))

    def test_gone_profile_stays_in_the_list(self):
        win = self._win()
        self.assertIn('old-one', win._sys_profile_choices('old-one'))

    def test_field_is_built_in_the_window(self):
        import inspect
        from gui.UserDB import guiUserDB
        src = inspect.getsource(guiUserDB.UserDB._build)     # R47 U4: the body of __init__ is _build
        self.assertIn('_sys_profile_cb', src)
        self.assertIn('_save_sys_profile', inspect.getsource(guiUserDB.UserDB))


if __name__ == '__main__':
    unittest.main()
