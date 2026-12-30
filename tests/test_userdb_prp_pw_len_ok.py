"""PRIO 104 K-4 (SECURITY>PRP-66, KOORDINATION R71): the mark prp_pw_len_ok of the PRP password. Only setting the
PRP password writes it, as a bool: at least PRP_PW_GOOD_LEN (10) characters or not - never the length, never the
password. rights.prp_pw_len_ok(call) -> True / False / None (None = unknown: no PRP password, set before R71 or
migrated). The PRP console only warns with it. Real save and reload of the user DB, an upgrade from a 2.127.88
file (no key prp_pw_len_ok). Invented calls and passwords.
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
from UserDB.rights_manager import PRPRightsManager, PRP_PW_GOOD_LEN, PRP_PW_LEN_FIELD

LONG = 'Lang-genug-PRP-71'          # 17
TEN = 'Zehn-Zei10'                  # exactly 10
SHORT = 'Kurz-PRP9'                 # 9 (allowed before C6; since R82 the minimum is 10)
H = lambda pw: hashlib.sha256(pw.encode('utf-8')).hexdigest()     # noqa: E731


class PwLenOk(unittest.TestCase):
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
        for target, kw in (('core.security.get_security', {'side_effect': RuntimeError('no audit in this test')}),
                           ('UserDB.rights_manager._audit_password', {'return_value': None})):
            p = mock.patch(target, **kw)
            p.start()
            self.addCleanup(p.stop)

    def start(self):
        udb = UserDBmain.UserDB()
        self.assertFalse(getattr(udb, '_save_blocked', False))
        return udb, PRPRightsManager(SimpleNamespace(userDB=udb))

    def disk(self):
        with open(self.json, encoding='utf-8') as f:
            return json.load(f)

    def test_set_long_short_and_ten(self):
        self.assertEqual(PRP_PW_GOOD_LEN, 10)
        udb, rm = self.start()
        self.assertIsNone(rm.prp_pw_len_ok('MD1ABC'))                    # no PRP password: unknown
        for pw in (LONG, TEN):
            self.assertEqual(rm.set_prp_password('MD1ABC', pw), '')
            self.assertIs(rm.prp_pw_len_ok('MD1ABC'), True, pw)
            self.assertIs(rm.prp_pw_len_ok('MD1ABC-7'), True, 'an SSID asks its base call')
        # C6 (R82): a short one is refused and leaves the mark as it was
        self.assertIn('10', rm.set_prp_password('MD1ABC', SHORT))
        self.assertIs(rm.prp_pw_len_ok('MD1ABC'), True)
        with self._old_rules():
            self.assertEqual(rm.set_prp_password('MD1ABC', SHORT), '')
        self.assertIs(rm.prp_pw_len_ok('MD1ABC'), False)

    @staticmethod
    def _old_rules():
        """ a password set under the rules before C6 (8 characters allowed) """
        return mock.patch('prp.prp_password.check_prp_password', return_value='')

    def test_saved_as_bool_only_and_kept_over_restarts(self):
        udb, rm = self.start()
        with self._old_rules():
            rm.set_prp_password('MD1ABC', SHORT)
        udb.save_data()
        raw = self.disk()['MD1ABC']
        self.assertIs(raw[PRP_PW_LEN_FIELD], False)
        text = json.dumps(raw)
        self.assertNotIn(SHORT, text)
        self.assertNotIn('"%s": %d' % (PRP_PW_LEN_FIELD, len(SHORT)), text)
        for _ in range(2):
            udb, rm = self.start()
            self.assertIs(rm.prp_pw_len_ok('MD1ABC'), False)

    def test_clear_makes_it_unknown_over_a_restart(self):
        udb, rm = self.start()
        rm.set_prp_password('MD1ABC', LONG)
        rm.clear_prp_password('MD1ABC')
        self.assertIsNone(rm.prp_pw_len_ok('MD1ABC'))
        udb.save_data()
        self.assertIsNone(self.disk()['MD1ABC'].get(PRP_PW_LEN_FIELD))
        udb, rm = self.start()
        self.assertIsNone(rm.prp_pw_len_ok('MD1ABC'))

    def test_upgrade_from_2_127_88(self):
        """ a 2.127.88 file: PRP secret (N169), no key prp_pw_len_ok - unknown until the password is set again """
        udb, rm = self.start()
        udb.get_entry('MD2ABC', add_new=True).prp_pw_sha256 = H(LONG)
        udb.save_data()
        data = self.disk()
        for entry in data.values():
            entry.pop(PRP_PW_LEN_FIELD, None)
        with open(self.json, 'w') as f:
            json.dump(data, f)
        udb, rm = self.start()
        self.assertEqual(udb.get_entry('MD2ABC', add_new=False).prp_pw_sha256, H(LONG))
        self.assertIsNone(rm.prp_pw_len_ok('MD2ABC'))
        rm.set_prp_password('MD2ABC', LONG)
        udb.save_data()
        udb, rm = self.start()
        self.assertIs(rm.prp_pw_len_ok('MD2ABC'), True)

    def test_migrated_from_sys_is_unknown(self):
        """ an entry from before N169 gets H(SYS) by the migration: its length was never checked here """
        udb, _rm = self.start()
        udb.get_entry('MD3ABC', add_new=True).auth_password = LONG
        udb.save_data()
        data = self.disk()
        data['MD3ABC'].pop('prp_pw_sha256', None)
        data['MD3ABC'].pop(PRP_PW_LEN_FIELD, None)
        with open(self.json, 'w') as f:
            json.dump(data, f)
        udb, rm = self.start()
        self.assertEqual(udb.get_entry('MD3ABC', add_new=False).prp_pw_sha256, H(LONG))
        self.assertIsNone(rm.prp_pw_len_ok('MD3ABC'))

    def test_mark_without_secret_counts_nothing(self):
        """ a mark left on an entry without a PRP secret (stale) says nothing: None """
        udb, rm = self.start()
        setattr(udb.get_entry('MD4ABC', add_new=True), PRP_PW_LEN_FIELD, True)
        self.assertIsNone(rm.prp_pw_len_ok('MD4ABC'))

    def test_ssid_entry_and_its_removal(self):
        """ an older secret on an SSID entry (U7) is used while the base call has none; setting the base call's
            removes the SSID's secret and its mark (False too) """
        udb, rm = self.start()
        ssid = udb.get_entry('MD5ABC-2', add_new=True)
        ssid.prp_pw_sha256, ssid.prp_pw_len_ok = H(SHORT), False
        self.assertIs(rm.prp_pw_len_ok('MD5ABC-2'), False)
        rm.set_prp_password('MD5ABC', LONG)
        self.assertIsNone(ssid.prp_pw_sha256)
        self.assertIsNone(ssid.prp_pw_len_ok)
        self.assertIs(rm.prp_pw_len_ok('MD5ABC-2'), True)

    def test_local_only_and_not_public(self):
        udb, _rm = self.start()
        self.assertIn(PRP_PW_LEN_FIELD, UserDBmain.LOCAL_ONLY_FIELDS)
        self.assertIn(PRP_PW_LEN_FIELD, udb.not_public_vars)
        self.assertTrue(hasattr(UserDBmain.Client, PRP_PW_LEN_FIELD))
        self.assertIsNone(UserDBmain.Client.prp_pw_len_ok)

    def test_unreadable_is_unknown(self):
        udb, rm = self.start()
        rm.set_prp_password('MD6ABC', LONG)
        with mock.patch.object(PRPRightsManager, '_rights_entries', side_effect=RuntimeError('x')), \
                self.assertLogs('PoPT', level='WARNING') as cm:
            self.assertIsNone(rm.prp_pw_len_ok('MD6ABC'))
        self.assertIn('length mark unreadable', ''.join(cm.output))


if __name__ == '__main__':
    unittest.main()
