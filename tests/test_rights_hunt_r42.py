"""DEV-Rechte, rights bug hunt R42 (KOORDINATION 22.12.): rights that change while a session is open.

H1  PRPRightsManager read the levels and the global rights (block list, 'remote access', default level) once per
    connection: the rights editor replaces both dicts, open CLI/PRP sessions kept the old ones until reconnect.
H2  A call blocked mid-session that had logged in with SYS kept the sysop-only commands (cliMain.sysop_right).
H3  SEC checked security_sysop past sysop_right: no remote lock, no unproven-call check, no fixed level.

All calls are invented (MD<n>xxx); no file access, the user DB is a small fake.
"""
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from UserDB.rights_manager import PRPRightsManager

LEVELS = {'guest': {'no_login': ['QUIT'], 'with_login': []},
          'minimal': {'no_login': ['QUIT'], 'with_login': []},
          'basic': {'no_login': ['QUIT', 'NODES'], 'with_login': ['SEC']},
          'club': {'no_login': ['QUIT', 'cli_esc'], 'with_login': []},       # an own level: exactly its lists
          'admin': {'no_login': ['all'], 'with_login': ['all']}}


class _FakeDB:
    def __init__(self, entries):
        self.db = entries

    def get_entry(self, call_str, add_new=True, with_ssid=False):
        call_str = str(call_str).upper()
        return self.db.get(call_str) or self.db.get(call_str.split('-')[0])


def _entry(**kw):
    base = dict(rights=None, blocked=False, auth_password=None, sys_pw='')
    base.update(kw)
    return SimpleNamespace(**base)


class LiveConfigTest(unittest.TestCase):
    """ H1: one manager per connection, the editor changes the config later """

    def setUp(self):
        p = patch('UserDB.rights_manager.POPT_CFG')
        self.cfg = p.start()
        self.addCleanup(p.stop)
        self.cfg.right_level_tab = {k: dict(v) for k, v in LEVELS.items()}
        self.cfg.global_rights = {'default_level': 'basic', 'remote_access_allowed': True, 'block_list': []}
        prp_root = SimpleNamespace(prp_auth=SimpleNamespace(is_authenticated=lambda _c: False), connection=None)
        self.rm = PRPRightsManager(SimpleNamespace(userDB=_FakeDB({'MD2XYZ': _entry(rights='club')})), prp_root)

    def test_block_list_and_remote_access(self):
        self.assertTrue(self.rm.is_remote_access_allowed('MD2XYZ'))
        self.assertFalse(self.rm.is_blocked('MD2XYZ'))
        # the editor stores a new dict (set_global_rights copies)
        self.cfg.global_rights = {'default_level': 'basic', 'remote_access_allowed': True, 'block_list': ['MD2XYZ']}
        self.assertTrue(self.rm.is_blocked('MD2XYZ-3'))
        self.assertFalse(self.rm.is_remote_access_allowed('MD2XYZ'))
        self.cfg.global_rights = {'default_level': 'basic', 'remote_access_allowed': False, 'block_list': []}
        self.assertFalse(self.rm.is_remote_access_allowed('MD2XYZ'))

    def test_level_changed_in_the_editor(self):
        with patch.object(PRPRightsManager, '_send_denied_response', lambda *_a: None):
            self.assertTrue(self.rm.is_function_allowed('MD2XYZ', 'cli_esc'))
            levels = {k: dict(v) for k, v in LEVELS.items()}
            levels['club'] = {'no_login': ['QUIT'], 'with_login': []}
            self.cfg.right_level_tab = levels           # set_right_level_tab: a new dict
            self.assertFalse(self.rm.is_function_allowed('MD2XYZ', 'cli_esc'))

    def test_test_override_still_works(self):
        self.rm._global_rights = {'default_level': 'guest', 'remote_access_allowed': True, 'block_list': []}
        self.assertEqual(self.rm._global_rights['default_level'], 'guest')


if __name__ == '__main__':
    unittest.main()


class CliMidSessionTest(unittest.TestCase):
    """ H2/H3 with the CLI test double (tests/cli_fake.py) """

    def _cli(self, typ='NODE', sysop=True, allowed=()):
        from cli_fake import make_cli
        c, _sent = make_cli(typ, allowed=list(allowed), sysop=sysop)
        c._connection.fixed_rights_level = ''
        c._connection.call_unproven = False
        c._connection.own_port.is_guest_user = None
        return c

    def test_blocked_sys_sysop_loses_sysop_commands(self):
        from cli.cli_main.cliMain import CLI_SYSOP_ONLY_CMDS
        c = self._cli()
        c.rights_manager.is_blocked.return_value = False
        with patch('cli.cli_main.cliMain.is_remote_locked', return_value=False):
            before = [cmd for cmd in c.get_allowed_cmds() if cmd in CLI_SYSOP_ONLY_CMDS]
            self.assertTrue(before)                       # SYS sysop, not blocked: the sysop commands
            c.rights_manager.is_blocked.return_value = True   # blocked while connected
            self.assertEqual(c.get_allowed_cmds(), [])
            self.assertFalse(c.sysop_right())
            c.rights_manager.is_blocked.side_effect = RuntimeError('db')
            self.assertFalse(c.sysop_right())             # fail closed

    def test_sec_goes_through_sysop_right(self):
        from cli.cli_commands.cli_cmd_security import CliCmdSecurity as CliSecurity
        c = self._cli(sysop=False)
        c.rights_manager.is_blocked.return_value = False
        c.rights_manager.is_cli_right.return_value = True     # security_sysop given without login
        c.rights_manager.sys_login_sysop.return_value = False  # a user below admin with the right
        sec = CliSecurity.__new__(CliSecurity)
        sec._cliMain, sec._connection, sec._logTag = c, c._connection, 'test: '
        with patch('cli.cli_main.cliMain.is_remote_locked', return_value=False):
            self.assertFalse(sec._is_sec_sysop())           # E12.09: the right alone, without SYS: no SEC
        c._BaycomAuth_srv._is_auth = True                     # SYS: the named right gives SEC
        with patch('cli.cli_main.cliMain.is_remote_locked', return_value=False):
            self.assertTrue(sec._is_sec_sysop())
        with patch('cli.cli_main.cliMain.is_remote_locked', return_value=True):
            self.assertFalse(sec._is_sec_sysop())            # remote lock: no SEC sysop
        c._connection.call_unproven = True                    # call taken from an alias / 'reconnected to'
        with patch('cli.cli_main.cliMain.is_remote_locked', return_value=False):
            self.assertFalse(sec._is_sec_sysop())
