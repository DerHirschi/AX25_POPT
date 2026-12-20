"""DEV-Rechte R1: the model (core/rights) against today's rights_manager, with the factory tables.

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
CLI_RIGHTS = ('routing_sysop', 'security_sysop')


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
    'MD1CUS': entry(rights={'no_login': ['MH', 'INFO'], 'with_login': ['NODES', 'SEC', 'routing_sysop'],
                            'cli_rights': 2}),
    'MD1ALL': entry(rights={'no_login': ['MH'], 'with_login': ['all'], 'cli_rights': 2}),
    'MD1ANY': entry(rights={'no_login': ['all'], 'with_login': [], 'cli_rights': 2}),
    'MD1SEC': entry(rights={'no_login': ['SEC', 'gui_rem_mon', 'prp_admin'], 'with_login': [], 'cli_rights': 2}),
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
                    old = set(self.rm.get_allowed_cli_commands(call, cli_type, is_auth=login, **legacy_kwargs))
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
                old = set(self.rm.get_allowed_cli_commands(call, cli_type, is_auth=False))
                new = set(self.policy.allowed_cli(self.ident(call, 'telnet', 'verified', 'telnet_pw'), base))
                self.assertEqual(old ^ new, EXPECTED_CLI.get((call, cli_type, False), set()), (call, cli_type))

    def test_functions_prp(self):
        self.rm._prp_root = SimpleNamespace(prp_auth=SimpleNamespace(is_authenticated=lambda call: self._logged))
        diffs = set()
        for call in CALLS:
            for function in FUNCTIONS:
                for login in (False, True):
                    self._logged = login
                    old = bool(self.rm.is_function_allowed(call, function))
                    new = self.policy.has_right(self.ident(call, 'prp', 'link', 'prp' if login else None),
                                                right_of(function))
                    if old != new:
                        diffs.add((call, function, login))
        self.assertEqual(diffs, EXPECTED_FUNCTIONS)

    def test_cli_function_rights(self):
        for call in CALLS:
            for right in CLI_RIGHTS:
                for login in (False, True):
                    old = bool(self.rm.is_cli_right(call, right, login))
                    new = self.policy.has_right(self.ident(call, login='sys' if login else None), right_of(right))
                    self.assertEqual(old, new, (call, right, login))

    def test_remote_access_off_blocks_everything_remote(self):
        self.glb['remote_access_allowed'] = False
        policy = policy_from_legacy(self.levels, self.glb, ENTRIES)
        self.assertEqual(policy.allowed_cli(self.ident('MD1ADM', login='sys'), ['MH', 'QUIT']), [])
        local = make_identity('MD1ADM', 'local', 'local', 'local')
        self.assertEqual(policy.allowed_cli(local, ['MH']), ['MH'])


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


if __name__ == '__main__':
    unittest.main()
