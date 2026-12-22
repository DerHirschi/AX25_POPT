import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""
COMP (DEV-FileTransfer cli_cmd_comp.py) is registered in the CLI (DEV-CLI): module in CLI_MODULES, the right
COMP in the default lists of NODE, SYSOP and BOX (levels basic/extended), not in MCAST, and migration v11
gives it to stored right levels without login (like FS in v5).
"""
import unittest

from cli import cli_const
from cli.cli_commands.cli_cmd_comp import CliCmdComp
from cli.cli_main import cliMain


class TestCompRegistered(unittest.TestCase):
    def test_module_in_the_cli(self):
        self.assertIn(('_comp_cmds', CliCmdComp, 'CLI_CMDS'), cliMain.DefaultCLI.CLI_MODULES)

    def test_default_lists(self):
        for name in ('CLI_DEF_CMD_NODE', 'CLI_DEF_CMD_SYSOP', 'CLI_DEF_CMD_BOX'):
            self.assertIn('COMP', getattr(cli_const, name), name)
        self.assertNotIn('COMP', cli_const.CLI_DEF_CMD_MCAST)

    def test_migration_v11(self):
        self.assertIn((11, 'no_login', ['COMP']), list(cli_const.CLI_RIGHTS_MIGRATION))

    def test_resolves_with_four_letters(self):
        from cli_fake import make_cli
        c, _sent = make_cli('NODE')
        self.assertEqual(c.resolve('COMP', ['COMP', 'CONNECT', 'CONV']), ['COMP'])
        self.assertEqual(c.resolve('COM', ['COMP', 'CONNECT', 'CONV']), ['COMP'])
        self.assertNotIn('COMP', c.resolve('CO', ['CONNECT', 'CONV']))


if __name__ == '__main__':
    unittest.main()
