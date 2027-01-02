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

# entries for the default levels basic/extended (a 4th element names other levels, e.g. guest: Audit T1)
NEW = [c for e in cli_const.CLI_RIGHTS_MIGRATION if len(e) == 3 for c in e[2]]
GUEST = [c for e in cli_const.CLI_RIGHTS_MIGRATION if len(e) > 3 and 'guest' in e[3] for c in e[2]]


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

    def test_old_guest_level_gets_the_tnn_commands(self):
        """ Audit T1: an installation from before gets TIME/STAT/TALK/CQ/BEACON for the level guest once;
            basic and extended are not touched by that entry, a guest level the sysop trimmed stays trimmed """
        self.assertEqual(sorted(GUEST), ['ABLN', 'ANSI', 'BEACON', 'CQ', 'LT', 'MAP', 'PARAMETER', 'STAT', 'TALK',
                                         'TIME'])   # ABLN: N128 v20, MAP: P159 v22, LT: P163 v23, ANSI: R83-2 D5 v27
        cfg = Main_CFG()
        for cmd in GUEST:
            if cmd in self.no_login(cfg, 'guest'):
                self.no_login(cfg, 'guest').remove(cmd)
        cfg._config['cli_rights'] = 14
        cfg.save_MAIN_CFG_to_file()
        cfg = Main_CFG()
        for cmd in GUEST:
            self.assertIn(cmd, self.no_login(cfg, 'guest'), cmd)
        self.assertEqual(cfg.get_CFG_by_key('cli_rights'), len(cli_const.CLI_RIGHTS_MIGRATION))
        self.no_login(cfg, 'guest').remove('CQ')             # the sysop takes CQ away again
        cfg.save_MAIN_CFG_to_file()
        self.assertNotIn('CQ', self.no_login(Main_CFG(), 'guest'))     # counter-check: stays removed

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
