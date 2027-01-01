"""DEV-UserDB R1 / U11: PRP-Admin SET_USERDB only sets allowed fields with the right type.

Before, 'set' wrote any attribute of the entry (auth_password, telnet_pw_hash, sys_pw, prp_*, call_str ...).
Calls invented (MD<n>xxx); the User-DB is a fake, nothing is written.
"""
import json
import unittest
from unittest import mock

from UserDB.UserDBmain import Client
from prp.prp_admin.prp_admin_modules import prpAdminMod_userdb as mod


class AdminUserDBSetTest(unittest.TestCase):
    def setUp(self):
        self.entry = Client()
        self.entry.call_str, self.entry.Call = 'MD1ABC', 'MD1ABC'
        self.db = mock.MagicMock()
        self.db.get_entry.return_value = self.entry
        p = mock.patch.object(mod, 'USER_DB', self.db)
        p.start()
        self.addCleanup(p.stop)

    def set(self, data, merge=False):
        out = mod.AdminUserDBModule._handle_set({'op': 'set', 'call': 'md1abc', 'data': data, 'merge': merge})
        return json.loads(out.decode('utf-8'))

    def test_public_fields_and_blocked(self):
        res = self.set({'Name': 'Max', 'QTH': 'Musterstadt', 'NODE': ['MD1NOD'], 'blocked': True, 'Connects': 3})
        self.assertEqual(res['status'], 'ok')
        self.assertEqual((self.entry.Name, self.entry.QTH, self.entry.NODE, self.entry.blocked,
                          self.entry.Connects), ('Max', 'Musterstadt', ['MD1NOD'], True, 3))
        self.db.save_data.assert_called_once()

    def test_own_call_never_blocked(self):
        """ E12.58, handbook: an own call (also another SSID of it) is never blocked over PRP admin - all or
            nothing; an unknown station config refuses the block (fail closed); unblock stays possible """
        from cfg.popt_config import POPT_CFG
        with mock.patch.object(POPT_CFG, 'get_stat_CFG_keys', return_value=['MD1ABC-7']):
            res = self.set({'Name': 'Max', 'blocked': True})
            self.assertEqual(res['status'], 'error')
            self.assertEqual(res['reason'], 'own call cannot be blocked')
            self.assertEqual(self.entry.Name, '')
            self.assertFalse(getattr(self.entry, 'blocked', False))
            self.db.save_data.assert_not_called()
            self.entry.blocked = True
            self.assertEqual(self.set({'blocked': False})['status'], 'ok')
            self.assertFalse(self.entry.blocked)
        with mock.patch.object(POPT_CFG, 'get_stat_CFG_keys', side_effect=RuntimeError('cfg')), \
                self.assertLogs('PoPT', 'WARNING'):
            self.assertEqual(self.set({'blocked': True})['status'], 'error')
        with mock.patch.object(POPT_CFG, 'get_stat_CFG_keys', return_value=['MD7OWN']):
            self.assertEqual(self.set({'blocked': True})['status'], 'ok')

    def test_secrets_and_identity_are_rejected_all_or_nothing(self):
        for field in ('rights', 'auth_password', 'telnet_pw_hash', 'telnet_access', 'sys_pw', 'prp_auto_login',
                      'call_str', 'Call', 'SSID', 'AXIP', 'no_such_field'):
            res = self.set({'Name': 'Max', field: 'x'})
            self.assertEqual((res['status'], res['rejected']), ('error', [field]), field)
        self.assertEqual(self.entry.Name, '')               # nothing applied
        self.assertIsNone(self.entry.auth_password)
        self.db.save_data.assert_not_called()
        self.db.get_entry.assert_not_called()                # no entry created for a rejected request

    def test_wrong_types_are_rejected(self):
        for field, value in (('Name', 5), ('blocked', 'yes'), ('Connects', True), ('Connects', '3'),
                             ('NODE', 'MD1NOD'), ('NODE', [1])):
            res = self.set({field: value})
            self.assertEqual(res['status'], 'error', (field, value))

    def test_rights_not_remotely_settable(self):
        # R17 M1 / decision KOORDINATION>USERDB-11: no remote rights until the hashed PRP password (N43 f)
        self.entry.rights = {'no_login': ['QUIT'], 'with_login': []}
        for data in ({'rights': 'admin'}, {'rights': None}, {'rights': {'with_login': ['all']}}):
            res = self.set(data, merge=True)
            self.assertEqual((res['status'], res['rejected']), ('error', ['rights']), data)
        self.assertEqual(self.entry.rights, {'no_login': ['QUIT'], 'with_login': []})
        self.db.save_data.assert_not_called()

    def test_data_must_be_a_dict(self):
        res = self.set(['Name'])
        self.assertEqual(res['status'], 'error')


if __name__ == '__main__':
    unittest.main()
