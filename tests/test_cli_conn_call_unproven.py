import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""
R43 (Security NIT to 7dd85bd2, MUSS AX25-36): a remote call taken over by an alias resolution or a
'*** reconnected to' line (DEV-AX25 conn.call_unproven) counts like a claimed call in the CLI: no SYS auto
login, no right through the call's right level, the default level for the command list, no UserDB writes.
"""
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from cli_fake import make_cli


class Base(unittest.TestCase):
    def cli(self, unproven, outgoing=True):
        c, _ = make_cli('NODE', call='MD3NOD')
        conn = c._connection
        conn.call_unproven = unproven
        conn.is_incoming_conn = not outgoing
        conn.requested_call = 'MD3NOD'
        conn.fixed_rights_level = ''
        conn.own_port.is_guest_user = None
        return c


class TestAutoLogin(Base):
    def test_no_auto_login_on_unproven_call(self):
        self.assertTrue(self.cli(False)._auto_login_allowed())
        self.assertFalse(self.cli(True)._auto_login_allowed())

    def test_no_auto_login_after_a_node_line(self):
        """ AX25>CLI-8: conn.call_by_line (also 'connected to <start call>') = never an auto login """
        c = self.cli(False)
        c._connection.call_by_line = True
        self.assertFalse(c._auto_login_allowed())
        c._connection.call_by_line = False
        self.assertTrue(c._auto_login_allowed())

    def test_baycom_auto_login_not_started(self):
        c = self.cli(True)
        c._user_db_ent = SimpleNamespace(sys_pw_autologin=True, sys_pw_parm=[], sys_pw='x', sys_pw_type='BAYCOM')
        c._sys_login = None
        self.assertFalse(c._baycom_auto_login())
        self.assertIsNone(c._sys_login)

    def test_only_true_counts_and_errors_fail_closed(self):
        for value in (False, None, 1, 'yes'):
            self.assertFalse(self.cli(value).conn_call_unproven(), value)

        class Conn:
            @property
            def call_unproven(self):
                raise RuntimeError('x')
        c = self.cli(False)
        c._connection = Conn()
        with self.assertLogs('PoPT', level='ERROR'):
            self.assertTrue(c.conn_call_unproven())


class TestRights(Base):
    def test_unproven_and_userdb(self):
        self.assertFalse(self.cli(False).call_unproven())
        self.assertTrue(self.cli(True).call_unproven())

    def test_no_right_through_the_level(self):
        for unproven, expected in ((False, True), (True, False)):
            c = self.cli(unproven)
            c.rights_manager.is_cli_right.return_value = True
            self.assertIs(c.sysop_right('beacon_sysop'), expected, unproven)

    def test_command_list_with_default_level(self):
        c = self.cli(True)
        with patch('cli.cli_main.cliMain.POPT_CFG') as cfg:
            cfg.global_rights = {'default_level': 'basic'}
            self.assertEqual(c._fixed_rights_level, 'basic')
            c.get_allowed_cmds()
        self.assertEqual(c.rights_manager.get_allowed_cli_commands.call_args.kwargs.get('level'), 'basic')
        c = self.cli(False)
        self.assertEqual(c._fixed_rights_level, '')
        c.get_allowed_cmds()
        self.assertNotIn('level', c.rights_manager.get_allowed_cli_commands.call_args.kwargs)

    def test_typ_not_written(self):
        c = self.cli(True)
        c._user_db_ent = SimpleNamespace(TYP='', Software='', software_str='')
        c.stat_identifier = SimpleNamespace(typ='BBS', software='X', id_str='')
        c._set_user_db_software_id()
        self.assertEqual(c._user_db_ent.TYP, '')


if __name__ == '__main__':
    unittest.main()
