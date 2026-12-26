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


class _TabCase(unittest.TestCase):
    """ without Tk: the password part of the rights tab on a stand-in """

    def setUp(self):
        from gui.UserDB import guiUserDB_rights as mod
        self.mod = mod
        self.base = _entry('MD1ABC', 'Altes-Passwort-1')
        self.ssid = _entry('MD1ABC-7')
        self.db = _UserDB(self.base, self.ssid)
        for p in (mock.patch.object(mod.messagebox, 'showerror'),):
            p.start()
            self.addCleanup(p.stop)
        self.error_box = mod.messagebox.showerror
        # Fern-S2 order 7: the tab saves through the facade (N169: userdb.sys_password_set for this field) on the
        # core's User-DB; the PRP field stays empty here
        from userdb_facade_bench import facade_for
        tab = SimpleNamespace(_current_entry=self.ssid, _pw_var=mock.Mock(), _getTabStr=lambda key: key + ' {}',
                              _prp_new_var=mock.Mock(get=lambda: ''), _prp_remove=False,
                              _pw_refused=lambda what, call, error: self.mod.GUI_PRP_Rights._pw_refused(
                                  self.tab, what, call, error),
                              _user_db_gui=SimpleNamespace(user_db=facade_for(self.db)), winfo_exists=lambda: True)
        self.tab = tab

    def _rights(self):
        from UserDB.rights_manager import PRPRightsManager
        return PRPRightsManager(SimpleNamespace(userDB=self.db))

    def _save(self, pw):
        self.tab._pw_var.get.return_value = pw
        self.mod.GUI_PRP_Rights._save_password(self.tab)



class RightsTabPasswordTest(_TabCase):
    """ A7 / N169: load and save of the SYS password through set_sys_login_password """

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
        with mock.patch('UserDB.rights_manager.PRPRightsManager.set_sys_login_password') as setter:
            self._save('Altes-Passwort-1')
        setter.assert_not_called()
        self.db.save_data.assert_not_called()

    def test_emptied_removes_it(self):
        self.tab._loaded_pw = 'Altes-Passwort-1'
        self._save('')
        self.assertIsNone(self.base.auth_password)
        self.assertIsNone(self._rights().get_auth_password('MD1ABC-7'))
        self.db.save_data.assert_called()


class SsidPasswordTest(_TabCase):
    """ SECURITY>RECHTE-24 MUSS: an older password on an SSID entry must not survive a removal or a new one """

    def setUp(self):
        super().setUp()
        self.base.auth_password = None
        self.ssid.auth_password = 'SSID-Altpasswort-4'

    def test_emptied_also_removes_the_ssid_password(self):
        self.tab._loaded_pw = self._rights().get_auth_password(self.ssid.call_str) or ''
        self.assertEqual(self.tab._loaded_pw, 'SSID-Altpasswort-4')        # shown: the one that counts
        self._save('')
        self.assertIsNone(self.ssid.auth_password)
        self.assertIsNone(self._rights().get_auth_password('MD1ABC-7'))      # the SSID login is closed
        self.db.save_data.assert_called()

    def test_new_one_removes_the_old_ssid_password(self):
        other = _entry('MD1ABC-9', 'Andere-SSID-5')
        self.db.db[other.call_str] = other
        self.tab._loaded_pw = 'SSID-Altpasswort-4'
        self._save('Neues-Passwort-6')
        self.assertEqual(self.base.auth_password, 'Neues-Passwort-6')
        self.assertIsNone(self.ssid.auth_password)
        self.assertIsNone(other.auth_password)
        self._rights().clear_sys_login_password('MD1ABC')
        for call in ('MD1ABC', 'MD1ABC-7', 'MD1ABC-9'):
            self.assertIsNone(self._rights().get_auth_password(call), call)    # nothing comes back

    def test_has_sys_password_sees_the_ssid(self):
        self.assertTrue(self._rights().has_sys_login_password('MD1ABC'))
        self.assertFalse(self._rights().has_prp_password('MD1ABC'))     # N169: the SYS field is no PRP secret
        self._rights().clear_sys_login_password('MD1ABC-7')
        self.assertFalse(self._rights().has_sys_login_password('MD1ABC'))


class PasswordAuditTest(_TabCase):
    """ SECURITY>RECHTE-24 SOLL: a set or removed SYS/PRP password is audited - call only, never the password """

    def setUp(self):
        super().setUp()
        self.sec = mock.Mock()
        p = mock.patch('core.security.get_security', return_value=self.sec)
        p.start()
        self.addCleanup(p.stop)

    def _calls(self):
        return [(c.args, c.kwargs) for c in self.sec.audit.call_args_list]

    def test_gui_set_and_clear(self):
        self.tab._loaded_pw = 'Altes-Passwort-1'
        self._save('Neues-Passwort-2')
        self._save('')
        self.assertEqual(self._calls(), [(('rights', 'sys_pw_set'), {'call': 'MD1ABC', 'by': 'gui'}),
                                         (('rights', 'sys_pw_removed'), {'call': 'MD1ABC', 'by': 'gui'})])

    def test_refused_is_not_audited(self):
        self.tab._loaded_pw = 'Altes-Passwort-1'
        self._save('kurz')
        self.sec.audit.assert_not_called()

    def test_console_prp_and_telnet(self):
        import core.console_access as ca
        offline = mock.Mock(return_value=True)
        rights = mock.Mock(spec=['set_prp_password', 'set_telnet_access'])
        rights.set_prp_password.return_value = ''
        rights.set_telnet_access.return_value = ''
        watch = mock.Mock()
        watch.return_value.not_written.return_value = []
        with mock.patch.object(ca, '_audit_fnc', return_value=offline), \
                mock.patch.object(ca, '_rights_manager', return_value=rights), \
                mock.patch.object(ca, 'FileWatch', watch), mock.patch.object(ca, 'check_writable', return_value=''):
            db = mock.Mock(_save_blocked=False)
            self.assertEqual(ca.set_password('MD2XYZ-2', 'prp', 'Langes-Passwort-3', user_db=db), '')
            self.assertEqual(ca.set_password('MD2XYZ', 'telnet', 'Langes-Passwort-3', user_db=db), '')
        actions = [(c.args, c.kwargs.get('call')) for c in offline.call_args_list]
        self.assertEqual(actions, [(('rights', 'prp_pw_set'), 'MD2XYZ'), (('rights', 'tn_pw_set'), 'MD2XYZ')])
        for c in offline.call_args_list:
            self.assertNotIn('Langes-Passwort-3', repr(c))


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
        self.assertIn('PRP-Admin login (default; stored as a hash), SYS login of the CLI',
                      ' '.join(out.getvalue().split()))

    def test_a5_console_says_it(self):
        import core.console_access as ca
        lines = []
        with mock.patch.object(ca, 'read_password', return_value='Langes-Passwort-3'), \
                mock.patch.object(ca, 'set_password', return_value=''):
            self.assertEqual(ca.run_set_password('MD2XYZ', 'prp', out=lines.append), ca.EXIT_OK)
            self.assertTrue(any('--for sys' in line for line in lines), lines)     # N169: SYS is apart
            lines.clear()
            self.assertEqual(ca.run_set_password('MD2XYZ', 'telnet', out=lines.append), ca.EXIT_OK)
            self.assertFalse(any('SYS login' in line for line in lines), lines)


if __name__ == '__main__':
    unittest.main()
