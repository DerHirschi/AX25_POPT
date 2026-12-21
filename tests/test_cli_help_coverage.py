import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""
Every command a CLI frontend accepts has a help page in de and en with @short (KOORDINATION, R26).

test_cli_help_files checks the declared, visible commands of the CLI types; here also:
  * hidden commands (e.g. CONVERS, WEBCODE) - they are typed, so HELP <cmd> must work,
  * every entry of _command_set, not only the declared ones,
  * the converse CLI: its table maps to TNN commands, help in data/help/<lang>/converse/,
  * every frontend class: a new frontend must be added here or take no commands at all.
"""
import importlib
import inspect
import os
import pkgutil
import unittest

import cli.cli_frontends as frontends
from cli.cli_help.help_store import parse_help
from cli.cli_main.cliMain import DefaultCLI
from cli.cli_frontends.cliNONE import NoneCLI
from cli_fake import make_cli, CLI_TYPES

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HELP_DIR = os.path.join(ROOT, 'data', 'help')
LANGS = ('de', 'en')
# converse CLI (cliConv.ConverseCLI.init): table entry -> TNN command, page in data/help/<lang>/converse/
CONVERSE_KEYS = {'L': 'list', 'U': 'who', 'H': 'help', 'Q': 'quit'}
# frontends without commands: input never reaches the command table (own cli_exec)
NO_COMMAND_CLIS = ('NoneCLI', 'ConverseLinkCLI')
# subclasses that keep the command table of their parent (covered with it): station type CONV (PRIO 55)
SAME_TABLE_CLIS = ('ConverseStationCLI',)


def _page(*parts):
    path = os.path.join(HELP_DIR, *parts)
    if not os.path.isfile(path):
        return None
    with open(path, encoding='utf-8') as f:
        return parse_help(f.read(), path)


class TestEveryCommandHasHelp(unittest.TestCase):

    def test_all_commands_of_all_cli_types(self):
        for typ in CLI_TYPES:
            cli_obj, _sent = make_cli(typ, allowed=[])
            meta = cli_obj.cmd_meta
            for name in sorted(cli_obj._command_set):
                for lang in LANGS:
                    with self.subTest(cli=typ, cmd=name, lang=lang):
                        if name in meta:
                            page = _page(lang, meta[name].key + '.txt')
                            where = meta[name].key
                        else:
                            # only the converse CLI has undeclared entries (TNN commands)
                            self.assertEqual(typ, 'CONV', 'command without CliCmd: ' + name)
                            self.assertIn(name, CONVERSE_KEYS)
                            page = _page(lang, 'converse', CONVERSE_KEYS[name] + '.txt')
                            where = 'converse/' + CONVERSE_KEYS[name]
                        self.assertIsNotNone(page, '{}/{}.txt missing'.format(lang, where))
                        self.assertTrue(page.short, '{}/{}.txt: no @short'.format(lang, where))

    def test_every_frontend_is_covered(self):
        known = {cls.__name__ for cls, _cmds in CLI_TYPES.values()}
        found = set()
        for mod_info in pkgutil.iter_modules(frontends.__path__):
            mod = importlib.import_module('cli.cli_frontends.' + mod_info.name)
            for name, cls in inspect.getmembers(mod, inspect.isclass):
                if issubclass(cls, DefaultCLI) and cls is not DefaultCLI and cls.__module__ == mod.__name__:
                    found.add(name)
        self.assertEqual(found - known - set(NO_COMMAND_CLIS) - set(SAME_TABLE_CLIS), set(),
                         'new CLI frontend: add it to cli_fake.CLI_TYPES or NO_COMMAND_CLIS')

    def test_no_command_clis_never_run_commands(self):
        from cli.cli_frontends.cliConvLink import ConverseLinkCLI
        for cls in (NoneCLI, ConverseLinkCLI):
            with self.subTest(cli=cls.__name__):
                self.assertIsNot(cls.cli_exec, DefaultCLI.cli_exec)


if __name__ == '__main__':
    unittest.main()
