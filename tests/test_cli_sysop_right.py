import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""
R6 (DEV-Rechte / DEV-CLI): one check for sysop things of the CLI, DefaultCLI.sysop_right().
is_sysop_login, is_sysop_auth and _sysop_cmd_ok are thin wrappers. Matrix over connection kind,
SYS login and the right of the call. Behaviour as before R6, except the telnet guest: never through
a right, also not through a right ticked in the level 'telnet_guest' (security fix, RECHTE>CLI-1).
Invented calls only.
"""
import unittest
from unittest.mock import MagicMock

from cfg.constant import CLI_TYP_NODE  # noqa: F401
from cli.cli_const import CLI_RIGHT_ROUTING_SYSOP, CLI_RIGHT_SECURITY_SYSOP
from cli_fake import make_cli

RIGHT_MESH = 'mesh_console'
RIGHT_FILE = 'file_sysop'

RADIO = 'radio'
GUEST = 'telnet_guest'          # call only claimed (fixed level)
TELNET_PW = 'telnet_pw'         # telnet with own password: a normal user


def make(kind, sys_login, rights):
    """ rights: set of right names the call has (granted in any level the rights manager sees) """
    c, _ = make_cli('NODE', sysop=sys_login, call='MD1ABC')
    if kind == GUEST:
        c._connection.fixed_rights_level = GUEST
    else:
        c._connection.fixed_rights_level = ''

    def is_cli_right(call, right, is_auth, level=None):
        return right in rights
    c.rights_manager.is_cli_right.side_effect = is_cli_right
    return c


class TestSysopRightMatrix(unittest.TestCase):
    def test_matrix(self):
        rights_sets = (set(), {CLI_RIGHT_ROUTING_SYSOP, CLI_RIGHT_SECURITY_SYSOP, RIGHT_MESH, RIGHT_FILE})
        for kind in (RADIO, TELNET_PW, GUEST):
            for sys_login in (False, True):
                for rights in rights_sets:
                    c = make(kind, sys_login, rights)
                    has = bool(rights) and kind != GUEST       # a guest never gets anything from a right
                    tag = (kind, sys_login, sorted(rights))
                    self.assertEqual(c.is_sysop_login, sys_login, tag)
                    self.assertEqual(c.is_sysop_auth, sys_login or has, tag)
                    self.assertEqual(c._sysop_cmd_ok(RIGHT_MESH), sys_login or has, tag)
                    self.assertEqual(c._sysop_cmd_ok(''), sys_login, tag)
                    self.assertEqual(c.sysop_right(CLI_RIGHT_SECURITY_SYSOP), sys_login or has, tag)
                    # FS: SYS login AND the right
                    self.assertEqual(c.sysop_right(RIGHT_FILE, login_too=True), sys_login and has, tag)

    def test_guest_level_with_routing_sysop_gets_nothing(self):
        # security fix R6: a sysop ticked routing_sysop in the level telnet_guest
        c = make(GUEST, False, {CLI_RIGHT_ROUTING_SYSOP})
        self.assertFalse(c.is_sysop_auth)
        self.assertFalse(c.sysop_right(CLI_RIGHT_ROUTING_SYSOP))
        c.rights_manager.is_cli_right.assert_not_called()

    def test_level_and_login_passed_on(self):
        c = make(RADIO, True, {RIGHT_FILE})
        self.assertTrue(c.sysop_right(RIGHT_FILE, login_too=True))
        args, kwargs = c.rights_manager.is_cli_right.call_args
        self.assertEqual(args, ('MD1ABC', RIGHT_FILE, True))
        self.assertEqual(kwargs, {})


class TestSysopRightFailClosed(unittest.TestCase):
    def test_not_a_bool_is_no(self):
        c, _ = make_cli('NODE', call='MD1ABC')
        for value in (MagicMock(), None, 'yes', 1):
            c.rights_manager.is_cli_right.side_effect = None
            c.rights_manager.is_cli_right.return_value = value
            self.assertFalse(c.sysop_right(CLI_RIGHT_ROUTING_SYSOP), repr(value))

    def setUp(self):
        from cli.cli_main.cliMain import SYSOP_RIGHT_LOG_THROTTLE
        SYSOP_RIGHT_LOG_THROTTLE.reset()

    def test_sys_login_must_be_true(self):
        # SECURITY>CLI-6 SOLL-1: is_auth as mock/None/1 is no SYS login, an error is no SYS login
        c, _ = make_cli('NODE', call='MD1ABC')
        for value in (MagicMock(), None, 1, 'yes'):
            c._BaycomAuth_srv = MagicMock(is_auth=value)
            self.assertFalse(c.is_sysop_login, repr(value))

        class Broken:
            @property
            def is_auth(self):
                raise RuntimeError('broken')
        c._BaycomAuth_srv = Broken()
        with self.assertLogs('PoPT', level='ERROR'):
            self.assertFalse(c.is_sysop_login)

    def test_guest_check_raises(self):
        c = make(RADIO, False, {CLI_RIGHT_ROUTING_SYSOP})
        c.is_unproven_guest = MagicMock(side_effect=RuntimeError('port gone'))
        with self.assertLogs('PoPT', level='ERROR'):
            self.assertFalse(c.is_sysop_auth)

    def test_error_and_missing_manager_logged_throttled(self):
        c, _ = make_cli('NODE', call='MD1ABC')
        c.rights_manager.is_cli_right.side_effect = RuntimeError('db gone')
        with self.assertLogs('PoPT', level='ERROR') as logs:
            self.assertFalse(c.is_sysop_auth)
            self.assertFalse(c.sysop_right(CLI_RIGHT_SECURITY_SYSOP))
            c.rights_manager = object()                      # no is_cli_right at all
            self.assertFalse(c.sysop_right(RIGHT_MESH))
            c._BaycomAuth_srv._is_auth = True
            self.assertFalse(c.is_sysop_login)               # E12.08: SYS needs the level check, fail closed
            from cfg.logger_config import logger
            logger.error('marker')
            c2, _ = make_cli('NODE', call='MD1NOD')         # next connection, same fault: throttled
            c2.rights_manager.is_cli_right.side_effect = RuntimeError('db gone')
            self.assertFalse(c2.is_sysop_auth)
        lines = [line for line in logs.output if 'sysop right check failed' in line]
        # one line per right and error type: routing/RuntimeError, security/RuntimeError, mesh/no manager,
        # SYS/no sysop level check (E12.08)
        self.assertEqual(len(lines), 4, lines)
        self.assertIn('(SYS): no sysop level check', lines[3])
        self.assertIn(CLI_RIGHT_ROUTING_SYSOP, lines[0])
        for line in lines:
            self.assertNotIn('MD1ABC', line)
            self.assertNotIn('MD1NOD', line)


class TestWrappersStayProperties(unittest.TestCase):
    """ SECURITY>CLI-6 MUSS-1: other modules read getattr(cli, 'is_sysop_login', False) as a truth
        value; a bound method would always be true. """
    def test_real_bool(self):
        for sys_login in (False, True):
            c, _ = make_cli('NODE', sysop=sys_login, call='MD1ABC')
            self.assertIs(type(c.is_sysop_login), bool)
            self.assertIs(type(c.is_sysop_auth), bool)
            self.assertIs(getattr(c, 'is_sysop_login', False), sys_login)

    def test_tnlog_refused_without_sys(self):
        c, _ = make_cli('NODE', call='MD1ABC')
        self.assertIn('Sysop login (SYS) required', c._telnet_cmds.cmd_tnlog())

    def test_guest_behind_local_link(self):
        # the fixed level travels with the connection (local link): no right without SYS
        c = make(GUEST, False, {CLI_RIGHT_ROUTING_SYSOP, CLI_RIGHT_SECURITY_SYSOP, RIGHT_MESH, RIGHT_FILE})
        c._connection.is_link_conn = True
        for right in (CLI_RIGHT_ROUTING_SYSOP, CLI_RIGHT_SECURITY_SYSOP, RIGHT_MESH):
            self.assertFalse(c.sysop_right(right), right)
        self.assertFalse(c.sysop_right(RIGHT_FILE, login_too=True))


class TestNodeAllowedCmds(unittest.TestCase):
    def test_sysop_only_commands_after_sys(self):
        for sys_login in (False, True):
            c, _ = make_cli('NODE', sysop=sys_login, call='MD1ABC')
            allowed = c.get_allowed_cmds()
            for name in ('TNLOG', 'EXTPROC', 'WEBUSER'):
                self.assertEqual(name in allowed, sys_login, (name, sys_login))
                self.assertEqual(allowed.count(name), 1 if sys_login else 0, name)


if __name__ == '__main__':
    unittest.main()
