"""
U7 audit (Testwache, LUECKEN_AUDIT_U7_r43.md) A5/A6/A7, DEV-Rechte.

A7: the rights tab wrote the SYS/PRP password (auth_password) with setattr into the shown entry. On an SSID the
    old password of the base call kept counting (get_auth_password looks there first), a short one went through
    and every save wrote it again. Now it goes through rights_manager.set_prp_password like the console and the
    access wizard.
A6: the field was labelled 'for PRP login' only, but the SYS login of the CLI checks it too.
A5: there is no --for sys (N50 separates the fields later, test_core_console_access.test_sys_target); --for prp
    says that it sets the SYS login password as well.
Example values only: calls MD<n>xxx, invented passwords.
"""
import io
import unittest
from types import SimpleNamespace
from unittest import mock

import cli  # noqa: F401  (import order: avoids circular imports)


class _UserDB:
    def __init__(self, *entries):
        self.db = {e.call_str: e for e in entries}
        self.save_data = mock.Mock()
        self.save_data_soon = mock.Mock()

    def get_entry(self, call, add_new=True):
        call = str(call).upper()
        if call not in self.db and add_new:
            self.db[call] = SimpleNamespace(call_str=call, auth_password=None)
        return self.db.get(call)


def _entry(call, pw=None):
    return SimpleNamespace(call_str=call, auth_password=pw)


class RightsTabPasswordTest(unittest.TestCase):
    """ A7, without Tk: load and save of the password part of the rights tab on a stand-in """

    def setUp(self):
        from gui.UserDB import guiUserDB_rights as mod
        self.mod = mod
        self.base = _entry('MD1ABC', 'Altes-Passwort-1')
        self.ssid = _entry('MD1ABC-7')
        self.db = _UserDB(self.base, self.ssid)
        for p in (mock.patch.object(mod, 'USER_DB', self.db),
                  mock.patch.object(mod.messagebox, 'showerror')):
            p.start()
            self.addCleanup(p.stop)
        self.error_box = mod.messagebox.showerror
        tab = SimpleNamespace(_current_entry=self.ssid, _pw_var=mock.Mock(),
                              _getTabStr=lambda key: key + ' {}')
        tab._rights = lambda: mod.GUI_PRP_Rights._rights(tab)
        self.tab = tab

    def _rights(self):
        return self.mod.GUI_PRP_Rights._rights(self.tab)

    def _save(self, pw):
        self.tab._pw_var.get.return_value = pw
        self.mod.GUI_PRP_Rights._save_password(self.tab)

    def test_shows_the_password_that_counts(self):
        self.tab._loaded_pw = self._rights().get_auth_password(self.ssid.call_str) or ''
        self.assertEqual(self.tab._loaded_pw, 'Altes-Passwort-1')       # the base call's, not the empty SSID

    def test_new_password_goes_to_the_base_call(self):
        self.tab._loaded_pw = 'Altes-Passwort-1'
        self._save('Neues-Passwort-2')
        self.assertEqual(self.base.auth_password, 'Neues-Passwort-2')
        self.assertIsNone(self.ssid.auth_password)
        self.assertEqual(self._rights().get_auth_password('MD1ABC-7'), 'Neues-Passwort-2')   # what SYS checks
        self.db.save_data.assert_called()           # a replaced password is saved at once (SECURITY>USERDB-21)
        self.error_box.assert_not_called()

    def test_short_password_refused_and_said(self):
        self.tab._loaded_pw = 'Altes-Passwort-1'
        self._save('kurz')
        self.assertEqual(self.base.auth_password, 'Altes-Passwort-1')
        self.assertIsNone(self.ssid.auth_password)
        self.error_box.assert_called_once()
        self.assertIn('8', self.error_box.call_args[0][1])
        self.assertEqual(self.tab._loaded_pw, 'Altes-Passwort-1')

    def test_unchanged_writes_nothing(self):
        self.tab._loaded_pw = 'Altes-Passwort-1'
        with mock.patch('UserDB.rights_manager.PRPRightsManager.set_prp_password') as setter:
            self._save('Altes-Passwort-1')
        setter.assert_not_called()
        self.db.save_data.assert_not_called()

    def test_emptied_removes_it(self):
        self.tab._loaded_pw = 'Altes-Passwort-1'
        self._save('')
        self.assertIsNone(self.base.auth_password)
        self.assertIsNone(self._rights().get_auth_password('MD1ABC-7'))
        self.db.save_data.assert_called()


class LabelAndHelpTest(unittest.TestCase):
    def test_a6_label_names_sys(self):
        from fnc.str_fnc import get_strTab
        for lang in range(11):
            with self.subTest(lang=lang):
                self.assertIn('SYS', get_strTab('password_for_prp_login', lang))

    def test_a5_help_names_sys(self):
        import contextlib
        import os
        import PoPT
        out = io.StringIO()
        with contextlib.redirect_stdout(out), self.assertRaises(SystemExit), \
                mock.patch.dict(os.environ, {'COLUMNS': '1000'}):
            PoPT.parse_args(['--help'])
        self.assertIn('PRP-Admin and SYS login (default; one password until N50)', ' '.join(out.getvalue().split()))

    def test_a5_console_says_it(self):
        import core.console_access as ca
        lines = []
        with mock.patch.object(ca, 'read_password', return_value='Langes-Passwort-3'), \
                mock.patch.object(ca, 'set_password', return_value=''):
            self.assertEqual(ca.run_set_password('MD2XYZ', 'prp', out=lines.append), ca.EXIT_OK)
            self.assertTrue(any('SYS login' in line for line in lines), lines)
            lines.clear()
            self.assertEqual(ca.run_set_password('MD2XYZ', 'telnet', out=lines.append), ca.EXIT_OK)
            self.assertFalse(any('SYS login' in line for line in lines), lines)


if __name__ == '__main__':
    unittest.main()
