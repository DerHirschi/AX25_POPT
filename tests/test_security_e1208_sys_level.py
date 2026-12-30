"""E12.08 (Testwache blackbox R83, DEV-Security): SYS gives only the rights of the own level.

Before the fix a correct SYS answer made every station the station sysop, whatever its level: guest or basic with
a SYS password got TNLOG (full IPs of all Telnet users), UDB LIST, DUMP, DEBUG, SCHED, TEXT, AUDIT, the routing
changes and BEACON writes. The manual (H sys, H sec, Rechte-Stufen und SYS-Login): the 'with login' list of the
level counts after SYS; all sysop commands only with the level admin (or custom rights of the call with 'all'),
not extended, although it has 'all' after the login. SEC needs SYS on admin or the right security_sysop, named
in the level or custom rights (never through 'all').

Matrix (NODE CLI, AX.25 radio way; the way never changes the rights, test_rights_way_matrix):

| level (role)        | SYS | sysop commands | SEC | is_sysop_login | is_sysop_auth (routing) |
|---------------------|-----|----------------|-----|----------------|-------------------------|
| guest (guest)       | yes | none           | no  | no             | no                      |
| basic (user)        | yes | none           | no  | no             | no                      |
| extended (operator) | yes | none           | no  | no             | no                      |
| admin (sysop)       | yes | all            | yes | yes            | yes                     |
| admin (sysop)       | no  | none           | no  | no             | no                      |

Function rights stay as they were: basic with security_sysop or routing_sysop gets exactly that one, with or
without SYS. Fern-GUI, Web and PRP are not touched (only the CLI check).
"""
import unittest
from types import SimpleNamespace

from test_rights_way_matrix import _Matrix, CALLERS
from cli.cli_const import CLI_RIGHT_ROUTING_SYSOP, CLI_RIGHT_SECURITY_SYSOP, CLI_SYSOP_ONLY_CMDS
from UserDB.rights_manager import PRPRightsManager

# the sysop commands of the NODE CLI the blackbox run reached with guest/basic + SYS, plus the other sysop-only ones
SYSOP_CMDS = frozenset(CLI_SYSOP_ONLY_CMDS) | {'TNLOG', 'SEC'}
WAY = 'L2'
# (level, SYS login): True = station sysop after SYS
MATRIX = (
    ('guest', True, False),
    ('basic', True, False),
    ('extended', True, False),
    ('admin', True, True),
    ('admin', False, False),
)


class _SysLevel(_Matrix):
    def setUp(self):
        super().setUp()
        # live configs: SEC in the 'with login' list of basic (cfg migration security cli_rights 1)
        self.levels['basic']['with_login'] = list(self.levels['basic']['with_login']) + ['SEC']

    def sys_cell(self, level, sys_login, cli_typ='NODE'):
        c = super().cell(WAY, level, cli_typ)
        c.cli._BaycomAuth_srv = SimpleNamespace(is_auth=sys_login)
        return c


class TestSysGivesOnlyTheOwnLevel(_SysLevel):
    def test_matrix(self):
        for level, sys_login, sysop in MATRIX:
            with self.subTest(level=level, sys=sys_login):
                cli_ = self.sys_cell(level, sys_login).cli
                self.assertIs(cli_.is_sysop_login, sysop)
                self.assertIs(cli_.is_sysop_auth, sysop)
                self.assertIs(cli_.sysop_right(CLI_RIGHT_SECURITY_SYSOP), sysop)
                cmds = set(cli_.get_allowed_cmds())
                sysop_here = SYSOP_CMDS & set(cli_._command_set)
                self.assertTrue({'TNLOG', 'SEC', 'DUMP', 'AUDIT'} <= sysop_here)
                if sysop:
                    self.assertEqual(cmds & sysop_here, sysop_here)
                else:
                    self.assertEqual(cmds & sysop_here, set(), 'HELP shows only what goes')
                self.assertIn('SYS', cmds)

    def test_guest_and_basic_keep_their_level_after_sys(self):
        """ SYS on guest/basic: exactly the commands of the level with login, nothing more """
        for level in ('guest', 'basic'):
            with self.subTest(level=level):
                without = set(self.sys_cell(level, False).cli.get_allowed_cmds())
                with_sys = set(self.sys_cell(level, True).cli.get_allowed_cmds())
                self.assertLessEqual(with_sys - without, set(), with_sys - without)

    def test_box_sysop_commands(self):
        """ BOX: the held mails and the mail server commands follow the same rule """
        for level, sys_login, sysop in MATRIX:
            with self.subTest(level=level, sys=sys_login):
                cli_ = self.sys_cell(level, sys_login, 'BOX').cli
                self.assertIs(cli_.sysop_right(), sysop)
                self.assertIs(cli_.sysop_right('bbs_hold_view'), sysop)

    def test_sys_still_proves_the_call(self):
        """ SYS stays the proof of the own call (own mail password, FS uploads): sys_logged_in """
        for level, sys_login, _sysop in MATRIX:
            with self.subTest(level=level, sys=sys_login):
                self.assertIs(self.sys_cell(level, sys_login).cli.sys_logged_in(), sys_login)


class TestFunctionRightsUnchanged(_SysLevel):
    def _basic_with(self, right):
        entry = self.db.get_entry(CALLERS['basic'], add_new=False)
        entry.rights = {'no_login': ['QUIT', 'BYE', 'SEC', right], 'with_login': []}

    def test_security_sysop_gives_sec_with_and_without_sys(self):
        self._basic_with(CLI_RIGHT_SECURITY_SYSOP)
        for sys_login in (False, True):
            with self.subTest(sys=sys_login):
                cli_ = self.sys_cell('basic', sys_login).cli
                self.assertTrue(cli_.sysop_right(CLI_RIGHT_SECURITY_SYSOP))
                self.assertIn('SEC', cli_.get_allowed_cmds())
                self.assertFalse(cli_.is_sysop_login)
                self.assertNotIn('TNLOG', cli_.get_allowed_cmds())

    def test_routing_sysop_only_routing(self):
        self._basic_with(CLI_RIGHT_ROUTING_SYSOP)
        for sys_login in (False, True):
            with self.subTest(sys=sys_login):
                cli_ = self.sys_cell('basic', sys_login).cli
                self.assertTrue(cli_.is_sysop_auth)
                self.assertFalse(cli_.is_sysop_login)
                self.assertFalse(cli_.sysop_right(CLI_RIGHT_SECURITY_SYSOP))

    def test_custom_all_with_login_is_sysop(self):
        entry = self.db.get_entry(CALLERS['basic'], add_new=False)
        entry.rights = {'no_login': ['QUIT', 'BYE'], 'with_login': ['all']}
        self.assertTrue(self.sys_cell('basic', True).cli.is_sysop_login)
        self.assertFalse(self.sys_cell('basic', False).cli.is_sysop_login)


class TestFailClosed(_SysLevel):
    def test_no_level_check_no_sysop(self):
        cli_ = self.sys_cell('admin', True).cli
        cli_.rights_manager = SimpleNamespace(is_blocked=lambda call: False)
        self.assertFalse(cli_.is_sysop_login)

    def test_error_no_sysop(self):
        cli_ = self.sys_cell('admin', True).cli

        def boom(*_a, **_k):
            raise RuntimeError('x')
        cli_.rights_manager.sys_login_sysop = boom
        self.assertFalse(cli_.is_sysop_login)

    def test_remote_access_off(self):
        self.glb['remote_access_allowed'] = False
        rm = PRPRightsManager(SimpleNamespace(userDB=self.db))
        self.assertFalse(rm.sys_login_sysop(CALLERS['admin']))

    def test_fixed_level_wins(self):
        """ A call taken over by an alias gets the default level, never the admin level of the call """
        rm = PRPRightsManager(SimpleNamespace(userDB=self.db))
        self.assertTrue(rm.sys_login_sysop(CALLERS['admin']))
        self.assertFalse(rm.sys_login_sysop(CALLERS['admin'], level='guest'))


if __name__ == '__main__':
    unittest.main()
