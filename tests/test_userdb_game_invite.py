"""PRIO 79 (game lobby): UserDB field game_invite - opt-in only by the user himself.

Agreed with DEV-Plan-Automation (PLAN-AUTOMATION>USERDB-1/-2). Calls invented (MD<n>xxx).
"""
import unittest

from cfg_tmpdir import TmpDataDirMixin
import UserDB.UserDBmain, userdb_boot  # noqa: F401  the USER_DB singleton loads here, not in a test's temp dir


class GameInviteTest(TmpDataDirMixin, unittest.TestCase):
    def setUp(self):
        super().setUp()
        from UserDB.UserDBmain import UserDB
        self.db = UserDB()
        self.db.get_entry('MD1ABC', add_new=True)

    def test_default_off_and_unknown(self):
        self.assertEqual(self.db.get_game_invite('MD1ABC'), 'off')
        self.assertEqual(self.db.get_game_invite('MD9ZZZ'), 'off')
        self.assertEqual(self.db.get_game_invite(None), 'off')

    def test_only_owner_turns_on(self):
        self.assertFalse(self.db.set_game_invite('MD1ABC', 'online'))
        self.assertFalse(self.db.set_game_invite('MD1ABC', 'pn', by_owner='yes'))
        self.assertEqual(self.db.get_game_invite('MD1ABC'), 'off')
        self.assertTrue(self.db.set_game_invite('MD1ABC-7', 'pn', by_owner=True))     # SSID -> base call
        self.assertEqual(self.db.get_game_invite('MD1ABC'), 'pn')
        self.assertEqual(self.db.get_game_invite('MD1ABC-3'), 'pn')
        self.assertTrue(self.db.set_game_invite('MD1ABC', 'off'))                     # sysop may turn off
        self.assertEqual(self.db.get_game_invite('MD1ABC'), 'off')

    def test_bad_values_and_no_new_entry(self):
        self.assertFalse(self.db.set_game_invite('MD1ABC', 'all', by_owner=True))
        self.assertFalse(self.db.set_game_invite('MD9ZZZ', 'online', by_owner=True))
        self.assertIsNone(self.db.get_entry('MD9ZZZ', add_new=False))
        self.db.get_entry('MD1ABC', add_new=False).game_invite = 'everyone'           # broken file value
        self.assertEqual(self.db.get_game_invite('MD1ABC'), 'off')

    def test_local_only_not_public_not_copied(self):
        from UserDB.UserDBmain import LOCAL_ONLY_FIELDS
        self.assertIn('game_invite', LOCAL_ONLY_FIELDS)
        self.assertIn('game_invite', self.db.not_public_vars)
        self.db.set_game_invite('MD1ABC', 'online', by_owner=True)
        self.db.get_entry('MD2ABC', add_new=True).game_invite = ''
        self.db.update_var_fm_dbentry('MD1ABC', 'MD2ABC')
        self.assertEqual(self.db.get_game_invite('MD2ABC'), 'off')


if __name__ == '__main__':
    unittest.main()
