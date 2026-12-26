import cli  # noqa: F401
"""RC bug hunt rights (KOORDINATION 26.12., DEV-Rechte): every CLI command of every frontend against the factory
right levels and against HELP.

- A command with access=ACCESS_SYSOP (SYS login or a sysop right) is in no factory level except 'admin'.
- Per frontend (NODE, BOX, MCAST, SYSOP) and factory level (minimal, telnet_guest, guest, basic, extended) HELP, HELP ALL
  and ? show exactly what the dispatcher runs (R66 ratchet, there only for guest/basic/sysop).
"""
import gc
import unittest

import test_cli_help_rights_r66 as H
from cli_fake import make_cli, allowed_full
from cli.cli_help.registry import CliCmd, ACCESS_SYSOP
from cfg.default_config import getNew_RightLevelTab

LEVELS = ('minimal', 'telnet_guest', 'guest', 'basic', 'extended')


def _metas() -> dict:
    for typ in H.FRONTENDS:
        make_cli(typ)
    return {o.name: o for o in gc.get_objects() if isinstance(o, CliCmd)}


class TestFactoryLevels(unittest.TestCase):
    def test_sysop_commands_in_no_level(self):
        sysop = {n for n, m in _metas().items() if m.access == ACCESS_SYSOP}
        self.assertIn('TNLOG', sysop)                       # counter-check: the scan finds them
        tab = getNew_RightLevelTab()
        for level in LEVELS:
            with self.subTest(level=level):
                self.assertEqual(sorted(sysop & set(tab[level]['no_login'])), [])

    def test_help_is_the_dispatcher_per_level(self):
        tab = getNew_RightLevelTab()
        for typ in H.FRONTENDS:
            for level in LEVELS:
                lst = set(tab[level]['no_login'])
                c, _ = make_cli(typ, allowed=[x for x in allowed_full(typ) if x in lst])
                run = {n for n in c.command_set if H.resolve(c, n) == n} - H.HIDDEN[typ]
                with self.subTest(cli=typ, level=level):
                    self.assertEqual(H.help_all_names(c), run)
                    self.assertEqual(H.shelp_names(c), run)
                    self.assertEqual(H.help_short_names(c), run)


if __name__ == '__main__':
    unittest.main()
