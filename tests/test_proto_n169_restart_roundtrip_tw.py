"""
N169 MUSS M1 (found by DEV-UserDB, fixed by DEV-Rechte in 7e4bd655a): the PRP migration ran at every start, so a
removed PRP password came back as H(SYS). Independent test of DEV-Testwache with the REAL UserDB: real save to a
file, real load by a new UserDB(), over several starts. The user DB file lives in a temp directory
(UserDBmain.CFG_user_db_json / CFG_user_db patched), nothing of data/ is read.

  old file     an entry from before N169 (no prp_pw_sha256 key, auth_password set): start 1 migrates it to
               H(auth_password), starts 2 and 3 keep it, the SYS password stays
  PRP removed  after the migration the PRP password is removed (clear_prp_password, saved): starts 2-4 no PRP
  only SYS     a new entry gets only a SYS password (set_sys_login_password): starts 2-4 no PRP secret
  SYS changed  PRP set, then SYS changed: the PRP secret stays the one that was set, over the starts
Counter-check: on 423e7a766 (migration at every start) 'PRP removed' and 'only SYS' are red.
Invented calls (MD<n>xxx), test passwords only.
"""
import cli  # noqa: F401  (import order)
import hashlib
import json
import os
import shutil
import tempfile
import unittest
from types import SimpleNamespace
from unittest import mock

from UserDB import UserDBmain
from UserDB.rights_manager import PRPRightsManager

PW = 'Altes-SYS-Pw-169x'
PW2 = 'Neues-SYS-Pw-169y'
PRP = 'Eigenes-PRP-Pw-169z'
H = lambda pw: hashlib.sha256(pw.encode('utf-8')).hexdigest()     # noqa: E731
STARTS = 3


class Restarts(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.json = os.path.join(self.tmp, 'UserDB.json')
        for name, value in (('CFG_user_db_json', self.json), ('CFG_user_db', os.path.join(self.tmp, 'UserDB.popt')),
                            ('CFG_user_db_json_bak', self.json + '.bak')):
            if hasattr(UserDBmain, name):
                p = mock.patch.object(UserDBmain, name, value)
                p.start()
                self.addCleanup(p.stop)
        p = mock.patch('core.security.get_security', side_effect=RuntimeError('no audit in this test'))
        p.start()
        self.addCleanup(p.stop)

    def start(self):
        """ one PoPT start: a new UserDB() loads the file; its rights manager like the core builds it """
        udb = UserDBmain.UserDB()
        self.assertFalse(getattr(udb, '_save_blocked', False), 'the test file must be loadable')
        return udb, PRPRightsManager(SimpleNamespace(userDB=udb))

    def save(self, udb):
        udb.save_data()
        self.assertTrue(os.path.isfile(self.json))

    def field(self, udb, call, name):
        return getattr(udb.get_entry(call, add_new=False), name, None)

    def write_old_file(self, call, password):
        """ an entry as a version before N169 saved it: its JSON has no prp_pw_sha256 key """
        udb, _ = self.start()
        udb.get_entry(call, add_new=True).auth_password = password
        self.save(udb)
        with open(self.json, encoding='utf-8') as f:
            data = json.load(f)
        data[call].pop('prp_pw_sha256', None)
        with open(self.json, 'w') as f:
            json.dump(data, f)

    # ------------------------------------------------------------------
    def test_old_file_migrated_once_and_kept(self):
        self.write_old_file('MD1ABC', PW)
        for n in range(1, STARTS + 1):
            udb, rm = self.start()
            self.assertEqual(self.field(udb, 'MD1ABC', 'prp_pw_sha256'), H(PW), f'start {n}')
            self.assertEqual(rm.get_sys_login_password('MD1ABC'), PW, f'start {n}: SYS stays')
            self.save(udb)

    def test_removed_prp_stays_removed(self):
        self.write_old_file('MD1ABC', PW)
        udb, rm = self.start()
        self.assertEqual(self.field(udb, 'MD1ABC', 'prp_pw_sha256'), H(PW))
        rm.clear_prp_password('MD1ABC')
        self.save(udb)
        for n in range(2, STARTS + 2):
            udb, rm = self.start()
            self.assertFalse(self.field(udb, 'MD1ABC', 'prp_pw_sha256'), f'start {n}: the removed PRP came back')
            self.assertIsNone(rm.get_prp_secret('MD1ABC'), f'start {n}')
            self.assertEqual(rm.get_sys_login_password('MD1ABC'), PW, f'start {n}: SYS stays')
            self.save(udb)

    def test_only_sys_never_becomes_prp(self):
        udb, rm = self.start()
        self.assertEqual(rm.set_sys_login_password('MD2ABC', PW2), '')
        self.save(udb)
        for n in range(2, STARTS + 2):
            udb, rm = self.start()
            self.assertEqual(rm.get_sys_login_password('MD2ABC'), PW2, f'start {n}')
            self.assertFalse(self.field(udb, 'MD2ABC', 'prp_pw_sha256'), f'start {n}: SYS became a PRP secret')
            self.save(udb)

    def test_sys_changed_prp_stays(self):
        udb, rm = self.start()
        self.assertEqual(rm.set_prp_password('MD3ABC', PRP), '')
        self.assertEqual(rm.set_sys_login_password('MD3ABC', PW), '')
        self.save(udb)
        udb, rm = self.start()
        self.assertEqual(rm.set_sys_login_password('MD3ABC', PW2), '')
        self.save(udb)
        for n in range(3, STARTS + 3):
            udb, rm = self.start()
            self.assertEqual(self.field(udb, 'MD3ABC', 'prp_pw_sha256'), H(PRP), f'start {n}')
            self.assertEqual(rm.get_sys_login_password('MD3ABC'), PW2, f'start {n}')
            self.save(udb)


if __name__ == '__main__':
    unittest.main()
