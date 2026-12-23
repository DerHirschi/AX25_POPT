"""DEV-Rechte: Lücken-Audit R42 Teil 6 U-1 / U-3 (KOORDINATION>RECHTE-22), with the real 2.127.11 config
(tests/old_cfg/v2_127_11, example values only).

U-1: a node the sysop closed (default level 'guest' = the old quit/help table) was open for unknown stations
after the upgrade (NODE 4 -> 58 commands, BOX 4 -> 51). Now the default becomes 'minimal' and stays closed.
U-3: the N54 rights change is a notice in the monitor (cfg_notices), with the path of the report.
"""
import cli  # noqa: F401  (import order: avoids circular imports)
import os
import pickle
import shutil
import unittest
from types import SimpleNamespace
from unittest import mock

from cfg import cfg_notices
from cfg.constant import CLI_TYP_NODE, CLI_TYP_BOX
from cfg.popt_config import Main_CFG
from cfg_tmpdir import TmpDataDirMixin
from cli.cli_const import CLI_MINIMAL_CMDS, CLI_GUEST_CMDS
from UserDB.rights_manager import PRPRightsManager

OLD = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'old_cfg', 'v2_127_11')


class _NoEntry:
    def get_entry(self, call_str, add_new=True, with_ssid=False):
        return None


def _unknown_cmds(cfg, cli_type):
    rm = PRPRightsManager.__new__(PRPRightsManager)
    rm._prp_root = None
    rm._user_db = _NoEntry()
    rm._predefined_levels = cfg.right_level_tab
    rm._global_rights = cfg.global_rights
    with mock.patch('UserDB.rights_manager.POPT_CFG', cfg):
        return set(rm.get_allowed_cli_commands('MD9NEW', cli_type, False))


class ClosedNodeUpgradeTest(TmpDataDirMixin, unittest.TestCase):

    def _load(self, default_level):
        shutil.rmtree('data')
        shutil.copytree(OLD, 'data')
        path = os.path.join('data', 'popt_cfg.popt')
        with open(path, 'rb') as file:
            config = pickle.load(file)
        self.assertEqual(config['right_level_tab']['guest']['no_login'], ['QUIT', 'BYE', 'HELP', '?', 'Q'])
        config['glb_rights']['default_level'] = default_level
        with open(path, 'wb') as file:
            pickle.dump(config, file)
        with self.assertLogs('PoPT', level='INFO'):
            return Main_CFG()

    def test_closed_node_stays_closed(self):
        cfg = self._load('guest')
        self.assertEqual(cfg.global_rights['default_level'], 'minimal')
        for cli_type in (CLI_TYP_NODE, CLI_TYP_BOX):
            cmds = _unknown_cmds(cfg, cli_type)
            self.assertLessEqual(cmds, set(CLI_MINIMAL_CMDS), cli_type)        # quit/help (+ TIME/STAT)
            for cmd in ('CONNECT', 'MONITOR', 'MH', 'CONV', 'PORT', 'R', 'SP', 'LB'):
                self.assertNotIn(cmd, cmds, (cli_type, cmd))
        self.assertEqual(cfg.right_level_tab['guest']['no_login'], CLI_GUEST_CMDS)   # there to choose
        # order (KOORDINATION>RECHTE): step 4 sees the closed node first, then the CLI migration v15 (T1)
        # adds the TNN commands to 'guest' - they are there, the default stays 'minimal'
        self.assertGreaterEqual(cfg._config['cli_rights'], 15)
        for cmd in ('TIME', 'STAT', 'TALK', 'CQ', 'BEACON'):
            self.assertIn(cmd, cfg.right_level_tab['guest']['no_login'])
        self.assertEqual(cfg.right_level_tab['minimal']['no_login'], CLI_MINIMAL_CMDS)

    def test_cli_migration_first_would_hide_the_closed_node(self):
        """ counter check of the order: had v15 run first, the guest table would no longer be the old one and
        step 4 would keep 'guest' - so the step-4 check must come before the CLI migration """
        from cfg.cfg_migrate import _step_4_rights_n54
        config = {'glb_rights': {'default_level': 'guest'},
                  'right_level_tab': {'guest': {'no_login': ['QUIT', 'BYE', 'HELP', '?', 'Q', 'TIME'],
                                                'with_login': []}}}
        with self.assertLogs('PoPT', level='INFO'):
            _step_4_rights_n54(config)
        self.assertEqual(config['glb_rights']['default_level'], 'guest')

    def test_factory_default_opens_as_decided(self):
        """ counter check: the old factory default 'basic' becomes the new read-only 'guest' (N54) """
        cfg = self._load('basic')
        self.assertEqual(cfg.global_rights['default_level'], 'guest')
        self.assertIn('MH', _unknown_cmds(cfg, CLI_TYP_NODE))


class UpgradeNoticeTest(unittest.TestCase):
    def setUp(self):
        self.got = []
        cfg_notices.set_sink(lambda key, args: self.got.append((key, args)))
        self.addCleanup(cfg_notices.set_sink, None)

    def test_notice_with_levels_and_report(self):
        from UserDB.UserDBmain import UserDB
        UserDB._rights_notice({'old_default_level': 'basic'}, 'guest')
        self.assertEqual(len(self.got), 1)
        key, args = self.got[0]
        self.assertEqual((key, args[:2]), ('rights_note_n54_upgrade', ('basic', 'guest')))
        self.assertTrue(args[2].endswith('rights_n54_report.txt'))

    def test_closed_node_gets_its_own_notice(self):
        from UserDB.UserDBmain import UserDB
        UserDB._rights_notice({'old_default_level': 'guest'}, 'minimal')
        self.assertEqual([key for key, _args in self.got], ['rights_note_n54_upgrade', 'rights_note_n54_closed'])

    def test_texts_in_every_language(self):
        from cfg.string_tab_rights import STR_TABLE_RIGHTS
        for key, count in (('rights_note_n54_upgrade', 3), ('rights_note_n54_closed', 0)):
            texts = STR_TABLE_RIGHTS[key]
            self.assertEqual(len(texts), 11)
            self.assertTrue(all(text.count('{}') == count for text in texts), key)
            self.assertEqual(len(set(texts)), 11, key)          # all translated

    def test_a_broken_notice_does_not_stop_the_load(self):
        from UserDB.UserDBmain import UserDB
        with mock.patch('cfg.cfg_notices.add', side_effect=RuntimeError('x')):
            UserDB._rights_notice(SimpleNamespace(get=lambda *a: 'guest'), 'minimal')   # no exception


if __name__ == '__main__':
    unittest.main()
