"""
Ratchet over the rights class of every CLI command (R72, Fehlersuche Rechte: a structure test that turns a new
command without a rights decision red). A name put into a CLI_DEF_CMD_* table lands in CLI_DEF_CMD_ALL and so in
the level 'basic' without login; this test makes that choice a reviewed one. Classes and the rule who may
regenerate the snapshot: tests/rights_cli_inventory_lib.py.
"""
import os
import sys
import unittest

import cli  # noqa: F401  (import cycle, see AGENTS/wissen)
import rights_cli_inventory_lib as lib
from cli.cli_const import CLI_SYSOP_ONLY_CMDS
from cli_fake import CLI_TYPES, allowed_basic, make_cli
from rights_cli_inventory import INVENTORY

HOW = (' - do NOT regenerate the snapshot to make this green: ask DEV-Security / DEV-Rechte which level may run'
       ' the command (CLI_SYSOP_ONLY_CMDS, CLI_GUEST_CMDS ...); only after their post (its id in the commit message)'
       ' regenerate tests/rights_cli_inventory.py')


class TestCliInventory(unittest.TestCase):
    def setUp(self):
        self.cur = lib.current()

    def test_no_new_command(self):
        self.assertEqual(sorted(set(self.cur) - set(INVENTORY)), [], 'new CLI commands' + HOW)

    def test_no_command_gone(self):
        self.assertEqual(sorted(set(INVENTORY) - set(self.cur)), [], 'CLI commands gone' + HOW)

    def test_no_class_changed(self):
        changed = {n: (INVENTORY[n], self.cur[n]) for n in INVENTORY if n in self.cur and INVENTORY[n] != self.cur[n]}
        self.assertEqual(changed, {}, 'CLI commands with another class (snapshot, now)' + HOW)

    def test_file_is_the_generator_output(self):
        path = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'rights_cli_inventory.py')
        with open(path, encoding='utf-8') as f:
            self.assertEqual(f.read(), lib.render(INVENTORY), 'edited by hand?' + HOW)

    def test_every_command_of_a_frontend_is_classified(self):
        for typ, cmds in lib.command_sets().items():
            with self.subTest(typ):
                self.assertEqual(sorted(cmds - set(self.cur)), [])

    def test_sysop_commands_never_reach_the_level_basic(self):
        """ the real filter (DefaultCLI.get_allowed_cmds): a sysop:* or sec command does not come with the level
        'basic' without login (other gates may still drop a basic one, e.g. SHOUT at the node) """
        for typ in CLI_TYPES:
            with self.subTest(typ):
                c, _sent = make_cli(typ, allowed=allowed_basic(typ) + list(CLI_SYSOP_ONLY_CMDS))
                got = set(c.get_allowed_cmds())
                for name in lib.command_sets()[typ]:
                    way = self.cur[name].split(' ')[0]
                    if way.startswith(('sysop:', 'sec', 'none')):
                        self.assertNotIn(name, got, (typ, name, way))
                self.assertEqual(bool(got), bool(CLI_TYPES[typ][1]))     # CONV: no table, reads lines itself

    def test_known_sysop_commands(self):
        for name in ('GPIO', 'FT', 'EXTPROC', 'WEBUSER', 'RULE', 'DEBUG', 'DUMP', 'AUDIT'):
            with self.subTest(name):
                self.assertTrue(INVENTORY[name].startswith('sysop:'), INVENTORY[name])
        self.assertTrue(INVENTORY['SEC'].startswith('sec'))


if __name__ == '__main__':
    sys.exit(unittest.main())
