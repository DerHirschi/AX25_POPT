"""DEV-UserDB R1: rights manager (UserDB/rights_manager.py) - findings U8, U17, review R17 M2.

All calls are invented (MD<n>xxx); no file access, the user DB is a small fake.
"""
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from UserDB.rights_manager import PRPRightsManager, logger

LEVELS = {'guest': {'no_login': ['QUIT'], 'with_login': []},
          'basic': {'no_login': ['QUIT', 'NODES'], 'with_login': ['all']},
          'admin': {'no_login': ['all'], 'with_login': ['all']}}


class _FakeDB:
    """ get_entry like UserDB: exact key, else base call, else None. """
    def __init__(self, entries):
        self.db = entries

    def get_entry(self, call_str, add_new=True, with_ssid=False):
        call_str = str(call_str).upper()
        if call_str in self.db:
            return self.db[call_str]
        return self.db.get(call_str.split('-')[0])


def _entry(**kw):
    base = dict(rights=None, blocked=False, auth_password=None, sys_pw='')
    base.update(kw)
    return SimpleNamespace(**base)


def _manager(entries, levels=None, glb=None):
    rm = PRPRightsManager.__new__(PRPRightsManager)
    rm._prp_root = None
    rm._user_db = _FakeDB(entries)
    rm._predefined_levels = dict(LEVELS if levels is None else levels)
    rm._global_rights = dict(glb or {'default_level': 'basic', 'remote_access_allowed': True, 'block_list': []})
    return rm


class RightsLevelFallbackTest(unittest.TestCase):
    """ U17: deleting/renaming 'guest' in the editor made every rights check fail with KeyError. """

    def _cfg(self, levels):
        p = patch('UserDB.rights_manager.POPT_CFG')
        cfg = p.start()
        self.addCleanup(p.stop)
        cfg.right_level_tab = levels
        return cfg

    def test_unknown_level_falls_back_to_guest(self):
        self._cfg(LEVELS)
        rm = _manager({'MD1ABC': _entry(rights='gone')})
        self.assertFalse(rm.is_cli_right('MD1ABC', 'NODES', False))
        self.assertTrue(rm.is_cli_right('MD1ABC', 'QUIT', False))

    def test_no_guest_level_means_no_rights_not_keyerror(self):
        levels = {k: v for k, v in LEVELS.items() if k != 'guest'}
        self._cfg(levels)
        rm = _manager({'MD1ABC': _entry(rights='gone')}, levels=levels)
        self.assertFalse(rm.is_cli_right('MD1ABC', 'QUIT', True))
        self.assertEqual(rm.get_allowed_cli_commands('MD1ABC', 'NODE', True), [])
        # known levels keep working without 'guest'
        rm2 = _manager({'MD2ABC': _entry(rights='admin')}, levels=levels)
        self.assertTrue(rm2.is_cli_right('MD2ABC', 'NODES', False))

    def test_custom_rights_without_guest(self):
        levels = {k: v for k, v in LEVELS.items() if k != 'guest'}
        self._cfg(levels)
        rm = _manager({'MD1ABC': _entry(rights={'no_login': ['NODES'], 'cli_rights': 2})}, levels=levels)
        self.assertIn('NODES', rm.get_allowed_cli_commands('MD1ABC', 'NODE', False))

    def test_missing_level_warns_once(self):
        from cfg.logger_config import logger
        levels = {'basic': LEVELS['basic']}
        self._cfg(levels)
        rm = _manager({'MD1ABC': _entry(rights='gone')}, levels=levels)
        with self.assertLogs(logger, level='WARNING') as logs:
            rm.is_cli_right('MD1ABC', 'QUIT', False)
            rm.is_cli_right('MD1ABC', 'QUIT', False)
        self.assertEqual(len([r for r in logs.output if 'gone' in r]), 1)


class RightsBaseCallTest(unittest.TestCase):
    """ U8 / F6: rights, blocking and login password belong to the base call. Before, a station heard once
    with an SSID kept the default level and no block on that SSID after the sysop restricted the base call. """

    def setUp(self):
        p = patch('UserDB.rights_manager.POPT_CFG')
        cfg = p.start()
        self.addCleanup(p.stop)
        cfg.right_level_tab = LEVELS

    def test_block_of_base_call_covers_existing_ssid_entry(self):
        rm = _manager({'MD1ABC': _entry(blocked=True), 'MD1ABC-7': _entry()})
        self.assertFalse(rm.is_remote_access_allowed('MD1ABC-7'))
        self.assertFalse(rm.is_remote_access_allowed('MD1ABC-3'))
        self.assertFalse(rm.is_remote_access_allowed('MD1ABC'))

    def test_block_on_ssid_entry_still_blocks_that_ssid(self):
        rm = _manager({'MD1ABC': _entry(), 'MD1ABC-7': _entry(blocked=True)})
        self.assertFalse(rm.is_remote_access_allowed('MD1ABC-7'))
        self.assertTrue(rm.is_remote_access_allowed('MD1ABC'))

    def test_global_block_list_covers_ssids(self):
        rm = _manager({}, glb={'default_level': 'basic', 'block_list': ['md1abc']})
        self.assertFalse(rm.is_remote_access_allowed('MD1ABC-7'))
        self.assertTrue(rm.is_remote_access_allowed('MD1ABD-7'))

    def test_ssid_without_own_rights_gets_base_call_rights(self):
        # the U8 bug: MD1ABC-7 heard once before the sysop restricted MD1ABC kept the default level
        rm = _manager({'MD1ABC': _entry(rights='guest'), 'MD1ABC-7': _entry()})
        self.assertFalse(rm.is_cli_right('MD1ABC-7', 'NODES', False))
        rm = _manager({'MD1ABC': _entry(rights='admin'), 'MD1ABC-7': _entry(rights='')})
        self.assertTrue(rm.is_cli_right('MD1ABC-7', 'routing_sysop', True))     # N54: 'all' after the login
        custom = {'no_login': ['mesh_console'], 'with_login': [], 'cli_rights': 2}
        rm = _manager({'MD1ABC': _entry(rights=custom), 'MD1ABC-7': _entry()})
        self.assertTrue(rm.is_cli_right('MD1ABC-7', 'mesh_console', False))
        rm = _manager({'MD1ABC': _entry(rights='guest')})          # no SSID entry at all
        self.assertFalse(rm.is_cli_right('MD1ABC-3', 'NODES', False))

    def test_existing_ssid_restriction_is_kept(self):
        # R17 M2: base admin (or a saved default level), SSID restricted to guest (bot, digi) - stays guest
        for base_level in ('admin', 'basic'):
            rm = _manager({'MD1ABC': _entry(rights=base_level), 'MD1ABC-7': _entry(rights='guest')})
            self.assertFalse(rm.is_cli_right('MD1ABC-7', 'NODES', False), base_level)
            self.assertTrue(rm.is_cli_right('MD1ABC', 'NODES', False), base_level)

    def test_existing_ssid_rights_above_base_are_kept(self):
        # R17 M2: no silent change in the other direction either (sysop's own SSID with admin)
        rm = _manager({'MD1ABC': _entry(rights='guest'), 'MD1ABC-7': _entry(rights='admin')})
        self.assertTrue(rm.is_cli_right('MD1ABC-7', 'routing_sysop', True))     # N54: 'all' after the login
        self.assertFalse(rm.is_cli_right('MD1ABC', 'NODES', False))

    def test_block_of_base_call_wins_over_ssid_rights(self):
        rm = _manager({'MD1ABC': _entry(blocked=True), 'MD1ABC-7': _entry(rights='admin')})
        self.assertFalse(rm.is_remote_access_allowed('MD1ABC-7'))
        self.assertFalse(rm.is_cli_right('MD1ABC-7', 'routing_sysop', False))

    def test_ssid_rights_used_while_base_has_none(self):
        rm = _manager({'MD1ABC': _entry(), 'MD1ABC-7': _entry(rights='admin')})
        self.assertTrue(rm.is_cli_right('MD1ABC-7', 'NODES', False))

    def test_set_auth_password_goes_to_base_call(self):
        base, ssid = _entry(), _entry()
        rm = _manager({'MD1ABC': base, 'MD1ABC-7': ssid})
        rm._user_db.save_data = lambda: None
        rm.set_auth_password('MD1ABC-7', 'pw-new')
        self.assertEqual((base.auth_password, ssid.auth_password), ('pw-new', None))
        self.assertEqual(rm.get_auth_password('MD1ABC-7'), 'pw-new')

    def test_unknown_call_gets_default_level(self):
        rm = _manager({})
        self.assertTrue(rm.is_cli_right('MD9NEW-2', 'NODES', False))      # 'basic'

    def test_auth_password_from_base_call(self):
        rm = _manager({'MD1ABC': _entry(auth_password='pw-base'), 'MD1ABC-7': _entry()})
        self.assertEqual(rm.get_auth_password('MD1ABC-7'), 'pw-base')
        rm = _manager({'MD1ABC': _entry(), 'MD1ABC-7': _entry(auth_password='pw-old')})
        self.assertEqual(rm.get_auth_password('MD1ABC-7'), 'pw-old')
        self.assertIsNone(_manager({}).get_auth_password('MD1ABC'))

    def test_sys_password_stays_per_entry(self):
        rm = _manager({'MD1ABC': _entry(sys_pw='base'), 'MD1ABC-7': _entry(sys_pw='node')})
        self.assertEqual(rm.get_sys_password('MD1ABC-7'), 'node')


class RightsTabStoreTest(unittest.TestCase):
    """ R17 M2: the rights tab stores 'not set' for the level an entry inherits anyway, so a saved default
    level no longer overrides the base call (for an SSID) or a later change of the default level. """

    def setUp(self):
        p = patch('UserDB.rights_manager.POPT_CFG')
        cfg = p.start()
        self.addCleanup(p.stop)
        cfg.global_rights = {'default_level': 'basic'}

    def test_inherited_rights(self):
        from UserDB.rights_manager import inherited_rights
        custom = {'no_login': ['XYZ']}
        db = _FakeDB({'MD1ABC': _entry(rights='admin'), 'MD2ABC': _entry(rights=custom), 'MD3ABC': _entry()})
        self.assertEqual(inherited_rights(db, 'MD1ABC-7'), ('admin', None))
        self.assertEqual(inherited_rights(db, 'MD1ABC'), ('basic', None))      # base call: default level
        self.assertEqual(inherited_rights(db, 'MD2ABC-1'), ('custom', custom))
        self.assertEqual(inherited_rights(db, 'MD3ABC-1'), ('basic', None))
        self.assertEqual(inherited_rights(db, 'MD9NEW-1'), ('basic', None))

    def test_rights_to_store(self):
        # R17b U-S1: only inherited rights saved unchanged stay 'not set'; a choice is stored explicitly
        from UserDB.rights_manager import rights_to_store
        self.assertIsNone(rights_to_store('basic', 'basic'))                 # shown default, unchanged
        self.assertIsNone(rights_to_store('admin', 'admin'))                 # shown base level, unchanged
        self.assertEqual(rights_to_store('guest', 'admin'), 'guest')         # restriction below the base
        self.assertEqual(rights_to_store('basic', None), 'basic')            # entry had own rights: explicit
        custom = {'no_login': ['QUIT', 'NODES'], 'with_login': []}
        self.assertIsNone(rights_to_store({'no_login': ['NODES', 'QUIT'], 'with_login': []}, custom))
        changed = {'no_login': ['QUIT'], 'with_login': []}
        self.assertIs(rights_to_store(changed, custom), changed)
        self.assertEqual(rights_to_store('basic', custom), 'basic')
        self.assertIs(rights_to_store(changed, 'basic'), changed)


class IsBlockedTest(unittest.TestCase):
    """ is_blocked/blocked_reason: one block check for PRP, telnet, BBS web and GUI login - without the global
    PRP switch and without a PRP answer (KOORDINATION>USERDB-13). """
    GLB = {'block_list': ['md9bad'], 'remote_access_allowed': False}

    def test_reasons(self):
        from UserDB.rights_manager import blocked_reason, is_blocked
        db = _FakeDB({'MD1ABC': _entry(blocked=True), 'MD2ABC': _entry(), 'MD2ABC-7': _entry(blocked=True),
                      'MD3ABC': _entry()})
        for call, reason in (('MD9BAD', 'block_list'), ('MD9BAD-3', 'block_list'),
                             ('MD1ABC', 'user_db'), ('MD1ABC-5', 'user_db'),
                             ('md2abc-7', 'user_db'), ('MD2ABC', ''), ('MD2ABC-1', ''),
                             ('MD3ABC', ''), ('MD4NEW-2', ''), ('', '')):
            self.assertEqual(blocked_reason(call, db, self.GLB), reason, call)
            self.assertEqual(is_blocked(call, db, self.GLB), bool(reason), call)

    def test_global_prp_switch_does_not_block(self):
        from UserDB.rights_manager import is_blocked
        self.assertFalse(is_blocked('MD3ABC', _FakeDB({}), {'remote_access_allowed': False}))

    def test_defaults_and_manager_method(self):
        from UserDB import rights_manager
        db = _FakeDB({'MD1ABC': _entry(blocked=True)})
        with patch('UserDB.UserDBmain.USER_DB', db), patch.object(rights_manager, 'POPT_CFG') as cfg:
            cfg.global_rights = {'block_list': []}
            self.assertTrue(rights_manager.is_blocked('MD1ABC-9'))
            self.assertFalse(rights_manager.is_blocked('MD2ABC'))
        rm = _manager({'MD1ABC': _entry(blocked=True)}, glb={'block_list': ['MD5ABC']})
        self.assertTrue(rm.is_blocked('MD1ABC-1'))
        self.assertTrue(rm.is_blocked('MD5ABC-2'))
        self.assertFalse(rm.is_blocked('MD6ABC'))



class PrpAdminGrantTest(unittest.TestCase):
    """ L6 (DEV-Rechte BESTAND_RECHTE §3): every PRP-logged-in station got prp_admin, whatever its level
    (guest too), and every start wrote prp_admin into with_login of all levels. """

    def setUp(self):
        p = patch('UserDB.rights_manager.POPT_CFG')
        self.cfg = p.start()
        self.addCleanup(p.stop)
        self.cfg.right_level_tab = LEVELS

    def _prp_manager(self, entries, logged_in):
        rm = _manager(entries)
        rm._prp_root = SimpleNamespace(prp_auth=SimpleNamespace(is_authenticated=lambda call: logged_in))
        rm._send_denied_response = lambda msg: None
        return rm

    def test_guest_gets_no_prp_admin_after_login(self):
        rm = self._prp_manager({'MD1ABC': _entry(rights='guest')}, logged_in=True)
        self.assertFalse(rm.is_function_allowed('MD1ABC', 'prp_admin'))

    def test_custom_rights_without_prp_admin(self):
        rm = self._prp_manager({'MD1ABC': _entry(rights={'no_login': ['QUIT'], 'with_login': ['NODES'],
                                                         'cli_rights': 2})}, logged_in=True)
        self.assertFalse(rm.is_function_allowed('MD1ABC', 'prp_admin'))

    def test_level_with_prp_admin_needs_login(self):
        levels = dict(LEVELS, basic={'no_login': ['QUIT'], 'with_login': ['prp_admin']})
        self.cfg.right_level_tab = levels
        rm = self._prp_manager({'MD1ABC': _entry(rights='basic')}, logged_in=True)
        rm._predefined_levels = levels
        # N54 (stricter than L6): prp_admin only for the level 'admin', never through another level
        self.assertFalse(rm.is_function_allowed('MD1ABC', 'prp_admin'))
        levels = dict(LEVELS, admin={'no_login': ['QUIT'], 'with_login': ['prp_admin']})
        self.cfg.right_level_tab = levels
        rm = self._prp_manager({'MD1ABC': _entry(rights='admin')}, logged_in=True)
        rm._predefined_levels = levels
        self.assertTrue(rm.is_function_allowed('MD1ABC', 'prp_admin'))
        rm = self._prp_manager({'MD1ABC': _entry(rights='admin')}, logged_in=False)
        rm._predefined_levels = levels
        self.assertFalse(rm.is_function_allowed('MD1ABC', 'prp_admin'))

    def test_start_no_longer_grants_prp_admin_to_all_levels(self):
        from UserDB.rights_manager import PRPRightsManager
        levels = {'guest': {'no_login': ['QUIT'], 'with_login': ['prp_admin']},       # old auto-grant
                  'basic': {'no_login': ['QUIT'], 'with_login': ['prp_admin']},
                  'friends': {'no_login': ['QUIT'], 'with_login': ['NODES']}}
        self.cfg.right_level_tab = levels
        self.cfg.global_rights = {'default_level': 'basic'}
        rm = PRPRightsManager(SimpleNamespace(userDB=_FakeDB({'MD1ABC': _entry(rights='guest')})))
        # N54: the start changes no level (cfg_migrate step 4 removed the old auto-grant once) ...
        self.assertEqual(levels['guest']['with_login'], ['prp_admin'])
        self.assertEqual(levels['basic']['with_login'], ['prp_admin'])
        self.assertEqual(levels['friends']['with_login'], ['NODES'])         # nothing added
        # ... and a left-over prp_admin outside 'admin' grants nothing
        rm._prp_root = SimpleNamespace(prp_auth=SimpleNamespace(is_authenticated=lambda call: True))
        rm._send_denied_response = lambda msg: None
        self.assertFalse(rm.is_function_allowed('MD1ABC', 'prp_admin'))



class StoredRightsUnchangedTest(unittest.TestCase):
    """ L22: checks wrote into the stored custom rights (level commands, routing commands, marker), and the
    default level table shared the list object of the CLI constant. """

    def setUp(self):
        p = patch('UserDB.rights_manager.POPT_CFG')
        cfg = p.start()
        self.addCleanup(p.stop)
        cfg.right_level_tab = LEVELS

    def test_checks_leave_custom_rights_unchanged(self):
        import copy
        custom = {'no_login': ['NODES'], 'with_login': []}            # old dict without marker
        stored = copy.deepcopy(custom)
        rm = _manager({'MD1ABC': _entry(rights=stored)})
        rm._predefined_levels = LEVELS
        self.assertIn('NODES', rm.get_allowed_cli_commands('MD1ABC', 'NODE', True))
        rm.is_cli_right('MD1ABC', 'NODES', True)
        self.assertEqual(stored, custom)

    def test_custom_rights_still_merged_for_the_check(self):
        rm = _manager({'MD1ABC': _entry(rights={'no_login': ['NODES'], 'with_login': [], 'cli_rights': 2})})
        allowed = rm.get_allowed_cli_commands('MD1ABC', 'NODE', False)
        self.assertIn('NODES', allowed)
        self.assertIn('QUIT', allowed)                                   # from the fallback level guest

    def test_default_level_table_has_own_lists(self):
        from cfg.default_config import getNew_RightLevelTab
        from cli import cli_const
        tab = getNew_RightLevelTab()
        self.assertIsNot(tab['guest']['no_login'], cli_const.CLI_DEF_CMD_BASIC)
        before = list(cli_const.CLI_DEF_CMD_BASIC)
        tab['guest']['no_login'].append('MDTEST')
        self.assertEqual(cli_const.CLI_DEF_CMD_BASIC, before)

    def test_set_global_rights_copies_lists(self):
        from cfg.popt_config import POPT_CFG
        old = POPT_CFG.global_rights
        new = {'default_level': 'basic', 'block_list': ['MD1ABC']}
        try:
            POPT_CFG.set_global_rights(new)
            new['block_list'].append('MD2ABC')
            self.assertEqual(POPT_CFG.global_rights['block_list'], ['MD1ABC'])
        finally:
            POPT_CFG.set_global_rights(old)



class GuiRoleTest(unittest.TestCase):
    """ L20: gui_role had no own secret; a system web login could have used web_pw_hash of the BBS account
    and made a BBS user a sysop. A role now needs gui_pw_hash, is read from the base call, and blocked
    stations have none. Passwords invented, few iterations would not matter: the real hash is used. """
    GLB = {'block_list': []}

    def _db(self, **kw):
        db = _FakeDB({'MD1ABC': _entry(gui_role='', gui_pw_hash=None, gui_pw_set='', web_state='full',
                                       web_pw_hash=None, **kw)})
        db.save_data = lambda: None
        return db

    def test_role_needs_own_password(self):
        from UserDB.rights_manager import gui_role_of, set_gui_access
        db = self._db()
        db.db['MD1ABC'].gui_role = 'admin'
        self.assertEqual(gui_role_of('MD1ABC', db, self.GLB), '')            # role without own secret
        self.assertEqual(set_gui_access('MD1ABC', 'operator', 'gui-secret-1', db), '')
        self.assertEqual(gui_role_of('MD1ABC', db, self.GLB), 'operator')
        self.assertEqual(gui_role_of('MD1ABC-7', db, self.GLB), 'operator')    # base call
        db.db['MD1ABC'].blocked = True
        self.assertEqual(gui_role_of('MD1ABC', db, self.GLB), '')
        self.assertEqual(gui_role_of('MD1ABC', db, {'block_list': ['MD1ABC']}), '')

    def test_login_only_with_gui_password(self):
        from ax25.ax25_ports.telnet.telnet_auth import hash_password
        from UserDB.rights_manager import check_gui_login, set_gui_access
        db = self._db()
        db.db['MD1ABC'].web_pw_hash = hash_password('bbs-secret-1', 1000)   # BBS web account
        db.db['MD1ABC'].gui_role = 'admin'
        self.assertEqual(check_gui_login('MD1ABC', 'bbs-secret-1', db, self.GLB), '')
        set_gui_access('MD1ABC', 'admin', 'gui-secret-1', db)
        self.assertEqual(check_gui_login('MD1ABC', 'gui-secret-1', db, self.GLB), 'admin')
        self.assertEqual(check_gui_login('MD1ABC', 'bbs-secret-1', db, self.GLB), '')
        self.assertEqual(check_gui_login('MD9NEW', 'gui-secret-1', db, self.GLB), '')
        self.assertTrue(db.db['MD1ABC'].gui_pw_hash.startswith('pbkdf2_sha256$200000$'))

    def test_set_gui_access_checks(self):
        from UserDB.rights_manager import gui_role_of, set_gui_access
        db = self._db()
        self.assertEqual(set_gui_access('MD1ABC', 'root', 'gui-secret-1', db), 'gui_err_role')
        self.assertEqual(set_gui_access('MD1ABC', 'admin', 'short-pw', db), 'gui_pw_short')
        self.assertIsNone(db.db['MD1ABC'].gui_pw_hash)
        set_gui_access('MD1ABC', 'viewer', 'gui-secret-1', db)
        self.assertEqual(set_gui_access('MD1ABC', '', None, db), '')            # remove role and password
        self.assertEqual((db.db['MD1ABC'].gui_role, db.db['MD1ABC'].gui_pw_hash), ('', None))
        self.assertEqual(gui_role_of('MD1ABC', db, self.GLB), '')
        self.assertEqual(set_gui_access('MD9NEW', '', None, db), 'gui_err_call')


class DeniedResponseTest(unittest.TestCase):
    """ Cleanup B4: a failing denied notice is logged (throttled) instead of swallowed silently. """

    def _rm(self, prp_root):
        rm = PRPRightsManager.__new__(PRPRightsManager)
        rm._prp_root = prp_root
        return rm

    def _root(self, tx):
        states = SimpleNamespace(pending_states={'x': True}, own={'cli_esc': False})
        return SimpleNamespace(prp_state_manager=states, prp_tx=tx)

    def test_failing_notice_is_logged_throttled(self):
        def tx(*args, **kwargs):
            raise OSError('link down')
        rm = self._rm(self._root(tx))
        with patch('UserDB.rights_manager.PRP_OPT_STATE_UPDATE', 'x'), \
                patch('UserDB.rights_manager.log_throttled') as log:
            rm._send_denied_response('test')
        self.assertEqual(log.call_count, 1)
        self.assertEqual(log.call_args[0][2], ('rights_denied_notice', 'OSError'))
        self.assertFalse(rm._denied_recursion_guard)

    def test_sent_notice_logs_nothing_extra(self):
        sent = []
        rm = self._rm(self._root(lambda *a, **k: sent.append(a)))
        with patch('UserDB.rights_manager.PRP_OPT_STATE_UPDATE', 'x'), \
                patch('UserDB.rights_manager.log_throttled') as log:
            rm._send_denied_response('test')
        self.assertEqual(len(sent), 1)
        log.assert_not_called()

    def test_no_prp_root_does_nothing(self):
        with patch('UserDB.rights_manager.log_throttled') as log:
            self._rm(None)._send_denied_response('test')
        log.assert_not_called()



class UnknownRightTest(unittest.TestCase):
    """ Fehlerjagd R42: a right unknown to core/rights is refused - also through 'all' after the login and when a
    custom right names it (a typo in a handler must never open a door) """

    def test_unknown_right_refused_everywhere(self):
        typos = ['zz_typo_%d' % n for n in range(6)]
        custom = {'no_login': list(typos), 'with_login': ['all']}       # even named explicitly
        # 'extended' must be a level of the table (rights hunt R42: the table set here counts, it is no longer
        # replaced by the live config in the CLI checks)
        levels = dict(LEVELS, extended={'no_login': ['QUIT'], 'with_login': ['all']})
        for rights in ('admin', 'extended', custom):
            rm = _manager({'MD1ABC': _entry(rights=rights)}, levels=levels)
            for login in (False, True):
                typo = typos.pop()          # a new name each time: the warning is throttled per name
                with self.assertLogs(logger, 'WARNING') as logs:
                    self.assertFalse(rm.is_cli_right('MD1ABC', typo, login), (rights, login))
                self.assertIn('unknown right', logs.output[0])
            self.assertTrue(rm.is_cli_right('MD1ABC', 'routing_sysop', True), rights)      # known: as before
        rm = _manager({'MD1ABC': _entry(rights='admin')})
        for bad in ('', None, 3, 'ROUTING_SYSOP'):
            self.assertFalse(rm.is_cli_right('MD1ABC', bad, True), repr(bad))

    def test_every_right_the_code_asks_is_known(self):
        """ the function rights and every CLI command of the right lists stay known """
        from cli.cli_const import CLI_FUNCTION_RIGHTS, CLI_DEF_CMD_ALL
        rm = _manager({'MD1ABC': _entry(rights='admin')})
        for right in list(CLI_FUNCTION_RIGHTS) + list(CLI_DEF_CMD_ALL):
            self.assertTrue(rm._known_cli_right(right), right)

    def test_lookup_error_refuses(self):
        rm = _manager({'MD1ABC': _entry(rights='admin')})
        rm._core_base_registry = SimpleNamespace(known=lambda name: 1 / 0)
        self.assertFalse(rm.is_cli_right('MD1ABC', 'routing_sysop', True))


if __name__ == '__main__':
    unittest.main()
