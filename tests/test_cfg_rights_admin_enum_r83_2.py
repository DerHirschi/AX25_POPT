import cli  # noqa: F401  (import order: avoids circular imports)
"""
R83-2 D2 (KOORDINATION>CORE-370, live 02.01.): a stored level 'admin' with lists of its own - no 'all', as an old
rights editor save wrote it - never got the rights made later: a logged in admin was refused the user DB sync
('Function <userdb_sync> not allowed for your access level'). CLI rights versions 24/25 (cli_const) add to such
an 'admin' once: the function rights userdb_sync and udb_get (with login) and the commands versions 1-23 gave
'basic'/'extended' (without login). A list with 'all' gets nothing, nothing is removed, other levels (also own
ones) stay as they are; a WARNING and a config notice per level say what was added, a second start changes
nothing. Then the real rights check lets the logged in admin sync. Config in a temp data dir, calls MD<n>xxx.
"""
import unittest
from types import SimpleNamespace
from unittest import mock

from cli import cli_const
from cfg.popt_config import Main_CFG
from cfg_tmpdir import TmpDataDirMixin

OLD_FUNCTIONS = ['prp_admin', 'prp_log_dl', 'routing_sysop', 'security_sysop', 'mesh_console', 'file_sysop',
                 'station_text', 'bbs_hold_view', 'bbs_hold_release', 'bbs_hold_discard', 'sched_view', 'sched_admin',
                 'beacon_sysop']
V25 = [e for e in cli_const.CLI_RIGHTS_MIGRATION if e[0] == 25][0][2]


class AdminEnumTest(TmpDataDirMixin, unittest.TestCase):
    def stored(self, admin=True, own=None):
        """ a config as an older PoPT left it: versions 1-23 done, 'admin' enumerated (made before 24/25) """
        cfg = Main_CFG()
        tab = cfg.right_level_tab
        if admin:
            tab['admin'] = {'no_login': [c for c in cli_const.CLI_DEF_CMD_ALL if c not in V25],
                            'with_login': list(OLD_FUNCTIONS)}
        if own:
            tab['sysop_own'] = own
        cfg._config['cli_rights'] = 23
        cfg.save_MAIN_CFG_to_file()
        return cfg

    def start(self):
        notes = []
        with mock.patch('cfg.cfg_notices.add', lambda key, *a, **k: notes.append((key, a))):
            cfg = Main_CFG()
        return cfg, notes

    def test_enumerated_admin_gets_the_later_rights(self):
        self.stored()
        with self.assertLogs('PoPT', 'WARNING') as logs:
            cfg, notes = self.start()
        admin = cfg.right_level_tab['admin']
        self.assertEqual(admin['with_login'], OLD_FUNCTIONS + ['userdb_sync', 'udb_get'])     # order kept, added
        for cmd in V25:
            self.assertIn(cmd, admin['no_login'])
        self.assertEqual(cfg.get_CFG_by_key('cli_rights'), cli_const.CLI_RIGHTS_MIGRATION[-1][0])
        self.assertEqual([k for k, _a in notes], ['cfg_note_rights_added', 'cfg_note_rights_added'])
        self.assertEqual(notes[0][1], ('admin', 'userdb_sync, udb_get'))
        self.assertEqual(notes[1][1][0], 'admin')
        warn = [line for line in logs.output if "level 'admin' had a list of its own" in line]
        self.assertEqual(len(warn), 2, logs.output)

    def test_second_start_changes_nothing(self):
        self.stored()
        cfg, _notes = self.start()
        cfg.save_MAIN_CFG_to_file()
        before = {k: dict(v) for k, v in cfg.right_level_tab.items()}
        cfg, notes = self.start()
        self.assertEqual({k: dict(v) for k, v in cfg.right_level_tab.items()}, before)
        self.assertEqual(notes, [])

    def test_removed_later_stays_removed(self):
        self.stored()
        cfg, _notes = self.start()
        cfg.right_level_tab['admin']['with_login'].remove('udb_get')     # the sysop takes it away
        cfg.save_MAIN_CFG_to_file()
        cfg, _notes = self.start()
        self.assertNotIn('udb_get', cfg.right_level_tab['admin']['with_login'])

    def test_all_gets_nothing_and_other_levels_untouched(self):
        own = {'no_login': ['QUIT', 'HELP'], 'with_login': ['prp_admin']}
        cfg = self.stored(admin=False, own=own)
        before = {k: dict(v) for k, v in cfg.right_level_tab.items()}
        self.assertEqual(before['admin'], {'no_login': ['all'], 'with_login': ['all']})   # factory admin
        cfg, notes = self.start()
        self.assertEqual(cfg.right_level_tab['admin'], {'no_login': ['all'], 'with_login': ['all']})
        self.assertEqual(cfg.right_level_tab['sysop_own'], own)
        for level in ('basic', 'extended', 'guest', 'minimal', 'telnet_guest'):
            self.assertEqual(cfg.right_level_tab[level], before[level], level)
        self.assertEqual(notes, [])

    def test_fresh_config_admin_stays_all(self):
        cfg, notes = self.start()
        self.assertEqual(cfg.right_level_tab['admin'], {'no_login': ['all'], 'with_login': ['all']})
        self.assertEqual(cfg.get_CFG_by_key('cli_rights'), cli_const.CLI_RIGHTS_MIGRATION[-1][0])
        self.assertEqual(notes, [])

    def test_logged_in_admin_may_sync_after_the_migration(self):
        from UserDB.rights_manager import PRPRightsManager
        self.stored()
        levels = {'admin': {'no_login': list(cli_const.CLI_DEF_CMD_ALL), 'with_login': list(OLD_FUNCTIONS)}}
        cfg, _notes = self.start()
        entry = SimpleNamespace(rights='admin', blocked=False)
        db = SimpleNamespace(get_entry=lambda call, add_new=False, **_k: entry if call.startswith('MD2AAA') else None)
        for tab, want in ((levels, False), (cfg.right_level_tab, True)):
            root = SimpleNamespace(connection=None, prp_auth=SimpleNamespace(is_authenticated=lambda c: True))
            rm = PRPRightsManager(SimpleNamespace(userDB=db), prp_root=root)
            rm._predefined_levels = tab
            rm._global_rights = {'default_level': 'basic', 'remote_access_allowed': True}
            rm._send_denied_response = lambda m: None
            with mock.patch('UserDB.rights_manager.remote_control_locked', return_value=False):
                self.assertIs(rm.is_function_allowed('MD2AAA-2', 'userdb_sync'), want, tab is levels)
                self.assertIs(rm.is_function_allowed('MD2AAA-2', 'prp_admin'), True)


if __name__ == '__main__':
    unittest.main()
