"""
DEV-Core hunt (R82, KOORDINATION after CORE-262, NOT PRIO): the CLI rights of every level, without and with the SYS
login, against the rules of the manual (doc/AX25_PoPT.odt, "Rechte-Stufen und SYS-Login", SEC, TNLOG):
  - minimal: only quit and help, also after SYS;
  - telnet_guest (fixed level, telnet without password): quit/help and reading node infos (INFO, NEWS, MH, NODES,
    ROUTES, LINKS, PORT, WX); no connect, monitor, mailbox, converse; SYS does not add to it;
  - guest: reading; never C!, AXIP, SETAXIP, SEC, PING, ALTER; "SYS alone gives only the rights of the own level"
    (guest ab Werk, without SEC) - no sysop command, no sysop function (TNLOG, UDB sysop view ...);
  - admin without SYS: the commands of basic; admin with SYS: every command of the CLI;
  - SEC only with SYS and the level admin (or the right security_sysop);
  - a level with SYS never has less than without it.
Red on the R82 head (30.12.): E12.08 is wider than guest/basic - after SYS every level (also extended) gets all
CLI_SYSOP_ONLY_CMDS and sysop_right(); extended+SYS gets SEC ('all' in its with_login). Acceptance for the fix.
Added (KOORDINATION>CORE-263, TESTWACHE>KOORDINATION-383): the STORED tables (basic has SEC after login by the
security migration), custom lists with and without security_sysop (E12.09), an admin set down while connected
and in a new connection (E12.57).
The real PRPRightsManager on the factory levels (cfg.default_config.getNew_RightLevelTab), a small user DB fake,
the real NODE CLI (tests/cli_fake.make_cli) with that manager. Calls MD<n>xxx, no files, no network.
"""
import sys
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import cli  # noqa: F401
from cfg.default_config import getNew_RightLevelTab
from cli.cli_const import CLI_DEF_CMD_NODE
from cli.cli_main.cliMain import CLI_SYSOP_ONLY_CMDS
from UserDB.rights_manager import PRPRightsManager

QUIT_HELP = {'QUIT', 'BYE', 'HELP', '?', 'LOGOUT'}
TELNET_READ = {'INFO', 'NEWS', 'MH', 'NODES', 'ROUTES', 'LINKS', 'PORT', 'WX'}
NEVER_GUEST = {'C!', 'AXIP', 'SETAXIP', 'SEC', 'PING', 'ALTER'}
NEVER_TELNET_GUEST = {'CONNECT', 'C!', 'MONITOR', 'CONV', 'CONVERS', 'BOX', 'PRMAIL'}
LEVELS = ('minimal', 'telnet_guest', 'guest', 'basic', 'extended', 'admin')
CALL = {lv: f'MD{i + 2}LV' + 'X' * (i % 2) for i, lv in enumerate(LEVELS)}


class _DB:
    def __init__(self, entries):
        self.db = entries

    def get_entry(self, call_str, add_new=True, with_ssid=False):
        call_str = str(call_str).upper()
        return self.db.get(call_str) or self.db.get(call_str.split('-')[0])


def _entry(level):
    return SimpleNamespace(rights=level, blocked=False, auth_password=None, sys_pw='')


class _Matrix(unittest.TestCase):
    def setUp(self):
        p = patch('UserDB.rights_manager.POPT_CFG')
        self.cfg = p.start()
        self.addCleanup(p.stop)
        self.cfg.right_level_tab = getNew_RightLevelTab()
        self.cfg.global_rights = {'default_level': 'guest', 'remote_access_allowed': True, 'block_list': []}
        for target in ('cli.cli_main.cliMain.is_remote_locked', 'UserDB.rights_manager.remote_control_locked'):
            q = patch(target, return_value=False)
            q.start()
            self.addCleanup(q.stop)
        prp_root = SimpleNamespace(prp_auth=SimpleNamespace(is_authenticated=lambda _c: False), connection=None)
        db = _DB({CALL[lv]: _entry(lv) for lv in LEVELS if lv != 'telnet_guest'})
        self.rm = PRPRightsManager(SimpleNamespace(userDB=db), prp_root)

    def cli(self, level, sys_login):
        from cli_fake import make_cli
        c, _sent = make_cli('NODE', sysop=sys_login, call=CALL[level])
        c._connection.fixed_rights_level = 'telnet_guest' if level == 'telnet_guest' else ''
        c._connection.call_unproven = False
        c._connection.own_port.is_guest_user = None
        c.rights_manager = self.rm
        return c

    def allowed(self, level, sys_login) -> set:
        return set(self.cli(level, sys_login).get_allowed_cmds())

    def sysop(self, level, sys_login, right='') -> bool:
        return self.cli(level, sys_login).sysop_right(right) is True


class TestCommandLists(_Matrix):
    def test_print_matrix(self):
        rows = []
        for lv in LEVELS:
            for s in (False, True):
                a = self.allowed(lv, s)
                rows.append(f'{lv:13} SYS={int(s)} n={len(a):3} sysop_right={int(self.sysop(lv, s))} '
                            f'sysop_only={sorted(a & set(CLI_SYSOP_ONLY_CMDS))} '
                            f'never_guest={sorted(a & NEVER_GUEST)}')
        print('\nMATRIX\n' + '\n'.join(rows), file=sys.stderr)
        print('telnet_guest SYS=1: ' + str(sorted(self.allowed('telnet_guest', True))), file=sys.stderr)
        print('guest SYS=1: ' + str(sorted(self.allowed('guest', True))), file=sys.stderr)
        print('minimal SYS=1: ' + str(sorted(self.allowed('minimal', True))), file=sys.stderr)
        print('extended-basic SYS=0: ' + str(sorted(self.allowed('extended', False) - self.allowed('basic', False))),
              file=sys.stderr)
        print('admin0 ^ basic0: ' + str(sorted(self.allowed('admin', False) ^ self.allowed('basic', False))),
              file=sys.stderr)
        print('NODE - admin1: ' + str(sorted(set(CLI_DEF_CMD_NODE) - self.allowed('admin', True))), file=sys.stderr)

    def test_minimal_quit_and_help_only(self):
        for s in (False, True):
            with self.subTest(sys=s):
                self.assertLessEqual(self.allowed('minimal', s) - QUIT_HELP - {'SYS', 'TIME', 'STAT', 'VERSION'},
                                     set())

    def test_telnet_guest_reading_node_infos(self):
        for s in (False, True):
            with self.subTest(sys=s):
                got = self.allowed('telnet_guest', s)
                self.assertEqual(got & NEVER_TELNET_GUEST, set())
                self.assertEqual(got & set(CLI_SYSOP_ONLY_CMDS), set())

    def test_guest_never(self):
        for s in (False, True):
            with self.subTest(sys=s):
                got = self.allowed('guest', s)
                self.assertEqual(got & NEVER_GUEST, set())
                self.assertEqual(got & set(CLI_SYSOP_ONLY_CMDS), set())

    def test_sys_adds_only_the_own_with_login_list(self):
        """ "SYS allein gibt nur die Rechte der eigenen Stufe": for the levels without 'all' after login """
        for lv in ('minimal', 'telnet_guest', 'guest', 'basic'):
            with self.subTest(level=lv):
                extra = self.allowed(lv, True) - self.allowed(lv, False)
                own = set(getNew_RightLevelTab()[lv]['with_login'])
                self.assertLessEqual(extra - own - {'SYS'}, set(), f'{lv}: SYS gave {sorted(extra - own)}')

    def test_admin_without_sys_is_basic(self):
        self.assertEqual(self.allowed('admin', False), self.allowed('basic', False))

    def test_admin_with_sys_everything(self):
        # SHOUT/GUEST: only while the guestbook is on (off ab Werk, cliNODE)
        self.assertEqual(set(CLI_DEF_CMD_NODE) - self.allowed('admin', True) - {'SHOUT', 'GUEST'}, set())

    def test_who_can_reach_sys(self):
        """ minimal and telnet_guest have no SYS command: their SYS=1 rows are defence in depth only """
        for lv, want in (('minimal', False), ('telnet_guest', False), ('guest', True), ('basic', True),
                         ('extended', True), ('admin', True)):
            with self.subTest(level=lv):
                self.assertEqual('SYS' in self.allowed(lv, False), want)

    def test_sys_never_less(self):
        for lv in LEVELS:
            with self.subTest(level=lv):
                self.assertLessEqual(self.allowed(lv, False), self.allowed(lv, True))

    def test_sec_only_admin_with_sys(self):
        for lv in LEVELS:
            for s in (False, True):
                with self.subTest(level=lv, sys=s):
                    self.assertEqual('SEC' in self.allowed(lv, s), lv == 'admin' and s)


class TestSysopGate(_Matrix):
    """ E12.08 territory: cliMain.sysop_right is the gate of TNLOG, the UDB sysop view, ALIAS, DX alarm ... """

    def test_sysop_functions_only_admin_with_sys(self):
        for lv in LEVELS:
            for s in (False, True):
                with self.subTest(level=lv, sys=s):
                    self.assertEqual(self.sysop(lv, s), lv == 'admin' and s)


def migrated_levels() -> dict:
    """ the level table as every installation holds it after cfg/popt_config.py migrations: SEC in basic
    'with_login' (security cli_rights 1) and cli_const.CLI_RIGHTS_MIGRATION (only missing commands) """
    from cli.cli_const import CLI_RIGHTS_MIGRATION
    from core.security.config import SECURITY_CLI_CMDS
    tab = getNew_RightLevelTab()
    tab['basic']['with_login'] += [c for c in SECURITY_CLI_CMDS if c not in tab['basic']['with_login']]
    for entry in sorted(CLI_RIGHTS_MIGRATION, key=lambda e: e[0]):
        _version, key, cmds = entry[:3]
        for level in (entry[3] if len(entry) > 3 else ('basic', 'extended')):
            if level in tab:
                tab[level][key] += [c for c in cmds if c not in tab[level][key]]
    return tab


class _Sec(_Matrix):
    """ SEC as a user gets it: the command in the allowed list AND the handler's gate (_is_sec_sysop) """

    def sec(self, c) -> bool:
        from cli.cli_commands.cli_cmd_security import CliCmdSecurity
        h = CliCmdSecurity.__new__(CliCmdSecurity)
        h._cliMain, h._connection, h._logTag = c, c._connection, 'test: '
        return 'SEC' in c.get_allowed_cmds() and h._is_sec_sysop()

    def custom(self, call, no_login, with_login=()):
        self.rm._user_db.db[call] = SimpleNamespace(rights={'no_login': list(no_login),
                                                            'with_login': list(with_login)},
                                                    blocked=False, auth_password=None, sys_pw='')

    def cli_call(self, call, sys_login):
        from cli_fake import make_cli
        c, _sent = make_cli('NODE', sysop=sys_login, call=call)
        c._connection.fixed_rights_level = ''
        c._connection.call_unproven = False
        c._connection.own_port.is_guest_user = None
        c.rights_manager = self.rm
        return c


class TestSecMigrated(_Sec):
    """ E12.08 correction (TESTWACHE>KOORDINATION-383): the STORED tables - basic got SEC after login by migration;
    the manual: SEC only with SYS and the level admin or the right security_sysop """

    def setUp(self):
        super().setUp()
        self.cfg.right_level_tab = migrated_levels()

    def test_sec_only_admin_with_sys_stored_tables(self):
        for lv in LEVELS:
            for s in (False, True):
                with self.subTest(level=lv, sys=s):
                    self.assertEqual(self.sec(self.cli(lv, s)), lv == 'admin' and s)

    def test_sysop_only_commands_stored_tables(self):
        for lv in LEVELS:
            with self.subTest(level=lv):
                got = self.allowed(lv, True) & set(CLI_SYSOP_ONLY_CMDS)
                self.assertEqual(bool(got), lv == 'admin', sorted(got))


class TestSecCustom(_Sec):
    """ E12.09: custom rights - SEC in a list without security_sysop gives nothing; security_sysop gives SEC
    with the SYS login (the manual: "Jeder SEC-Befehl braucht den Sysop-Login"), never without it """
    CASES = (
        # call, no_login, with_login, SEC without SYS, SEC with SYS
        ('MD3RSA', ['HELP', 'SYS', 'SEC'], [], False, False),
        ('MD3RSB', ['HELP', 'SYS'], ['SEC'], False, False),
        ('MD3RSC', ['HELP', 'SYS', 'SEC', 'security_sysop'], [], False, True),
        ('MD3RSD', ['HELP', 'SYS'], ['SEC', 'security_sysop'], False, True),
        ('MD3RSE', ['HELP', 'SYS', 'security_sysop'], [], False, False),      # the right without the command
    )

    def test_custom_lists(self):
        for call, no_login, with_login, want0, want1 in self.CASES:
            self.custom(call, no_login, with_login)
            for s, want in ((False, want0), (True, want1)):
                with self.subTest(call=call, no_login=no_login, with_login=with_login, sys=s):
                    self.assertEqual(self.sec(self.cli_call(call, s)), want)


class TestDowngrade(_Sec):
    """ E12.57: an admin with SYS set down while connected and in a new connection """

    def setUp(self):
        super().setUp()
        self.cfg.right_level_tab = migrated_levels()

    def test_admin_down_to_basic_and_minimal(self):
        call = CALL['admin']
        for down in ('basic', 'minimal', 'guest'):
            with self.subTest(down=down):
                self.rm._user_db.db[call] = _entry('admin')
                running = self.cli('admin', True)
                self.assertTrue(self.sec(running), 'admin with SYS has SEC')
                self.assertTrue(running.sysop_right())
                self.rm._user_db.db[call] = _entry(down)
                self.assertFalse(self.sec(running), f'running connection, set down to {down}')
                self.assertFalse(running.sysop_right(), f'running connection, set down to {down}: sysop gate')
                self.assertEqual(set(running.get_allowed_cmds()) & set(CLI_SYSOP_ONLY_CMDS), set())
                fresh = self.cli('admin', True)
                self.assertFalse(self.sec(fresh), f'new connection after {down}')
                self.assertFalse(fresh.sysop_right())


if __name__ == '__main__':
    unittest.main()
