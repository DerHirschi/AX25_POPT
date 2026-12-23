import cli  # noqa: F401  (import order: avoids circular imports)
"""
DEV-CLI CLI-29 (released KOORDINATION>CONFIG-19): new CLI commands reach the stored right
levels 'basic' and 'extended' once per version of cli.cli_const.CLI_RIGHTS_MIGRATION.
Commands are made up (XNEW1, XNEW2), so the test does not depend on the real table.
"""
import unittest
from unittest.mock import patch

from cli import cli_const
from cfg.popt_config import Main_CFG
from cfg.cfg_transfer import RUNTIME_KEYS
from cfg_tmpdir import TmpDataDirMixin

TABLE_1 = ((1, 'no_login', ['XNEW1']),)
TABLE_2 = TABLE_1 + ((2, 'no_login', ['XNEW2']),)


def table(entries):
    return patch.object(cli_const, 'CLI_RIGHTS_MIGRATION', entries, create=True)


class CliRightsMigrationTest(TmpDataDirMixin, unittest.TestCase):
    def load(self, entries):
        with table(entries):
            return Main_CFG()

    def no_login(self, cfg, level):
        return cfg.right_level_tab[level]['no_login']

    def test_new_commands_added_once_with_info_line(self):
        with self.assertLogs('PoPT', 'INFO') as logs:
            cfg = self.load(TABLE_1)
        for level in ('basic', 'extended'):
            self.assertIn('XNEW1', self.no_login(cfg, level))
        self.assertNotIn('XNEW1', self.no_login(cfg, 'guest'))
        self.assertEqual(cfg.get_CFG_by_key('cli_rights'), 1)
        self.assertTrue(any('CLI rights v1: XNEW1' in line for line in logs.output))

    def test_removed_command_stays_removed(self):
        cfg = self.load(TABLE_1)
        for level in ('basic', 'extended'):
            self.no_login(cfg, level).remove('XNEW1')       # the sysop takes it away
        cfg.save_MAIN_CFG_to_file()
        cfg = self.load(TABLE_2)                             # next start, newer table
        for level in ('basic', 'extended'):
            self.assertNotIn('XNEW1', self.no_login(cfg, level))
            self.assertIn('XNEW2', self.no_login(cfg, level))
        self.assertEqual(cfg.get_CFG_by_key('cli_rights'), 2)

    def test_no_duplicates_and_order_kept(self):
        cfg = self.load(TABLE_2)
        cfg.save_MAIN_CFG_to_file()
        before = list(self.no_login(cfg, 'basic'))
        cfg = self.load(TABLE_2 + ((3, 'no_login', ['XNEW1', '?']),))   # already there
        self.assertEqual(self.no_login(cfg, 'basic'), before)

    def test_levels_element_guest_only(self):
        # T1 (CLI>CONFIG-13): a 4th element names the levels; basic/extended stay untouched
        cfg = self.load(((1, 'no_login', ['XNEW3'], ('guest',)),))
        self.assertIn('XNEW3', self.no_login(cfg, 'guest'))
        for level in ('basic', 'extended'):
            self.assertNotIn('XNEW3', self.no_login(cfg, level))
        self.assertEqual(cfg.get_CFG_by_key('cli_rights'), 1)

    def test_levels_element_missing_level_not_created(self):
        cfg = self.load(((1, 'no_login', ['XNEW3'], ('nolevel', 'guest')),))
        self.assertNotIn('nolevel', cfg.right_level_tab)
        self.assertIn('XNEW3', self.no_login(cfg, 'guest'))

    def test_levels_element_invalid_warns_and_counts_done(self):
        for levels in ('guest', (), (1,)):
            with self.subTest(levels=levels):
                with self.assertLogs('PoPT', 'WARNING'):
                    cfg = self.load(((1, 'no_login', ['XNEW3'], levels),))
                self.assertEqual(cfg.get_CFG_by_key('cli_rights'), 1)
                self.assertNotIn('XNEW3', self.no_login(cfg, 'guest'))

    def test_without_table_nothing_changes(self):
        cfg = self.load(())
        self.assertEqual(cfg.get_CFG_by_key('cli_rights'), 0)

    def test_invalid_entry_is_skipped(self):
        with self.assertLogs('PoPT', 'WARNING'):
            cfg = self.load(((1, 'wrong_key', ['XNEW1']), (2, 'no_login', 'XNEW2')))
        self.assertNotIn('XNEW1', self.no_login(cfg, 'basic'))
        self.assertNotIn('XNEW2', self.no_login(cfg, 'basic'))
        self.assertEqual(cfg.get_CFG_by_key('cli_rights'), 2)

    def test_routing_and_security_migrations_unchanged(self):
        cfg = self.load(TABLE_1)
        self.assertGreaterEqual(cfg.get_routing_cfg().get('cli_rights', 0), 2)
        self.assertGreaterEqual(cfg.get_security_cfg().get('cli_rights', 0), 1)

    def test_state_key_is_not_exported(self):
        self.assertIn('cli_rights', RUNTIME_KEYS)


if __name__ == '__main__':
    unittest.main()
