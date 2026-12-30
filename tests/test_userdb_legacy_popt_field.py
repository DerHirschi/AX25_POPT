"""U-2 (KOORDINATION>USERDB-35, CLI>USERDB-15, SECURITY>CLI-26): per partner switch sys_pw_legacy_popt - auto login
may answer the old PoPT 2.127.11 prompt. Default off, local only (never copied, exported or public), kept over a
save, set only in the user DB window (tab login), active there only with auto login. Calls invented (MD<n>xxx)."""
import json
import tkinter as tk
import unittest

import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
from cfg.constant import LANG_IND
from cfg.string_tab_userdb import STR_TABLE_USERDB
from cfg_tmpdir import TmpDataDirMixin
from fnc.str_fnc import get_strTab
import UserDB.UserDBmain, userdb_boot  # noqa: F401  the USER_DB singleton loads here, not in a test's temp dir


class FieldTest(TmpDataDirMixin, unittest.TestCase):
    def setUp(self):
        super().setUp()
        from UserDB.UserDBmain import UserDB
        self.db = UserDB()
        self.ent = self.db.get_entry('MD1ABC-2', add_new=True)

    def test_default_off_and_local_only(self):
        from UserDB.UserDBmain import LOCAL_ONLY_FIELDS
        self.assertIs(False, self.ent.sys_pw_legacy_popt)
        self.assertIn('sys_pw_legacy_popt', LOCAL_ONLY_FIELDS)
        self.assertIn('sys_pw_legacy_popt', self.db.not_public_vars)

    def test_kept_over_save_and_old_file_without_it_loads(self):
        from UserDB.UserDBmain import UserDB
        self.ent.sys_pw_legacy_popt = True
        self.db.get_entry('MD2XYZ', add_new=True)
        self.db.save_data()
        with open('data/UserDB.json', encoding='utf-8') as f:
            raw = json.load(f)
        self.assertIs(True, raw['MD1ABC-2']['sys_pw_legacy_popt'])
        self.assertIs(True, UserDB().get_entry('MD1ABC-2', add_new=False).sys_pw_legacy_popt)
        del raw['MD1ABC-2']['sys_pw_legacy_popt']                           # file of 2.127.11 / r42
        with open('data/UserDB.json', 'w') as f:
            json.dump(raw, f)
        self.assertIs(False, UserDB().get_entry('MD1ABC-2', add_new=False).sys_pw_legacy_popt)

    def test_never_leaves(self):
        self.ent.sys_pw_legacy_popt = True
        self.db.get_entry('MD2XYZ-2', add_new=True)
        self.db.update_var_fm_dbentry('MD1ABC-2', 'MD2XYZ-2')
        self.assertIs(False, self.db.get_entry('MD2XYZ-2', add_new=False).sys_pw_legacy_popt)
        for out in (self.db.public_info('MD1ABC-2'), self.db.sysop_info('MD1ABC-2')):
            self.assertNotIn('sys_pw_legacy_popt', json.dumps(out))
        rows = self.db.export_changes(0, 100)[0]
        self.assertNotIn('sys_pw_legacy_popt', repr(rows))

    def test_strings(self):
        self.assertEqual(len(LANG_IND), len(STR_TABLE_USERDB['userdb_sys_pw_legacy_popt']))
        self.assertIn('2.127.11', get_strTab('userdb_sys_pw_legacy_popt', 0))


class WindowTest(TmpDataDirMixin, unittest.TestCase):
    def setUp(self):
        super().setUp()
        try:
            self.root = tk.Tk()
        except tk.TclError as ex:
            self.skipTest(f'no display: {ex}')
        self.addCleanup(self.root.destroy)
        self.root.withdraw()

    def test_switch_only_active_with_auto_login(self):
        from tkinter import ttk
        from gui.UserDB import guiUserDB
        win = guiUserDB.UserDB.__new__(guiUserDB.UserDB)
        win._autoLogin_var = tk.BooleanVar(self.root, value=False)
        win._legacy_popt_cb = ttk.Checkbutton(self.root)
        win._update_legacy_state()
        self.assertEqual('disabled', str(win._legacy_popt_cb.cget('state')))
        win._autoLogin_var.set(True)
        win._update_legacy_state()
        self.assertEqual('normal', str(win._legacy_popt_cb.cget('state')))

    def test_window_shows_and_saves_it(self):
        import inspect
        from gui.UserDB import guiUserDB
        src = inspect.getsource(guiUserDB.UserDB)
        self.assertIn("self.current_ent.sys_pw_legacy_popt = bool(self._legacy_popt_var.get())", src)
        self.assertIn("self._legacy_popt_var.set(getattr(self.current_ent, 'sys_pw_legacy_popt', False) is True)", src)


if __name__ == '__main__':
    unittest.main()
