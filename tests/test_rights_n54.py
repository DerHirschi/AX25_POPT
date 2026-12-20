"""DEV-Rechte R2a (user decision N54): rights decisions of UserDB/rights_manager.py with the factory tables.

Part 1 (this file, class Unchanged*): what must stay as it is through N54 - known stations with 'basic',
'extended', custom rights per call, SSID inheritance, blocking.
All calls are invented (MD<n>xxx); no file access, the user DB is a small fake.
"""
import copy
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from cfg.constant import CLI_TYP_NODE, CLI_TYP_BOX
from cfg.default_config import getNew_RightLevelTab
from core.security.config import SECURITY_CLI_CMDS
from UserDB.rights_manager import PRPRightsManager


class _FakeDB:
    """ get_entry like UserDB: exact key, else base call, else None. """
    def __init__(self, entries):
        self.db = entries

    def get_entry(self, call_str, add_new=True, with_ssid=False):
        call_str = str(call_str).upper()
        if call_str in self.db:
            return self.db[call_str]
        return self.db.get(call_str.split('-')[0])


class _FakePRPRoot:
    def __init__(self, logged_in=False):
        self.prp_auth = SimpleNamespace(is_authenticated=lambda call: logged_in)
        self.prp_state_manager = SimpleNamespace(pending_states={}, own={})


def entry(**kw):
    base = dict(rights=None, blocked=False, auth_password=None, sys_pw='')
    base.update(kw)
    return SimpleNamespace(**base)


class RightsCase(unittest.TestCase):
    """ Manager over the factory level table (a deep copy per test) and a fake user DB. """
    default_level = 'basic'

    def setUp(self):
        self.levels = copy.deepcopy(getNew_RightLevelTab())
        # what Main_CFG._update_old_CFGs adds on load (security migration)
        self.levels['basic']['with_login'] += list(SECURITY_CLI_CMDS)
        p = patch('UserDB.rights_manager.POPT_CFG')
        self.cfg = p.start()
        self.addCleanup(p.stop)
        self.cfg.right_level_tab = self.levels
        self.glb = {'default_level': self.default_level, 'remote_access_allowed': True, 'block_list': []}
        self.cfg.global_rights = self.glb

    def manager(self, entries, prp_logged_in=None):
        rm = PRPRightsManager.__new__(PRPRightsManager)
        rm._prp_root = None if prp_logged_in is None else _FakePRPRoot(prp_logged_in)
        rm._user_db = _FakeDB(entries)
        rm._predefined_levels = self.levels
        rm._global_rights = self.glb
        return rm

    def cmds(self, rm, call, login=False, typ=CLI_TYP_NODE):
        return set(rm.get_allowed_cli_commands(call, typ, is_auth=login))


class UnchangedKnownStationsTest(RightsCase):
    """ Stations the sysop knows (explicit level or custom rights) keep exactly their rights. """

    def test_basic_without_login(self):
        rm = self.manager({'MD1ABC': entry(rights='basic')})
        cmds = self.cmds(rm, 'MD1ABC')
        for cmd in ('CONNECT', 'C!', 'AXIP', 'MH', 'NODES', 'QUIT', 'ALIAS'):
            self.assertIn(cmd, cmds)
        self.assertNotIn('SEC', cmds)
        self.assertFalse(rm.is_cli_right('MD1ABC', 'routing_sysop', False))

    def test_basic_with_sys_login_gets_sec(self):
        rm = self.manager({'MD1ABC': entry(rights='basic')})
        self.assertIn('SEC', self.cmds(rm, 'MD1ABC', login=True))
        self.assertFalse(rm.is_cli_right('MD1ABC', 'routing_sysop', True))

    def test_extended(self):
        rm = self.manager({'MD2ABC': entry(rights='extended')})
        without = self.cmds(rm, 'MD2ABC')
        self.assertIn('AXIP', without)
        self.assertNotIn('SEC', without)
        self.assertFalse(rm.is_cli_right('MD2ABC', 'routing_sysop', False))
        self.assertIn('SEC', self.cmds(rm, 'MD2ABC', login=True))
        self.assertTrue(rm.is_cli_right('MD2ABC', 'routing_sysop', True))

    def test_custom_rights_per_call(self):
        custom = {'no_login': ['MH', 'QUIT'], 'with_login': ['NODES'], 'cli_rights': 2}
        rm = self.manager({'MD3ABC': entry(rights=custom)})
        self.assertTrue({'MH', 'QUIT'} <= self.cmds(rm, 'MD3ABC'))
        self.assertNotIn('NODES', self.cmds(rm, 'MD3ABC'))
        self.assertIn('NODES', self.cmds(rm, 'MD3ABC', login=True))

    def test_ssid_inherits_base_call(self):
        rm = self.manager({'MD4ABC': entry(rights='extended')})
        self.assertIn('AXIP', self.cmds(rm, 'MD4ABC-7'))
        self.assertTrue(rm.is_cli_right('MD4ABC-7', 'routing_sysop', True))

    def test_block_on_base_call_blocks_every_ssid(self):
        rm = self.manager({'MD5ABC': entry(rights='extended', blocked=True)})
        self.assertEqual(self.cmds(rm, 'MD5ABC-3'), set())
        self.glb['block_list'] = ['MD6ABC']
        self.assertEqual(self.cmds(self.manager({}), 'MD6ABC-1'), set())

    def test_box_cli_filters_by_type(self):
        rm = self.manager({'MD1ABC': entry(rights='basic')})
        cmds = self.cmds(rm, 'MD1ABC', typ=CLI_TYP_BOX)
        self.assertIn('LB', cmds)
        self.assertNotIn('NODES', cmds)

    def test_prp_monitor_rights_basic(self):
        rm = self.manager({'MD1ABC': entry(rights='basic')}, prp_logged_in=False)
        self.assertFalse(rm.is_function_allowed('MD1ABC', 'gui_rem_mon'))
        rm = self.manager({'MD1ABC': entry(rights='basic')}, prp_logged_in=True)
        self.assertTrue(rm.is_function_allowed('MD1ABC', 'gui_rem_mon'))
        rm = self.manager({'MD2ABC': entry(rights='extended')}, prp_logged_in=False)
        self.assertTrue(rm.is_function_allowed('MD2ABC', 'cli_rem_mon'))


if __name__ == '__main__':
    unittest.main()
