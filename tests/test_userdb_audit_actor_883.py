import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""SECURITY 883 KANN: the User-DB audit names who ran the command (core.ui_port.actor) - a remote admin
'MD2ADM (admin)', the local GUI and outside a UI command 'gui' as before. Calls invented (MD<n>xxx)."""
import unittest
from unittest import mock

from core.ui_port import actor
from UserDB import userdb_ui_port as up


class TestAuditActor(unittest.TestCase):
    def test_by_follows_the_actor(self):
        for who in ('MD2ADM (admin)', 'net (admin)'):
            with self.subTest(who=who), actor.running(who):
                self.assertEqual(who, up._by())

    def test_counter_check_local_and_no_actor_gui(self):
        self.assertEqual('gui', up._by())
        with actor.running('local'):
            self.assertEqual('gui', up._by())

    def test_game_invite_off_audit_names_the_remote_admin(self):
        udb = mock.Mock()
        udb.get_game_invite.return_value = 'online'
        udb.set_game_invite.return_value = True
        core = mock.Mock()
        core.get_userDB.return_value = udb
        with mock.patch.object(up, '_audit') as audit, mock.patch('UserDB.UserDBmain.save_soon'), \
                actor.running('MD2ADM (admin)'):
            up._game_invite_off(core, 'MD1ABC')
        audit.assert_called_once_with('game_invite_off', call='MD1ABC', by='MD2ADM (admin)', old='online')


if __name__ == '__main__':
    unittest.main()
