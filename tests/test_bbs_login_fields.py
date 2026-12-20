"""BBS login S2: UserDB fields for the BayCom/MD5 login (invented calls and passwords only)."""
import json
import unittest

from cfg_tmpdir import TmpDataDirMixin
import UserDB.UserDBmain  # noqa: F401  the USER_DB singleton loads here, not in a test's temp dir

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


if __name__ == '__main__':
    unittest.main()
