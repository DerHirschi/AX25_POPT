"""DEV-Rechte R1/R4: the model (core/rights) and the facade rights_manager against the previous implementation
(rights_manager._legacy_*), with the factory tables.

Matrix: every kind of entry x every CLI type x login yes/no x access path. Differences are only allowed where
R1_SCHNITTSTELLEN.md / KOORDINATION>RECHTE-10 decided them; they are listed in EXPECTED_* and the test fails
if a difference is missing or a new one turns up. All calls are invented (MD<n>xxx); no files.
"""
import copy
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from cfg.constant import CLI_TYP_NODE, CLI_TYP_BOX, CLI_TYP_SYSOP, CLI_TYP_MCAST, CLI_TYP_CONVERSE
from cfg.default_config import getNew_RightLevelTab
from core.rights import make_identity, with_login
from core.rights.legacy import policy_from_legacy, right_of
from core.security.config import SECURITY_CLI_CMDS
from UserDB.rights_manager import PRPRightsManager

CLI_TYPES = (CLI_TYP_NODE, CLI_TYP_BOX, CLI_TYP_SYSOP, CLI_TYP_MCAST, CLI_TYP_CONVERSE)
FUNCTIONS = ('cli_esc', 'gui_rem_mon', 'cli_rem_mon', 'prp_admin')
CLI_RIGHTS = ('routing_sysop', 'security_sysop', 'mesh_console', 'file_sysop')


def entry(**kw):
    base = dict(rights=None, blocked=False)
    base.update(kw)
    return SimpleNamespace(**base)


ENTRIES = {
    'MD1MIN': entry(rights='minimal'),
    'MD1GST': entry(rights='guest'),
    'MD1BAS': entry(rights='basic'),
    'MD1BAS-7': entry(rights='minimal'),                 # SSID set lower than its base call
    'MD1EXT': entry(rights='extended'),
    'MD1EXT-2': entry(rights='admin'),                   # SSID set higher (R17 M2 a, decision B)
    'MD1ADM': entry(rights='admin'),
    'MD1FRI': entry(rights='friends'),                   # own level of the sysop
    'MD1TNG': entry(rights='telnet_guest'),              # sysop chose the telnet guest level for a call
    'MD1GON': entry(rights='deleted_level'),             # level that no longer exists
    'MD1CUS': entry(rights={'no_login': ['MH', 'INFO'], 'with_login': ['NODES', 'SEC', 'routing_sysop', 'file_sysop'],
                            'cli_rights': 2}),
    'MD1ALL': entry(rights={'no_login': ['MH'], 'with_login': ['all'], 'cli_rights': 2}),
    'MD1ANY': entry(rights={'no_login': ['all'], 'with_login': [], 'cli_rights': 2}),
    'MD1SEC': entry(rights={'no_login': ['SEC', 'gui_rem_mon', 'prp_admin', 'routing_sysop', 'mesh_console'], 'with_login': [],
                            'cli_rights': 2}),
    'MD1BLK': entry(rights='admin', blocked=True),
    'MD1BLK-3': entry(rights='basic'),                   # base call blocked -> SSID blocked too
}
CALLS = sorted(ENTRIES) + ['MD1BAS-5', 'MD9NEW', 'MD9BAD']     # inherited, unknown (default), block list

# R1 decisions: where the model is deliberately different from today. (call, what, login) -> set of rights
# Decision C (extended without login capped to 'user'): the PRP monitor rights of the level 'extended'
EXPECTED_FUNCTIONS = {
    ('MD1EXT', 'gui_rem_mon', False), ('MD1EXT', 'cli_rem_mon', False),
    # a grant never lifts the cap: custom rights naming prp_admin without login (today: PRP admin without
    # login, N54 left this to the sysop)
    ('MD1SEC', 'prp_admin', False),
}
# a grant never lifts the cap: sysop rights (min role admin) in custom rights without login
EXPECTED_CLI_RIGHTS = {('MD1SEC', 'routing_sysop', False), ('MD1SEC', 'mesh_console', False)}
# CLI: no difference. (SEC without login in custom rights stays: SEC needs 'user' plus a login ex works,
# a grant of the sysop counts without login - the cap is 'user' and not lifted.)
EXPECTED_CLI = {}


class _FakeDB:
    def __init__(self, entries):
        self.db = entries

    def get_entry(self, call_str, add_new=True, with_ssid=False):
        call_str = str(call_str).upper()
        if call_str in self.db:
            return self.db[call_str]
        return self.db.get(call_str.split('-')[0])


class LegacyComparisonTest(unittest.TestCase):

    def setUp(self):
        self.levels = copy.deepcopy(getNew_RightLevelTab())
        self.levels['basic']['with_login'] += list(SECURITY_CLI_CMDS)      # security migration on load
        self.levels['friends'] = {'no_login': ['MH', 'QUIT', 'cli_esc'], 'with_login': ['NODES', 'gui_rem_mon']}
        self.glb = {'default_level': 'guest', 'remote_access_allowed': True, 'block_list': ['MD9BAD']}
        p = patch('UserDB.rights_manager.POPT_CFG')
        cfg = p.start()
        self.addCleanup(p.stop)
        cfg.right_level_tab = self.levels
        cfg.global_rights = self.glb
        self.rm = PRPRightsManager.__new__(PRPRightsManager)
        self.rm._prp_root = None
        self.rm._user_db = _FakeDB(ENTRIES)
        self.rm._predefined_levels = self.levels
        self.rm._global_rights = self.glb
        self.rm._send_denied_response = lambda msg: None
        self.policy = policy_from_legacy(self.levels, self.glb, ENTRIES)

    def ident(self, call, path='ax25', trust='link', login=None):
        ident = make_identity(call, path, 'in', trust)
        return with_login(ident, login) if login else ident

    def compare_cli(self, legacy_kwargs, ident_of):
        diffs = {}
        for call in CALLS:
            for cli_type in CLI_TYPES:
                base = self.rm._get_base_cli_commands(cli_type)
                for login in (False, True):
                    old = set(self.rm._legacy_get_allowed_cli_commands(call, cli_type, is_auth=login, **legacy_kwargs))
                    new = set(self.policy.allowed_cli(ident_of(call, login), base))
                    if old != new:
                        diffs[(call, cli_type, login)] = old ^ new
        return diffs

    def test_cli_radio(self):
        """ AX.25 without / with SYS login """
        diffs = self.compare_cli({}, lambda call, login: self.ident(call, login='sys' if login else None))
        self.assertEqual(diffs, EXPECTED_CLI)

    def test_cli_netrom_and_prp_login(self):
        diffs = self.compare_cli({}, lambda call, login: self.ident(call, 'netrom_l4', 'claimed',
                                                                      'prp' if login else None))
        self.assertEqual(diffs, EXPECTED_CLI)

    def test_cli_telnet_guest(self):
        """ telnet guest/call mode: fixed level today, cap with fixed role in the model; SYS adds nothing """
        diffs = self.compare_cli({'level': 'telnet_guest'},
                                 lambda call, login: self.ident(call, 'telnet', 'claimed', 'sys' if login else None))
        self.assertEqual(diffs, {})

    def test_cli_telnet_password(self):
        """ telnet password login: today no SYS login (is_auth False) -> user cap (decision A) """
        for call in CALLS:
            for cli_type in CLI_TYPES:
                base = self.rm._get_base_cli_commands(cli_type)
                old = set(self.rm._legacy_get_allowed_cli_commands(call, cli_type, is_auth=False))
                new = set(self.policy.allowed_cli(self.ident(call, 'telnet', 'verified', 'telnet_pw'), base))
                self.assertEqual(old ^ new, EXPECTED_CLI.get((call, cli_type, False), set()), (call, cli_type))

    def test_functions_prp(self):
        self.rm._prp_root = SimpleNamespace(prp_auth=SimpleNamespace(is_authenticated=lambda call: self._logged))
        diffs = set()
        for call in CALLS:
            for function in FUNCTIONS:
                for login in (False, True):
                    self._logged = login
                    old = bool(self.rm._legacy_is_function_allowed(call, function))
                    new = self.policy.has_right(self.ident(call, 'prp', 'link', 'prp' if login else None),
                                                right_of(function))
                    if old != new:
                        diffs.add((call, function, login))
        self.assertEqual(diffs, EXPECTED_FUNCTIONS)

    def test_cli_function_rights(self):
        diffs = set()
        for call in CALLS:
            for right in CLI_RIGHTS:
                for login in (False, True):
                    old = bool(self.rm._legacy_is_cli_right(call, right, login))
                    new = self.policy.has_right(self.ident(call, login='sys' if login else None), right_of(right))
                    if old != new:
                        diffs.add((call, right, login))
        self.assertEqual(diffs, EXPECTED_CLI_RIGHTS)

    def test_remote_access_off_blocks_everything_remote(self):
        self.glb['remote_access_allowed'] = False
        policy = policy_from_legacy(self.levels, self.glb, ENTRIES)
        self.assertEqual(policy.allowed_cli(self.ident('MD1ADM', login='sys'), ['MH', 'QUIT']), [])
        local = make_identity('MD1ADM', 'local', 'local', 'local')
        self.assertEqual(policy.allowed_cli(local, ['MH']), ['MH'])


class FacadeComparisonTest(LegacyComparisonTest):
    """ R4: the public methods of rights_manager (through core/rights) against _legacy_* - same matrix. """

    def test_option_caps_gives_the_decided_differences_only(self):
        """ RIGHTS_CAPS on: the same differences as the model with its caps (decision C, grant lifts no cap) """
        from UserDB import rights_manager
        state = {'login': False}
        self.rm._prp_root = SimpleNamespace(prp_auth=SimpleNamespace(is_authenticated=lambda call: state['login']),
                                            connection=None)
        diffs = set()
        with patch.object(rights_manager, 'RIGHTS_CAPS', True):
            for call in CALLS:
                for function in FUNCTIONS:
                    for login in (False, True):
                        state['login'] = login
                        if bool(self.rm._legacy_is_function_allowed(call, function)) != \
                                bool(self.rm.is_function_allowed(call, function)):
                            diffs.add((call, function, login))
        self.assertEqual(diffs, EXPECTED_FUNCTIONS)

    def test_facade_cli(self):
        prp_login = {'on': False}
        self.rm._prp_root = SimpleNamespace(prp_auth=SimpleNamespace(is_authenticated=lambda call: prp_login['on']))
        diffs = {}
        for call in CALLS:
            for cli_type in CLI_TYPES:
                for is_auth, prp, level in ((False, False, ''), (True, False, ''), (False, True, ''),
                                            (False, False, 'telnet_guest'), (True, False, 'telnet_guest'),
                                            (False, False, 'basic'), (True, False, 'minimal')):
                    prp_login['on'] = prp
                    old = self.rm._legacy_get_allowed_cli_commands(call, cli_type, is_auth, level)
                    new = self.rm.get_allowed_cli_commands(call, cli_type, is_auth, level)
                    if old != new:
                        diffs[(call, cli_type, is_auth, prp, level)] = set(old) ^ set(new)
        self.assertEqual(diffs, {})

    def test_facade_cli_rights(self):
        """ N60: exactly like before - also custom rights without their base 'minimal' (as is_cli_right was).
        Not compared: is_cli_right('prp_admin') - PRP admin is asked through is_function_allowed only (N54 rule
        there); the old is_cli_right gave it through 'all' to every level, the facade only to 'admin'.
        Not compared either: a right unknown to core/rights ('XYZ') - refused since the Fehlerjagd R42 (fail closed,
        test_userdb_rights.UnknownRightTest); no code asks such a name. """
        for call in CALLS:
            for right in CLI_RIGHTS + ('NODES', 'QUIT', 'SEC', 'cli_esc', 'gui_rem_mon'):
                for is_auth in (False, True):
                    for level in ('', 'telnet_guest', 'basic'):
                        self.assertEqual(self.rm._legacy_is_cli_right(call, right, is_auth, level),
                                         self.rm.is_cli_right(call, right, is_auth, level),
                                         (call, right, is_auth, level))

    def test_telnet_guest_option_caps(self):
        """ N60: the level telnet_guest alone decides, as before. Option RIGHTS_CAPS: the cap of the telnet
        guest blocks CONNECT/C!/MONITOR/mail even if the sysop adds them to the level (CLI-55 (A)). """
        from UserDB import rights_manager
        self.levels['telnet_guest']['no_login'] += ['CONNECT', 'C!', 'MONITOR', 'R']
        for is_auth in (False, True):
            self.assertEqual(self.rm._legacy_get_allowed_cli_commands('MD1ADM', CLI_TYP_NODE, is_auth, 'telnet_guest'),
                             self.rm.get_allowed_cli_commands('MD1ADM', CLI_TYP_NODE, is_auth, 'telnet_guest'))
        patch.object(rights_manager, 'RIGHTS_CAPS', True).start()
        self.addCleanup(patch.stopall)
        for is_auth in (False, True):
            old = self.rm._legacy_get_allowed_cli_commands('MD1ADM', CLI_TYP_NODE, is_auth, 'telnet_guest')
            new = self.rm.get_allowed_cli_commands('MD1ADM', CLI_TYP_NODE, is_auth, 'telnet_guest')
            self.assertLessEqual({'CONNECT', 'C!', 'MONITOR'}, set(old))
            self.assertEqual(set(old) - set(new), {'CONNECT', 'C!', 'MONITOR'})
            self.assertLessEqual(set(new), set(old))

    def test_facade_functions(self):
        state = {'login': False, 'conn': None}
        self.rm._prp_root = SimpleNamespace(prp_auth=SimpleNamespace(is_authenticated=lambda call: state['login']))
        diffs = set()
        for call in CALLS:
            for function in FUNCTIONS + ('remote_monitor', 'log_level'):
                for login in (False, True):
                    for guest in (False, True):
                        state['login'] = login
                        self.rm._prp_root.connection = SimpleNamespace(fixed_rights_level='telnet_guest') \
                            if guest else None
                        old = bool(self.rm._legacy_is_function_allowed(call, function))
                        new = bool(self.rm.is_function_allowed(call, function))
                        if old != new:
                            diffs.add((call, function, login, guest))
        self.assertEqual(diffs, set())         # N60: exactly like before

    def test_switch_back_to_the_legacy_implementation(self):
        from UserDB import rights_manager
        with patch.object(rights_manager, 'CORE_RIGHTS', False), \
                patch.object(self.rm, '_core_allowed', side_effect=AssertionError('core used')):
            self.assertTrue(self.rm.get_allowed_cli_commands('MD1BAS', CLI_TYP_NODE, False))
            self.assertFalse(self.rm.is_cli_right('MD1BAS', 'routing_sysop', False))

    def test_error_is_fail_closed(self):
        with patch.object(self.rm, '_get_user_level', side_effect=RuntimeError('db gone')), \
                self.assertLogs('PoPT', level='ERROR'):
            self.assertEqual(self.rm.get_allowed_cli_commands('MD1ADM', CLI_TYP_NODE, True), [])


class LegacyMappingTest(unittest.TestCase):

    def test_ssid_may_raise_switch(self):
        """ decision B: switch for F4, off from R5 on after the user's decision """
        levels = getNew_RightLevelTab()
        glb = {'default_level': 'guest'}
        ident = with_login(make_identity('MD1EXT-2', 'ax25', 'in', 'link'), 'sys')
        self.assertEqual(policy_from_legacy(levels, glb, ENTRIES).effective_role(ident), 'admin')
        self.assertEqual(policy_from_legacy(levels, glb, ENTRIES, ssid_may_raise=False).effective_role(ident),
                         'operator')   # the SSID (admin) gets no more than its base call (extended)
        ident = with_login(make_identity('MD1BAS-9', 'ax25', 'in', 'link'), 'sys')
        entries = dict(ENTRIES, **{'MD1BAS-9': entry(rights='admin')})
        self.assertEqual(policy_from_legacy(levels, glb, entries).effective_role(ident), 'admin')
        self.assertEqual(policy_from_legacy(levels, glb, entries, ssid_may_raise=False).effective_role(ident), 'user')


class LevelNotesTest(unittest.TestCase):
    """ R5' (display only): notes per level and the report about 'all' """
    LEVELS = {'minimal': {'no_login': ['QUIT'], 'with_login': []},
              'basic': {'no_login': ['QUIT', 'MH'], 'with_login': ['all']},
              'admin': {'no_login': ['all'], 'with_login': []},
              'telnet_guest': {'no_login': ['QUIT'], 'with_login': []},
              'friends': {'no_login': ['all', 'prp_admin'], 'with_login': []}}

    def test_level_notes(self):
        from core.rights import legacy as lg
        self.assertEqual(lg.level_notes(self.LEVELS, 'basic', 'basic'),
                         [lg.NOTE_DEFAULT, lg.NOTE_ALL_WITH_LOGIN, lg.NOTE_NO_PRP_ADMIN])
        self.assertEqual(lg.level_notes(self.LEVELS, 'admin', 'basic'), [lg.NOTE_ALL_NO_LOGIN, lg.NOTE_ALL_WITH_LOGIN])
        self.assertEqual(lg.level_notes(self.LEVELS, 'minimal', 'basic'), [lg.NOTE_MINIMAL])
        self.assertEqual(lg.level_notes(self.LEVELS, 'telnet_guest', 'basic'), [lg.NOTE_TELNET_GUEST])
        self.assertIn(lg.NOTE_NO_PRP_ADMIN, lg.level_notes(self.LEVELS, 'friends', 'basic'))
        self.assertEqual(lg.level_notes(self.LEVELS, 'missing', 'basic'), [])

    def test_all_report(self):
        from core.rights.legacy import all_report
        entries = {'MD1ADM': entry(rights='admin'), 'MD1BAS': entry(rights='basic'), 'MD1MIN': entry(rights='minimal'),
                   'MD1CUS': entry(rights={'no_login': ['all'], 'with_login': []}),
                   'MD1BLK': entry(rights='admin', blocked=True), 'MD1NEW': entry(), 'MD1NEW-2': entry()}
        report = all_report(self.LEVELS, {'default_level': 'basic'}, entries)
        self.assertEqual(report['no_login'], [('MD1ADM', 'admin'), ('MD1CUS', 'custom')])
        self.assertEqual(report['with_login'], [('MD1BAS', 'basic')])
        self.assertEqual(report['default'], ('basic', 2))

    def test_entry_notes(self):
        from core.rights import legacy as lg
        self.assertEqual(lg.entry_notes('basic', self.LEVELS, 'basic', inherited='default'),
                         [(lg.NOTE_FROM_DEFAULT, ('basic',)), (lg.NOTE_ALL_WITH_LOGIN, ()), (lg.NOTE_NO_PRP_ADMIN, ())])
        self.assertEqual(lg.entry_notes('admin', self.LEVELS, 'basic', inherited='base', base_call='MD1ABC',
                                        blocked=True)[:2],
                         [(lg.NOTE_BLOCKED, ()), (lg.NOTE_FROM_BASE, ('MD1ABC',))])
        self.assertEqual(lg.entry_notes({'no_login': ['all'], 'with_login': []}, self.LEVELS),
                         [(lg.NOTE_CUSTOM_BASE, ()), (lg.NOTE_ALL_NO_LOGIN, ()), (lg.NOTE_ALL_WITH_LOGIN, ())])
        self.assertEqual(lg.entry_notes('', self.LEVELS), [])


if __name__ == '__main__':
    unittest.main()
