"""Rights matrix over the ways (DEV-Rechte, after R39): which CLI, node and BBS commands, sysop function rights
and PRP functions a station gets, per rights level and per way into PoPT.

Levels: guest (unknown call, default_level), basic, extended, admin (User-DB level), sysop (admin + SYS login),
custom (User-DB custom rights with every function right of CLI_FUNCTION_RIGHTS in no_login).
Ways (tests/conn_matrix_fake.py, DEV-Plan-Headless): L2 on two radio ports, L2 via digi, AXIP, NET/ROM L4,
local link, telnet with login, telnet guest. CLI types: NODE, BOX (BBS), MCAST.
Web has no rights level (role bbs_user, own mailbox only: tests/test_web_bbs_api.py, test_web_bbs_facade.py).

Rules checked (N54, N60, R-M2, R6):
- The way never changes the rights of a call; only the telnet guest has a fixed level (telnet_guest).
- A telnet guest never gets anything of the call it claims: same commands for every claimed level, no SYS,
  no sysop function right (also not one ticked in the level telnet_guest), no PRP function.
- Function rights (routing_sysop ...) work without SYS login on every other way, L4 included: the call of an
  L4 or L2 station is as unproven as on air (TNN); see the report, question to the user.
Errors found here stay red (expectedFailure in TestKnownBugs) until the owner's fix.
Report (DEV-Rechte/berichte/RECHTE_MATRIX.md):  python3 tests/test_rights_way_matrix.py --table
"""
import sys
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import cli  # noqa: F401  (import cycle, see AGENTS/wissen)
import conn_matrix_fake as fake
from test_cli_conn_matrix import Cell
from cfg.default_config import getNew_RightLevelTab
from cli.cli_const import CLI_FUNCTION_RIGHTS, CLI_SECURITY_CMDS, CLI_SYSOP_ONLY_CMDS, CLI_TELNET_GUEST_CMDS
from UserDB.rights_manager import PRPRightsManager, TELNET_GUEST_LEVEL

FUNCTION_RIGHTS = tuple(CLI_FUNCTION_RIGHTS)
PRP_FUNCTIONS = ('cli_esc', 'gui_rem_mon', 'cli_rem_mon', 'remote_monitor', 'prp_admin')
CLI_TYPES = ('NODE', 'BOX', 'MCAST')
WAYS = tuple(fake.WAYS)
GUEST_WAY = 'TN_GUEST'
LEVELS = ('guest', 'basic', 'extended', 'admin', 'sysop', 'custom')
CALLERS = {'guest': 'MD2USR', 'basic': 'MD2BAS', 'extended': 'MD2EXT', 'admin': 'MD2ADM', 'sysop': 'MD1SYS',
           'custom': 'MD2CUS'}
DB_RIGHTS = {'MD2BAS': 'basic', 'MD2EXT': 'extended', 'MD2ADM': 'admin', 'MD1SYS': 'admin',
             'MD2CUS': {'no_login': list(FUNCTION_RIGHTS) + ['QUIT', 'BYE'], 'with_login': []}}
# Commands that write data of the caller's call (User-DB, mail, settings) or show its private data
OWN_DATA_CMDS = ('NAME', 'QTH', 'LOC', 'ZIP', 'LANG', 'UMLAUT', 'ENCODER', 'BELL', 'PRMAIL', 'EMAIL', 'WEB',
                 'UDB', 'ALTER', 'AMSGS', 'ACHAT', 'ACLEAR', 'USER', 'R', 'LM', 'L', 'LL', 'KM', 'K', 'SP',
                 'WEBCODE', 'CONV', 'CONVERS')


class _Matrix(unittest.TestCase):
    """ Real PRPRightsManager on a real User-DB (test entries only) and the default right levels """
    tick_guest_level = False

    def setUp(self):
        from UserDB.UserDBmain import UserDB
        self.db = UserDB()
        for call, rights in DB_RIGHTS.items():
            entry = self.db.get_entry(call, add_new=True)
            entry.rights = rights
            entry.Name = 'Name-' + call
            self.addCleanup(self.db.db.pop, call, None)
        self.levels = getNew_RightLevelTab()
        if self.tick_guest_level:
            self.levels[TELNET_GUEST_LEVEL]['no_login'] += list(FUNCTION_RIGHTS)
        self.glb = {'default_level': 'guest', 'remote_access_allowed': True, 'block_list': []}
        p = patch('UserDB.rights_manager.POPT_CFG')
        cfg = p.start()
        self.addCleanup(p.stop)
        cfg.right_level_tab = self.levels
        cfg.global_rights = self.glb
        roles = {level: dict(call=call, name='', sys_pw='') for level, call in CALLERS.items()}
        p = patch.dict(fake.ROLES, roles)
        p.start()
        self.addCleanup(p.stop)

    def cell(self, way, level, cli_typ='NODE') -> Cell:
        c = Cell(self, way, level, cli_typ=cli_typ)
        c.cli.rights_manager = PRPRightsManager(SimpleNamespace(userDB=self.db))
        # SYS login of the connection; a telnet guest has no SYS command (checked below)
        c.cli._BaycomAuth_srv = SimpleNamespace(is_auth=(level == 'sysop' and way != GUEST_WAY))
        return c

    def commands(self, way, level, cli_typ='NODE') -> set:
        return set(self.cell(way, level, cli_typ).cli.get_allowed_cmds())

    def sysop_rights(self, way, level) -> set:
        cli_ = self.cell(way, level).cli
        return {right for right in FUNCTION_RIGHTS if cli_.sysop_right(right)}

    def prp_functions(self, way, level, prp_login: bool) -> set:
        conn = self.cell(way, level).conn
        root = SimpleNamespace(connection=conn, prp_auth=SimpleNamespace(is_authenticated=lambda call: prp_login))
        rm = PRPRightsManager(SimpleNamespace(userDB=self.db), prp_root=root)
        rm._send_denied_response = lambda msg: None
        return {fnc for fnc in PRP_FUNCTIONS if rm.is_function_allowed(CALLERS[level], fnc)}


class TestCommandsByWay(_Matrix):
    def test_way_never_changes_the_commands(self):
        for cli_typ in CLI_TYPES:
            for level in LEVELS:
                base = self.commands('L2', level, cli_typ)
                for way in WAYS:
                    if way == GUEST_WAY:
                        continue
                    with self.subTest(cli=cli_typ, level=level, way=way):
                        self.assertEqual(self.commands(way, level, cli_typ), base)

    def test_levels_build_on_each_other(self):
        for cli_typ in CLI_TYPES:
            sets = {level: self.commands('L2', level, cli_typ) for level in LEVELS}
            with self.subTest(cli=cli_typ):
                self.assertLessEqual(sets['guest'], sets['basic'])
                self.assertLessEqual(sets['basic'], sets['extended'])
                self.assertEqual(sets['admin'], sets['basic'])          # N54: admin without login = basic
                self.assertLessEqual(sets['admin'], sets['sysop'])
                self.assertFalse(sets['basic'] & set(CLI_SECURITY_CMDS), 'SEC only after the SYS login')

    def test_sysop_only_commands_need_login_or_own_right(self):
        sysop_only = set(CLI_SYSOP_ONLY_CMDS)
        for cli_typ in CLI_TYPES:
            for level in ('guest', 'basic', 'extended', 'admin'):
                with self.subTest(cli=cli_typ, level=level):
                    self.assertFalse(self.commands('L2', level, cli_typ) & sysop_only)

    def test_telnet_guest_gets_nothing_of_the_claimed_call(self):
        for cli_typ in CLI_TYPES:
            guest = self.commands(GUEST_WAY, 'guest', cli_typ)
            for level in LEVELS:
                with self.subTest(cli=cli_typ, level=level):
                    got = self.commands(GUEST_WAY, level, cli_typ)
                    self.assertEqual(got, guest)
                    self.assertLessEqual(got, set(CLI_TELNET_GUEST_CMDS))
                    self.assertNotIn('SYS', got)
                    self.assertFalse(got & set(CLI_SYSOP_ONLY_CMDS))
                    self.assertFalse(got & set(OWN_DATA_CMDS))


class TestSysopRightsByWay(_Matrix):
    def test_function_rights_only_through_the_call_never_for_the_guest(self):
        for way in WAYS:
            for level in LEVELS:
                with self.subTest(way=way, level=level):
                    got = self.sysop_rights(way, level)
                    if way == GUEST_WAY:
                        self.assertEqual(got, set())
                    elif level in ('custom', 'sysop'):
                        self.assertEqual(got, set(FUNCTION_RIGHTS))
                    else:
                        self.assertEqual(got, set())


class TestTickedGuestLevel(_Matrix):
    """ R6: a function right ticked in the level telnet_guest never reaches a telnet guest """
    tick_guest_level = True

    def test_ticked_level_gives_the_guest_nothing(self):
        for level in LEVELS:
            with self.subTest(level=level):
                self.assertEqual(self.sysop_rights(GUEST_WAY, level), set())


class TestPrpByWay(_Matrix):
    EXPECTED = {   # (no PRP login, PRP login) on every way but the telnet guest
        'guest':    (set(), set()),
        'basic':    ({'cli_esc'}, {'cli_esc', 'gui_rem_mon'}),
        'extended': ({'cli_esc', 'gui_rem_mon', 'cli_rem_mon'},
                     {'cli_esc', 'gui_rem_mon', 'cli_rem_mon', 'remote_monitor'}),
        'admin':    ({'cli_esc'}, set(PRP_FUNCTIONS)),
        'sysop':    ({'cli_esc'}, set(PRP_FUNCTIONS)),
        'custom':   (set(), set()),
    }

    def test_prp_functions(self):
        for way in WAYS:
            for level in LEVELS:
                for i, login in enumerate((False, True)):
                    with self.subTest(way=way, level=level, prp_login=login):
                        want = set() if way == GUEST_WAY else self.EXPECTED[level][i]
                        self.assertEqual(self.prp_functions(way, level, login), want)


class TestKnownBugs(_Matrix):
    """ Found by this matrix; red until the owner's fix (the owner removes expectedFailure). """

    def _aprs_notice(self, way, cli_typ):
        c = self.cell(way, 'admin', cli_typ)
        handler = c.conn.own_port.popt_handler
        handler.get_aprs_ais.return_value.get_pn_msg_for_call.return_value = ['m1', 'm2', 'm3']
        return 'APRS' in c.connect()

    def test_claimed_call_aprs_count_reference(self):
        """ The notice itself works (C-text of a normal user over telnet with login and over L4) """
        for cli_typ in ('NODE', 'BOX'):
            for way in ('TELNET', 'L4'):
                with self.subTest(cli=cli_typ, way=way):
                    self.assertTrue(self._aprs_notice(way, cli_typ))

    @unittest.expectedFailure
    def test_rm1_guest_sees_no_aprs_count_of_the_claimed_call(self):
        """ R-M1 (like U4): a telnet guest is told how many APRS messages wait for the call it claims.
        Owner DEV-CLI (cli_cmd_aprsChat.aprs_cText_noty), check by DEV-Security. """
        for cli_typ in ('NODE', 'BOX'):
            self.assertFalse(self._aprs_notice(GUEST_WAY, cli_typ), cli_typ)


# =====================================================================================================
def _table() -> str:
    """ Markdown tables for the report: commands per level and way (count, difference to L2) """
    case = _Matrix('run')
    case.run = lambda *a, **k: None
    case.setUp()
    lines = []
    try:
        for cli_typ in CLI_TYPES:
            lines.append(f'\n### {cli_typ}\n')
            lines.append('| Stufe | ' + ' | '.join(WAYS) + ' |')
            lines.append('|---' * (len(WAYS) + 1) + '|')
            for level in LEVELS:
                base = case.commands('L2', level, cli_typ)
                cells = []
                for way in WAYS:
                    got = case.commands(way, level, cli_typ)
                    cells.append(str(len(got)) if got == base else f'{len(got)} (−{len(base - got)} +{len(got - base)})')
                lines.append(f'| {level} | ' + ' | '.join(cells) + ' |')
        lines.append('\n### Funktionsrechte (sysop_right) und PRP\n')
        lines.append('| Stufe | Weg | Funktionsrechte | PRP ohne Login | PRP mit Login |')
        lines.append('|---|---|---|---|---|')
        for level in LEVELS:
            for way in ('L2', 'L4', GUEST_WAY):
                fr = ', '.join(sorted(case.sysop_rights(way, level))) or '–'
                p0 = ', '.join(sorted(case.prp_functions(way, level, False))) or '–'
                p1 = ', '.join(sorted(case.prp_functions(way, level, True))) or '–'
                lines.append(f'| {level} | {way} | {fr} | {p0} | {p1} |')
    finally:
        case.doCleanups()
    return '\n'.join(lines)


if __name__ == '__main__':
    if '--table' in sys.argv:
        print(_table())
    else:
        unittest.main()
