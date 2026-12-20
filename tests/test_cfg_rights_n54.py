"""DEV-Rechte R2a (user decision N54): config migration step 4 (cfg/cfg_migrate.py).

Plain dicts, no files (backup=False).
"""
import copy
import unittest
from unittest import mock

from cfg import cfg_migrate
from cfg.cfg_migrate import SCHEMA_KEY, migrate_main_cfg, N54_USERDB_TASK
from cfg.default_config import getNew_RightLevelTab, getNew_globalRights
from cli.cli_const import CLI_GUEST_CMDS, CLI_DEF_CMD_ALL

OLD_GUEST = ['QUIT', 'BYE', 'HELP', '?', 'Q']


def old_config(default_level='basic'):
    """ main config of PoPT before N54 (schema 3, prp_admin in every level, old guest) """
    levels = {
        'guest': {'no_login': list(OLD_GUEST), 'with_login': ['prp_admin']},
        'basic': {'no_login': ['cli_esc'] + list(CLI_DEF_CMD_ALL), 'with_login': ['gui_rem_mon', 'prp_admin', 'SEC']},
        'extended': {'no_login': ['gui_rem_mon'] + list(CLI_DEF_CMD_ALL), 'with_login': ['all', 'prp_admin']},
        'admin': {'no_login': ['all'], 'with_login': ['all', 'prp_admin']},
        'friends': {'no_login': ['MH'], 'with_login': ['prp_admin']},
    }
    glb = {'default_level': default_level, 'remote_access_allowed': True, 'block_list': ['MD9BAD']}
    return {SCHEMA_KEY: 3, 'glb_rights': glb, 'right_level_tab': levels}


def migrate(config):
    migrate_main_cfg(config, backup=False)
    return config


class Step4Test(unittest.TestCase):

    def test_old_config_with_factory_default(self):
        cfg = migrate(old_config())
        self.assertEqual(cfg[SCHEMA_KEY], 4)
        glb, levels = cfg['glb_rights'], cfg['right_level_tab']
        self.assertEqual(glb['default_level'], 'guest')
        self.assertEqual(glb['block_list'], ['MD9BAD'])
        self.assertEqual(levels['guest']['no_login'], CLI_GUEST_CMDS)
        self.assertEqual(levels['minimal'], {'no_login': OLD_GUEST, 'with_login': []})
        for name in ('guest', 'basic', 'extended', 'friends'):
            self.assertNotIn('prp_admin', levels[name]['with_login'], name)
        self.assertIn('prp_admin', levels['admin']['with_login'])
        self.assertEqual(levels['admin']['no_login'], ['all'])      # 'all' without login: rights_manager
        self.assertEqual(levels['basic']['with_login'], ['gui_rem_mon', 'SEC'])
        self.assertEqual(glb[N54_USERDB_TASK], dict(freeze_level='basic', guest_to_minimal=True,
                                                    prp_users_keep_admin=True))

    def test_idempotent(self):
        cfg = migrate(old_config())
        again = copy.deepcopy(cfg)
        again[SCHEMA_KEY] = 3                   # downgrade + upgrade runs the step again
        cfg_migrate._step_4_rights_n54(again)
        self.assertEqual(again['right_level_tab'], cfg['right_level_tab'])
        self.assertEqual(again['glb_rights']['default_level'], 'guest')

    def test_guest_changed_by_sysop_is_kept(self):
        cfg = old_config()
        cfg['right_level_tab']['guest']['no_login'] = ['QUIT', 'MH']
        cfg = migrate(cfg)
        self.assertEqual(cfg['right_level_tab']['guest']['no_login'], ['QUIT', 'MH'])
        task = cfg['glb_rights'][N54_USERDB_TASK]
        self.assertEqual(task['freeze_level'], 'basic')
        self.assertFalse(task['guest_to_minimal'])

    def test_default_chosen_by_sysop_is_kept(self):
        cfg = migrate(old_config(default_level='friends'))
        self.assertEqual(cfg['glb_rights']['default_level'], 'friends')
        self.assertEqual(cfg['glb_rights'][N54_USERDB_TASK]['freeze_level'], '')

    def test_default_guest_keeps_the_old_guest_commands_for_known_stations(self):
        cfg = migrate(old_config(default_level='guest'))
        self.assertEqual(cfg['glb_rights']['default_level'], 'guest')
        self.assertEqual(cfg['glb_rights'][N54_USERDB_TASK]['freeze_level'], 'minimal')

    def test_file_without_rights_settings(self):
        cfg = migrate({SCHEMA_KEY: 3})
        self.assertEqual(cfg['glb_rights']['default_level'], 'guest')
        self.assertEqual(cfg['glb_rights'][N54_USERDB_TASK]['freeze_level'], 'basic')

    def test_new_config_gets_no_task(self):
        cfg = migrate({'glb_rights': getNew_globalRights(), 'right_level_tab': getNew_RightLevelTab()})
        self.assertNotIn(N54_USERDB_TASK, cfg['glb_rights'])
        self.assertEqual(cfg['right_level_tab'], getNew_RightLevelTab())

    def test_switch_r2a_1(self):
        with mock.patch.object(cfg_migrate, 'N54_PRP_USERS_KEEP_ADMIN', False):
            cfg = migrate(old_config())
        self.assertFalse(cfg['glb_rights'][N54_USERDB_TASK]['prp_users_keep_admin'])


if __name__ == '__main__':
    unittest.main()
