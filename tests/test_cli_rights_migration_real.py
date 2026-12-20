import cli  # noqa: F401  (import order: avoids circular imports)
"""
The real CLI_RIGHTS_MIGRATION table (cli/cli_const.py) with the config migration of DEV-Config:
an installation from before ALIAS/UDB gets them once in 'basic' and 'extended'; a command the
sysop removes afterwards stays removed (KOORDINATION>CLI-30).
"""
import unittest

from cli import cli_const
from cfg.popt_config import Main_CFG
from cfg_tmpdir import TmpDataDirMixin

NEW = [c for _v, _k, cmds in cli_const.CLI_RIGHTS_MIGRATION for c in cmds]


class RealRightsMigrationTest(TmpDataDirMixin, unittest.TestCase):
    def no_login(self, cfg, level):
        return cfg.right_level_tab[level]['no_login']

    def old_installation(self):
        """ Stored config as before the table: without the new commands, nothing applied. """
        cfg = Main_CFG()
        for level in ('basic', 'extended'):
            for cmd in NEW:
                if cmd in self.no_login(cfg, level):
                    self.no_login(cfg, level).remove(cmd)
        cfg._config['cli_rights'] = 0
        cfg.save_MAIN_CFG_to_file()

    def test_old_installation_gets_new_commands_once(self):
        self.old_installation()
        cfg = Main_CFG()
        for level in ('basic', 'extended'):
            for cmd in NEW:
                self.assertIn(cmd, self.no_login(cfg, level), (level, cmd))
        self.assertEqual(cfg.get_CFG_by_key('cli_rights'), len(cli_const.CLI_RIGHTS_MIGRATION))

    def test_removed_by_sysop_stays_removed(self):
        self.old_installation()
        cfg = Main_CFG()
        self.no_login(cfg, 'basic').remove('ALIAS')          # the sysop takes ALIAS away
        cfg.save_MAIN_CFG_to_file()
        cfg = Main_CFG()
        self.assertNotIn('ALIAS', self.no_login(cfg, 'basic'))
        self.assertIn('ALIAS', self.no_login(cfg, 'extended'))


if __name__ == '__main__':
    unittest.main()
