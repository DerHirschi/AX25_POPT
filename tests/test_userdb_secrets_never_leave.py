"""DEV-UserDB G1 (USERDB>BBS-7, PRIO 19): login secrets never leave the User-DB.

bbs_pw (BBS login of the user at our BOX) and sys_pw (our SYS password at a remote station) are stored in the
User-DB file - BayCom positions and the MD5 challenge need the secret itself - but no exit may carry them:
public/sysop info, search, copy to another entry, PRP admin read, the sync/export list and the log.
A new exit belongs in this test. Calls and passwords invented (MD<n>xxx).
"""
import json
import logging
import unittest
from unittest import mock

from cfg_tmpdir import TmpDataDirMixin
import UserDB.UserDBmain, userdb_boot  # noqa: F401  the USER_DB singleton loads here, not in a test's temp dir

BBS_PW, SYS_PW = 'k3x9qZt7mQ', 'p8Rw2vXc5N'
SECRET_FIELDS = ('bbs_pw', 'bbs_pw_type', 'sys_pw', 'sys_pw_parm', 'sys_pw_type', 'sys_pw_autologin',
                 'sys_pw_legacy_popt')


class SecretsNeverLeaveTest(TmpDataDirMixin, unittest.TestCase):
    def setUp(self):
        super().setUp()
        from UserDB.UserDBmain import UserDB, logger as udb_logger
        self.records = []
        real_handle = logging.Logger.handle

        def collect(logger, record):
            self.records.append(record.getMessage())
            return real_handle(logger, record)
        p = mock.patch.object(logging.Logger, 'handle', autospec=True, side_effect=collect)
        p.start()
        self.addCleanup(p.stop)
        # the suite may run with POPT_LOG_LEVEL=WARNING: let the User-DB log everything during this test
        old_level, old_disable = udb_logger.level, logging.root.manager.disable
        udb_logger.setLevel(logging.DEBUG)
        logging.disable(logging.NOTSET)
        self.addCleanup(udb_logger.setLevel, old_level)
        self.addCleanup(logging.disable, old_disable)
        self.db = UserDB()
        ent = self.db.get_entry('MD1ABC', add_new=True)
        ent.Name, ent.QTH, ent.LOC = 'Erika', 'Musterstadt', 'JO31AA'
        ent.bbs_pw, ent.bbs_pw_type = BBS_PW, 'MD5'
        ent.sys_pw, ent.sys_pw_type = SYS_PW, 'BAYCOM'
        self.ent = ent

    def assert_clean(self, text, where):
        text = str(text)
        self.assertNotIn(BBS_PW, text, where)
        self.assertNotIn(SYS_PW, text, where)

    def test_marked_local_only_and_not_public(self):
        from UserDB.UserDBmain import LOCAL_ONLY_FIELDS
        for field in SECRET_FIELDS:
            self.assertIn(field, LOCAL_ONLY_FIELDS, field)          # never synchronised or exported
            self.assertIn(field, self.db.not_public_vars, field)

    def test_info_and_search(self):
        self.assert_clean(json.dumps(self.db.public_info('MD1ABC')), 'public_info')
        self.assert_clean(json.dumps(self.db.sysop_info('MD1ABC')), 'sysop_info')
        self.assert_clean(self.db.search('MD'), 'search')

    def test_copy_to_other_entry(self):
        self.db.get_entry('MD2XYZ', add_new=True)
        self.db.update_var_fm_dbentry('MD1ABC', 'MD2XYZ')
        dst = self.db.get_entry('MD2XYZ', add_new=False)
        self.assertEqual((dst.bbs_pw, dst.sys_pw), ('', ''))
        self.assertEqual(dst.Name, 'Erika')                          # the copy itself works

    def test_prp_admin_read(self):
        from prp.prp_admin.prp_admin_modules import prpAdminMod_userdb as mod
        with mock.patch.object(mod, 'USER_DB', self.db):
            for req in ({'op': 'get', 'call': 'MD1ABC'}, {'op': 'get'}):
                out = mod.AdminUserDBModule._handle_get(mod.AdminUserDBModule, req)
                self.assert_clean(out.decode('utf-8'), req)
                self.assertIn('Erika', out.decode('utf-8'))

    def test_not_in_the_log(self):
        self.db.save_data()
        self.db.public_info('MD1ABC')
        self.db.sysop_info('MD1ABC')
        self.assertTrue(self.records)                                # save_data logs, so the hook works
        for msg in self.records:
            self.assert_clean(msg, 'log')
        with open('data/UserDB.json', encoding='utf-8') as file:                      # stored (needed for BayCom/MD5) ...
            self.assertIn(BBS_PW, file.read())                      # ... only in the sysop's own file


if __name__ == '__main__':
    unittest.main()
