"""DEV-Rechte R2a (user decision N54): config migration step 4 (cfg/cfg_migrate.py).

Plain dicts, no files (backup=False).
"""
import copy
import unittest

from cfg import cfg_migrate
from cfg.cfg_migrate import CFG_SCHEMA, SCHEMA_KEY, migrate_main_cfg, N54_USERDB_TASK
from cfg.default_config import getNew_RightLevelTab, getNew_globalRights
from cli.cli_const import CLI_GUEST_CMDS, CLI_DEF_CMD_ALL, CLI_TELNET_GUEST_CMDS, CLI_MINIMAL_CMDS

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
        self.assertEqual(cfg[SCHEMA_KEY], CFG_SCHEMA)       # step 4 and every later step ran
        glb, levels = cfg['glb_rights'], cfg['right_level_tab']
        self.assertEqual(glb['default_level'], 'guest')
        self.assertEqual(glb['block_list'], ['MD9BAD'])
        self.assertEqual(levels['guest']['no_login'], CLI_GUEST_CMDS)
        # the factory list, not the old guest list: 'Q' was no command (only QUIT, R42 gap audit)
        self.assertEqual(levels['minimal'], {'no_login': [c for c in OLD_GUEST if c != 'Q'] + ['TIME', 'STAT'],
                                             'with_login': []})
        self.assertEqual(levels['minimal']['no_login'], CLI_MINIMAL_CMDS)
        self.assertEqual(levels['telnet_guest'], {'no_login': CLI_TELNET_GUEST_CMDS, 'with_login': []})
        for name in ('guest', 'basic', 'extended', 'friends'):
            self.assertNotIn('prp_admin', levels[name]['with_login'], name)
        self.assertIn('prp_admin', levels['admin']['with_login'])
        self.assertEqual(levels['admin']['no_login'], ['all'])      # 'all' without login: rights_manager
        self.assertEqual(levels['basic']['with_login'], ['gui_rem_mon', 'SEC'])
        self.assertEqual(glb[N54_USERDB_TASK], dict(freeze_level='basic', guest_to_minimal=True,
                                                    prp_users_keep_admin=True, old_default_level='basic'))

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

    def test_closed_node_stays_closed(self):
        """ U-1 (Lücken-Audit R42 Teil 6): default 'guest' with the old guest table (only quit/help) - unknown
        stations get 'minimal', not the new bigger 'guest' table; known stations keep the old guest commands """
        cfg = old_config(default_level='guest')
        with self.assertLogs(cfg_migrate.logger, 'WARNING') as logs:
            cfg = migrate(cfg)
        self.assertTrue(any('stays closed' in line for line in logs.output))
        glb = cfg['glb_rights']
        self.assertEqual(glb['default_level'], 'minimal')
        self.assertEqual(glb[N54_USERDB_TASK], dict(freeze_level='minimal', guest_to_minimal=True,
                                                    prp_users_keep_admin=True, old_default_level='guest'))
        self.assertEqual(cfg['right_level_tab']['guest']['no_login'], CLI_GUEST_CMDS)    # there to choose
        again = copy.deepcopy(cfg)                                                       # idempotent
        cfg_migrate._step_4_rights_n54(again)
        self.assertEqual(again['glb_rights']['default_level'], 'minimal')
        self.assertEqual(again['right_level_tab'], cfg['right_level_tab'])

    def test_closed_node_without_rights_table(self):
        """ U-1: default 'guest' but no table stored - the old factory guest (quit/help) was in force """
        cfg = migrate({SCHEMA_KEY: 3, 'glb_rights': {'default_level': 'guest'}})
        self.assertEqual(cfg['glb_rights']['default_level'], 'minimal')
        self.assertTrue(cfg['glb_rights'][N54_USERDB_TASK]['guest_to_minimal'])

    def test_guest_changed_by_sysop_and_default_guest_stays(self):
        """ the sysop's own guest table is kept, so is the default: what he set is what unknown stations get """
        cfg = old_config(default_level='guest')
        cfg['right_level_tab']['guest']['no_login'] = ['QUIT', 'MH']
        cfg = migrate(cfg)
        self.assertEqual(cfg['glb_rights']['default_level'], 'guest')
        self.assertEqual(cfg['right_level_tab']['guest']['no_login'], ['QUIT', 'MH'])

    def test_file_without_rights_settings(self):
        cfg = migrate({SCHEMA_KEY: 3})
        self.assertEqual(cfg['glb_rights']['default_level'], 'guest')
        self.assertEqual(cfg['glb_rights'][N54_USERDB_TASK]['freeze_level'], 'basic')

    def test_new_config_gets_no_task(self):
        cfg = migrate({'glb_rights': getNew_globalRights(), 'right_level_tab': getNew_RightLevelTab()})
        self.assertNotIn(N54_USERDB_TASK, cfg['glb_rights'])
        self.assertEqual(cfg['right_level_tab'], getNew_RightLevelTab())


if __name__ == '__main__':
    unittest.main()
