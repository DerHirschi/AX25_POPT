"""BBS login S2: UserDB fields for the BayCom/MD5 login (invented calls and passwords only)."""
import json
import unittest

from cfg_tmpdir import TmpDataDirMixin
import UserDB.UserDBmain, userdb_boot  # noqa: F401  the USER_DB singleton loads here, not in a test's temp dir

FIELDS = ('bbs_pw', 'bbs_pw_type', 'sys_pw_type')


class TestLoginFields(TmpDataDirMixin, unittest.TestCase):
    def test_defaults(self):
        from UserDB.UserDBmain import Client
        ent = Client()
        self.assertEqual((ent.bbs_pw, ent.bbs_pw_type, ent.sys_pw_type), ('', 'OFF', 'BAYCOM'))

    def test_private(self):
        from UserDB.UserDBmain import UserDB
        db = UserDB()
        for key in FIELDS:
            self.assertIn(key, db.not_public_vars)

    def test_not_readable_over_prp_admin(self):
        from prp.prp_admin.prp_admin_modules.prpAdminMod_userdb import _CLIENT_ATTRS
        for key in FIELDS + ('sys_pw', 'auth_password'):
            self.assertNotIn(key, _CLIENT_ATTRS)

    def test_roundtrip_and_old_entries(self):
        from UserDB.UserDBmain import UserDB
        with open('data/UserDB.json', 'w') as file:
            json.dump({'MD1ABC': {'call_str': 'MD1ABC', 'Call': 'MD1ABC', 'SSID': 0, 'Name': 'Erika'}}, file)
        db = UserDB()
        ent = db.get_entry('MD1ABC', add_new=False)
        self.assertEqual((ent.bbs_pw, ent.bbs_pw_type, ent.sys_pw_type), ('', 'OFF', 'BAYCOM'))   # old entry
        ent.bbs_pw, ent.bbs_pw_type, ent.sys_pw_type = 'k3x9qZt7', 'MD5', 'MD5'
        db.save_data()
        ent2 = UserDB().get_entry('MD1ABC', add_new=False)
        self.assertEqual((ent2.bbs_pw, ent2.bbs_pw_type, ent2.sys_pw_type), ('k3x9qZt7', 'MD5', 'MD5'))

    def test_password_is_not_copied_between_entries(self):
        from UserDB.UserDBmain import UserDB
        db = UserDB()
        src = db.get_entry('MD1ABC', add_new=True)
        src.bbs_pw, src.bbs_pw_type = 'k3x9qZt7', 'BAYCOM'
        db.get_entry('MD2XYZ', add_new=True)
        db.update_var_fm_dbentry('MD1ABC', 'MD2XYZ')
        dst = db.get_entry('MD2XYZ', add_new=False)
        self.assertEqual((dst.bbs_pw, dst.bbs_pw_type), ('', 'OFF'))


class TestGuiBbsPwAnswer(unittest.TestCase):
    """ Fern-S2 order 7: the core's refusal of a short stored BAYCOM password shows the window's warning """

    def test_refusal_warns_other_errors_do_not(self):
        """ the short BAYCOM password has its own warning; since R71 #6 (e9653a30f, never a silent loss) any other
        refusal warns too (userdb_entry_not_saved) and reads the entry again; a success and a closing window say
        nothing. The window always has current_ent (UserDB.__init__) - the stub as well. """
        from types import SimpleNamespace
        from unittest.mock import call, patch
        from gui.UserDB import guiUserDB as mod
        reloaded = []
        win = SimpleNamespace(_getTabStr=lambda k: '{} {}' if k == 'userdb_entry_not_saved' else k, _quit=False,
                              current_ent=SimpleNamespace(call_str='MD1ABC'), _reload_entry=reloaded.append)
        after = []
        with patch.object(mod, 'WarningMsg') as warn:
            done = mod.UserDB._fields_sent(win, lambda ok, error: after.append((ok, error)))
            done(False, 'userdb_bbs_pw_short')
            warn.assert_called_once_with('userdb_bbs_pw', 'userdb_bbs_pw_short')
            done(True, '')
            self.assertEqual(warn.call_count, 1)
            done(False, 'MD1ABC: own account from afar')
            self.assertEqual(warn.call_args_list[-1], call('user_db', 'MD1ABC MD1ABC: own account from afar'))
            win._quit = True
            done(False, 'late answer')
            self.assertEqual(warn.call_count, 2)
        self.assertEqual(reloaded, ['MD1ABC'])
        self.assertEqual(after, [(False, 'userdb_bbs_pw_short'), (True, ''), (False, 'MD1ABC: own account from afar'),
                                 (False, 'late answer')])


class TestGuiSaveBbsPw(unittest.TestCase):
    """ Review R17b S4: the UserDB editor keeps the ALTER rules (BAYCOM >= 5 characters, max 39). """
    def run_save(self, pw, typ, clear=False, old=('old', 'MD5')):
        from types import SimpleNamespace
        from unittest.mock import patch
        from gui.UserDB import guiUserDB as mod
        var = lambda value: SimpleNamespace(get=lambda: value, set=lambda v: None)
        win = SimpleNamespace(_bbs_pw_var=var(pw), _bbs_pw_type_var=var(typ), _getTabStr=lambda k: k,
                              current_ent=SimpleNamespace(bbs_pw=old[0], bbs_pw_type=old[1]), _bbs_pw_clear=clear,
                              _after_bbs_pw_save=lambda: None)
        with patch.object(mod, 'WarningMsg') as warn, patch.object(mod, 'InfoMsg') as info:
            mod.UserDB._save_bbs_pw(win)
        return win.current_ent, warn.called, info.called

    def test_rules(self):
        ent, warn, _ = self.run_save('a b c d', 'BAYCOM')
        self.assertTrue(warn)
        self.assertEqual((ent.bbs_pw, ent.bbs_pw_type), ('old', 'MD5'))          # unchanged
        ent, warn, _ = self.run_save('abcde', 'BAYCOM')
        self.assertEqual((ent.bbs_pw, ent.bbs_pw_type, warn), ('abcde', 'BAYCOM', False))
        ent, warn, _ = self.run_save('ab', 'MD5')
        self.assertEqual((ent.bbs_pw, ent.bbs_pw_type, warn), ('ab', 'MD5', False))
        ent, _, info = self.run_save('x' * 50, 'MD5')
        self.assertEqual((len(ent.bbs_pw), info), (39, True))
        ent, warn, _ = self.run_save('', 'MD5', old=('', 'OFF'))
        self.assertEqual((ent.bbs_pw, ent.bbs_pw_type, warn), ('', 'OFF', False))

    def test_g2_empty_field_keeps_the_stored_password(self):
        # G2 (USERDB>BBS-7): the stored password is never loaded into the field; empty = keep it
        ent, warn, _ = self.run_save('', 'MD5', old=('abcdefg', 'BAYCOM'))
        self.assertEqual((ent.bbs_pw, ent.bbs_pw_type, warn), ('abcdefg', 'MD5', False))   # type may change
        # stored 'old' is too short for BAYCOM: Fern-S2 order 7 - the window never sees a stored password, the
        # core refuses it (userdb.entry_set -> 'userdb_bbs_pw_short', type kept; test_userdb_ui_port) and the
        # window shows the same warning then (TestGuiBbsPwAnswer)
        ent, warn, _ = self.run_save('', 'BAYCOM')
        self.assertEqual((ent.bbs_pw, ent.bbs_pw_type, warn), ('old', 'BAYCOM', False))
        ent, warn, _ = self.run_save('', 'OFF', old=('abcdefg', 'MD5'))
        self.assertEqual((ent.bbs_pw, ent.bbs_pw_type), ('abcdefg', 'OFF'))               # off, password kept

    def test_g2_delete_clears_password_and_type(self):
        ent, warn, _ = self.run_save('ignored-new', 'MD5', clear=True)
        self.assertEqual((ent.bbs_pw, ent.bbs_pw_type, warn), ('', 'OFF', False))      # like A PW OFF

    def test_g2_state_never_shows_the_password(self):
        from types import SimpleNamespace
        from gui.UserDB import guiUserDB as mod
        shown = []
        win = SimpleNamespace(_getTabStr=lambda k: k, _bbs_pw_clear=False,
                              _bbs_pw_state_var=SimpleNamespace(set=shown.append),
                              current_ent=SimpleNamespace(bbs_pw='k3x9qZt7'))
        mod.UserDB._update_bbs_pw_state(win)
        win.current_ent.bbs_pw = ''
        mod.UserDB._update_bbs_pw_state(win)
        win._bbs_pw_clear = True
        mod.UserDB._update_bbs_pw_state(win)
        self.assertEqual(shown, ['userdb_pw_state_set', 'userdb_pw_state_unset',
                                 'userdb_pw_state_clear'])


if __name__ == '__main__':
    unittest.main()
