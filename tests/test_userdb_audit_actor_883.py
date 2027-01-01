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

    def test_sysweb_audit_names_the_remote_admin(self):
        """ E12.78: gui_role_set / gui_pw_set / gui_pw_removed of the System-Web access wrote by 'local' for a
            remote admin; now the actor (only the net_command line named him before) """
        from UserDB import rights_manager as rm
        ent = mock.Mock(gui_role='', gui_pw_hash=None, gui_pw_set='')
        udb = mock.Mock()
        udb.get_entry.return_value = ent
        core = mock.Mock()
        core.get_userDB.return_value = udb
        sec = mock.Mock()
        with mock.patch('core.security.get_security', return_value=sec), \
                mock.patch.object(rm, '_save_change'), actor.running('MD2ADM (admin)'):
            up._sysweb_access_set(core, 'MD1ABC', 'operator', 'Neu-Passwort-4711')
            up._sysweb_password_clear(core, 'MD1ABC')
        got = [(c.args[1], c.kwargs.get('by')) for c in sec.audit.call_args_list]
        self.assertEqual(got, [('gui_role_set', 'MD2ADM (admin)'), ('gui_pw_set', 'MD2ADM (admin)'),
                               ('gui_pw_removed', 'MD2ADM (admin)')])
        self.assertNotIn('Neu-Passwort-4711', repr(sec.audit.call_args_list))


if __name__ == '__main__':
    unittest.main()
