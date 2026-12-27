import cli  # noqa: F401  (import cycle, see AGENTS/wissen)
"""
The right tables agree (R72, Fehlersuche Rechte): a new function right needs all of them, else it is refused
(is_cli_right: unknown in core/rights), missing in the rights editor, or given through 'all' / a level by mistake.

    core/rights/registry.FUNCTION_RIGHTS   legacy name -> right (registered, explicit_only marks one call only)
    cli_const.CLI_FUNCTION_RIGHTS          editor texts of the function rights a level may give
    cli_const.CLI_EXPLICIT_RIGHTS          editor texts of the rights of one call only (never in a level)
    cli_const.CLI_SYSOP_ONLY_CMDS          command -> right that opens it without the SYS login ('' = none)

PRIO 110 (pacsat_tx, explicit_only) must land in FUNCTION_RIGHTS, the registry as explicit_only and
CLI_EXPLICIT_RIGHTS - this test is red until all three agree.
"""
import unittest

from cli.cli_const import CLI_EXPLICIT_RIGHTS, CLI_FUNCTION_RIGHTS, CLI_SYSOP_ONLY_CMDS
from core.rights.registry import FUNCTION_RIGHTS, default_registry

# PRP rights of the levels (prp.*): no CLI editor text in CLI_FUNCTION_RIGHTS, own boxes in the level editor
PRP_ITEMS = frozenset({'cli_esc', 'gui_rem_mon', 'cli_rem_mon', 'prp_admin'})


class TestRightTables(unittest.TestCase):
    def setUp(self):
        self.reg = default_registry()

    def test_every_function_right_has_one_editor_text(self):
        cli_items = set(FUNCTION_RIGHTS) - PRP_ITEMS
        self.assertEqual(sorted(cli_items - set(CLI_FUNCTION_RIGHTS) - set(CLI_EXPLICIT_RIGHTS)), [],
                         'registered, but no text in CLI_FUNCTION_RIGHTS / CLI_EXPLICIT_RIGHTS')
        self.assertEqual(sorted((set(CLI_FUNCTION_RIGHTS) | set(CLI_EXPLICIT_RIGHTS)) - set(FUNCTION_RIGHTS)), [],
                         'editor text without core/rights FUNCTION_RIGHTS: is_cli_right refuses it')
        self.assertEqual(sorted(set(CLI_FUNCTION_RIGHTS) & set(CLI_EXPLICIT_RIGHTS)), [],
                         'one right both for levels and for one call only')

    def test_registered(self):
        for item, name in FUNCTION_RIGHTS.items():
            with self.subTest(item):
                self.assertTrue(self.reg.known(name), name)

    def test_explicit_only_is_the_explicit_table(self):
        """ explicit_only in the registry <=> CLI_EXPLICIT_RIGHTS: else a level (or 'all') gives a right of one
        call only, or the editor hides a right a level may give """
        explicit = sorted(item for item, name in FUNCTION_RIGHTS.items() if self.reg.get(name).explicit_only)
        self.assertEqual(explicit, sorted(CLI_EXPLICIT_RIGHTS))

    def test_explicit_rights_need_the_login(self):
        for item in CLI_EXPLICIT_RIGHTS:
            with self.subTest(item):
                self.assertTrue(self.reg.get(FUNCTION_RIGHTS[item]).needs_login)

    def test_sysop_command_rights_are_level_rights(self):
        """ the right of a sysop command opens it without the SYS login: a function right of the levels, never
        an explicit one (that one goes into the handler, like GPIO) """
        for cmd, item in CLI_SYSOP_ONLY_CMDS.items():
            if item:
                with self.subTest(cmd):
                    self.assertIn(item, CLI_FUNCTION_RIGHTS)


if __name__ == '__main__':
    unittest.main()
