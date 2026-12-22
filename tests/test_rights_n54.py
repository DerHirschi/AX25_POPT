"""DEV-Rechte R2a (user decision N54): rights decisions of UserDB/rights_manager.py with the factory tables.

Unchanged*: what must stay as it is through N54 - known stations with 'basic', 'extended', custom rights
per call, SSID inheritance, blocking. N54*: the new rules (admin only after the login, PRP admin only for admin).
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



class N54AdminNeedsLoginTest(RightsCase):
    """ N54 rule 1: 'all' in no_login does not count without login - there 'admin' is like 'basic'. """

    def test_admin_without_login_is_like_basic(self):
        rm = self.manager({'MD1ADM': entry(rights='admin'), 'MD1USR': entry(rights='basic')})
        self.assertEqual(self.cmds(rm, 'MD1ADM'), self.cmds(rm, 'MD1USR'))
        self.assertNotIn('SEC', self.cmds(rm, 'MD1ADM'))
        self.assertFalse(rm.is_cli_right('MD1ADM', 'routing_sysop', False))
        self.assertFalse(rm.is_cli_right('MD1ADM', 'security_sysop', False))

    def test_admin_with_sys_login_gets_everything(self):
        rm = self.manager({'MD1ADM': entry(rights='admin')})
        self.assertIn('SEC', self.cmds(rm, 'MD1ADM', login=True))
        self.assertTrue(rm.is_cli_right('MD1ADM', 'routing_sysop', True))

    def test_custom_all_without_login(self):
        custom = {'no_login': ['all'], 'with_login': [], 'cli_rights': 2}
        rm = self.manager({'MD2ABC': entry(rights=custom)})
        self.assertFalse(rm.is_cli_right('MD2ABC', 'routing_sysop', False))
        self.assertTrue(rm.is_cli_right('MD2ABC', 'routing_sysop', True))
        self.assertNotIn('SEC', self.cmds(rm, 'MD2ABC'))

    def test_no_login_all_is_not_changed_in_the_table(self):
        rm = self.manager({'MD1ADM': entry(rights='admin')})
        self.cmds(rm, 'MD1ADM')
        self.assertEqual(self.levels['admin']['no_login'], ['all'])

    def test_custom_rights_of_the_entry_stay_unchanged(self):
        custom = {'no_login': ['MH'], 'with_login': [], 'cli_rights': 2}
        rm = self.manager({'MD3ABC': entry(rights=custom)})
        self.cmds(rm, 'MD3ABC', login=True)
        self.assertEqual(custom, {'no_login': ['MH'], 'with_login': [], 'cli_rights': 2})

    def test_prp_functions_of_admin_need_login(self):
        rm = self.manager({'MD1ADM': entry(rights='admin')}, prp_logged_in=False)
        self.assertFalse(rm.is_function_allowed('MD1ADM', 'gui_rem_mon'))
        rm = self.manager({'MD1ADM': entry(rights='admin')}, prp_logged_in=True)
        self.assertTrue(rm.is_function_allowed('MD1ADM', 'gui_rem_mon'))


class N54PrpAdminOnlyAdminTest(RightsCase):
    """ N54 rule 2: PRP admin only for the level 'admin' (with login) or custom rights naming it. """

    def test_login_alone_gives_no_prp_admin(self):
        for level in ('guest', 'basic', 'extended'):
            rm = self.manager({'MD1ABC': entry(rights=level)}, prp_logged_in=True)
            self.assertFalse(rm.is_function_allowed('MD1ABC', 'prp_admin'), level)

    def test_prp_admin_in_with_login_of_another_level_does_not_count(self):
        self.levels['basic']['with_login'].append('prp_admin')       # old configs had it there
        rm = self.manager({'MD1ABC': entry(rights='basic')}, prp_logged_in=True)
        self.assertFalse(rm.is_function_allowed('MD1ABC', 'prp_admin'))

    def test_admin_level(self):
        rm = self.manager({'MD1ADM': entry(rights='admin')}, prp_logged_in=False)
        self.assertFalse(rm.is_function_allowed('MD1ADM', 'prp_admin'))
        rm = self.manager({'MD1ADM': entry(rights='admin')}, prp_logged_in=True)
        self.assertTrue(rm.is_function_allowed('MD1ADM', 'prp_admin'))

    def test_custom_rights_naming_prp_admin(self):
        custom = {'no_login': ['MH'], 'with_login': ['prp_admin'], 'cli_rights': 2}
        rm = self.manager({'MD2ABC': entry(rights=custom)}, prp_logged_in=True)
        self.assertTrue(rm.is_function_allowed('MD2ABC', 'prp_admin'))
        rm = self.manager({'MD2ABC': entry(rights=custom)}, prp_logged_in=False)
        self.assertFalse(rm.is_function_allowed('MD2ABC', 'prp_admin'))

    def test_manager_no_longer_writes_prp_admin_into_the_levels(self):
        from UserDB import rights_manager
        self.assertFalse(hasattr(rights_manager.PRPRightsManager, '_ensure_prp_admin_rights'))



class N54FactoryValuesTest(RightsCase):
    """ N54 rule 3: new configs - unknown stations are guests with the TNN-like read-only commands. """
    default_level = 'guest'

    def test_factory_default_level_is_guest(self):
        from cfg.default_config import getNew_globalRights
        self.assertEqual(getNew_globalRights()['default_level'], 'guest')

    def test_unknown_station_is_guest(self):
        rm = self.manager({})
        cmds = self.cmds(rm, 'MD9NEW')
        for cmd in ('MH', 'NODES', 'ROUTES', 'LINKS', 'INFO', 'HELP', 'USER', 'CONNECT', 'MONITOR', 'GAME',
                    'NAME', 'QUIT'):
            self.assertIn(cmd, cmds)
        for cmd in ('C!', 'AXIP', 'SEC', 'PING', 'ACHAT', 'ACLEAR', 'PRMAIL', 'EMAIL', 'WEB'):
            self.assertNotIn(cmd, cmds)
        self.assertFalse(rm.is_cli_right('MD9NEW', 'routing_sysop', True))

    def test_guest_in_the_mailbox_like_fbb(self):
        cmds = self.cmds(self.manager({}), 'MD9NEW', typ=CLI_TYP_BOX)
        for cmd in ('LB', 'LN', 'LL', 'R', 'SP', 'SB', 'SR'):
            self.assertIn(cmd, cmds)
        for cmd in ('K', 'KM', 'MR', 'ALTER'):
            self.assertNotIn(cmd, cmds)

    def test_guest_login_adds_nothing(self):
        rm = self.manager({})
        self.assertEqual(self.cmds(rm, 'MD9NEW'), self.cmds(rm, 'MD9NEW', login=True))

    def test_guest_list_names_only_known_commands(self):
        from cli.cli_const import CLI_GUEST_CMDS, CLI_DEF_CMD_ALL
        self.assertLessEqual(set(CLI_GUEST_CMDS), set(CLI_DEF_CMD_ALL))
        self.assertEqual(len(CLI_GUEST_CMDS), len(set(CLI_GUEST_CMDS)))

    def test_minimal_is_the_old_guest(self):
        # the old guest (quit/help) + TIME and STAT, which TNN gives to everybody (KOORDINATION>RECHTE-22 T1)
        from cli.cli_const import CLI_DEF_CMD_BASIC, CLI_MINIMAL_CMDS
        self.assertEqual(CLI_MINIMAL_CMDS, CLI_DEF_CMD_BASIC + ['TIME', 'STAT'])
        self.assertEqual(self.levels['minimal']['no_login'], CLI_MINIMAL_CMDS)
        self.assertIsNot(self.levels['minimal']['no_login'], CLI_MINIMAL_CMDS)
        rm = self.manager({'MD1BOT': entry(rights='minimal')})
        self.assertEqual(self.cmds(rm, 'MD1BOT'), {'QUIT', 'BYE', 'HELP', '?', 'TIME', 'STAT'})

    def test_custom_rights_gain_nothing_from_the_new_guest(self):
        custom = {'no_login': ['MH'], 'with_login': [], 'cli_rights': 2}
        for drop_minimal in (False, True):          # True: an old config before the migration step 4
            if drop_minimal:
                self.levels.pop('minimal')
            rm = self.manager({'MD3ABC': entry(rights=custom)})
            base = {'QUIT', 'BYE', 'HELP', '?'} | (set() if drop_minimal else {'TIME', 'STAT'})   # minimal
            self.assertEqual(self.cmds(rm, 'MD3ABC'), {'MH'} | base, drop_minimal)

    def test_basic_has_no_prp_admin(self):
        self.assertNotIn('prp_admin', getNew_RightLevelTab()['basic']['with_login'])


class TelnetGuestLevelTest(RightsCase):
    """ KOORDINATION>RECHTE-7 R-M2 / CLI-55 (A): the anonymous telnet guest (internet, call not proven) has a
    fixed level of its own: no CONNECT onto the air, no monitor, no mailbox, no profile of the claimed call. """
    default_level = 'guest'

    def telnet_cmds(self, rm, call, login=False, typ=CLI_TYP_NODE):
        from UserDB.rights_manager import TELNET_GUEST_LEVEL
        return set(rm.get_allowed_cli_commands(call, typ, is_auth=login, level=TELNET_GUEST_LEVEL))

    def test_read_only_without_connect(self):
        rm = self.manager({'MD1ADM': entry(rights='admin')})
        for login in (False, True):
            cmds = self.telnet_cmds(rm, 'MD1ADM', login=login)
            for cmd in ('QUIT', 'HELP', 'MH', 'NODES', 'ROUTES', 'INFO'):
                self.assertIn(cmd, cmds)
            for cmd in ('CONNECT', 'C!', 'MONITOR', 'CONV', 'CONVERS', 'CH', 'ALIAS', 'BELL', 'R', 'LB', 'SP',
                        'NAME', 'QTH', 'GAME', 'AXIP', 'SEC', 'PING', 'ACHAT', 'UDB', 'SYS'):
                self.assertNotIn(cmd, cmds)
            self.assertFalse(rm.is_cli_right('MD1ADM', 'routing_sysop', login, level='telnet_guest'))

    def test_nothing_in_the_mailbox(self):
        cmds = self.telnet_cmds(self.manager({}), 'MD9NEW', typ=CLI_TYP_BOX)
        for cmd in ('LB', 'LN', 'LM', 'LL', 'R', 'FWDINFO', 'SP', 'SB', 'SR', 'K', 'ALTER'):
            self.assertNotIn(cmd, cmds)

    def test_list_is_a_subset_of_the_guest_list(self):
        from cli.cli_const import CLI_TELNET_GUEST_CMDS, CLI_GUEST_CMDS
        self.assertLessEqual(set(CLI_TELNET_GUEST_CMDS), set(CLI_GUEST_CMDS))
        self.assertEqual(len(CLI_TELNET_GUEST_CMDS), len(set(CLI_TELNET_GUEST_CMDS)))
        self.assertEqual(self.levels['telnet_guest'], {'no_login': CLI_TELNET_GUEST_CMDS, 'with_login': []})

    def test_missing_level_falls_back_to_minimal(self):
        """ a config without the level (or a level deleted by hand) must not gain the guest list """
        self.levels.pop('telnet_guest')
        rm = self.manager({'MD1OLD': entry(rights='gone')})
        minimal = {'QUIT', 'BYE', 'HELP', '?', 'TIME', 'STAT'}
        self.assertEqual(self.telnet_cmds(rm, 'MD9NEW'), minimal)
        self.assertEqual(self.cmds(rm, 'MD1OLD'), minimal)

    def test_protected_in_the_editor(self):
        from UserDB.rights_manager import level_edit_error
        self.assertEqual(level_edit_error('telnet_guest', 'guest', True), 'error_level_telnet_guest_protected')
        self.assertEqual(level_edit_error('telnet_guest', 'guest', False), 'error_level_telnet_guest_protected')


if __name__ == '__main__':
    unittest.main()
