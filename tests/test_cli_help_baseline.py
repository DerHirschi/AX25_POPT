import cli  # noqa: F401
"""Golden test of the CLI command tables (DEV-CLI B0).

Freezes per CLI type: command names, order, priority short form, StringVARS flag and short help text
(English), the resolution of every prefix of every command (right 'all' and level 'basic' without
login) and the output of '?' / 'HELP'. The registry rework must not change names, abbreviations or
rights. A deliberate change (e.g. the new help output in B2, or a new command) is taken over with

    PYTHONPATH=. python3 tests/test_cli_help_baseline.py --write    (in a copy, see AGENTS/wissen)

and the diff of tests/cli_help_baseline.json is reviewed in the commit.
"""
import json
import os
import sys
import unittest

from cli_fake import CLI_TYPES, make_cli, resolve, allowed_basic

GOLDEN = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'cli_help_baseline.json')


def _prefixes(names):
    out = set()
    for name in names:
        for i in range(1, len(name) + 1):
            out.add(name[:i])
        out.add(name + 'X')                  # longer than the command: unknown
    return sorted(out)


def _text(out):
    return out.decode('UTF-8') if isinstance(out, bytes) else str(out)


def snapshot():
    snap = {}
    for typ in CLI_TYPES:
        sysop = typ == 'NODE'                 # TNLOG: only with sysop
        c, _ = make_cli(typ, sysop=sysop)
        table = [[name, v[0], bool(v[3]), _text(v[2])] for name, v in c.command_set.items()]
        help_out = _text(c._help_cmds.cmd_help()) if hasattr(c, '_help_cmds') else ''
        shelp_out = _text(c._help_cmds.cmd_shelp()) if hasattr(c, '_help_cmds') else ''
        allowed = c.get_allowed_cmds()
        names = list(c.command_set)
        full = {p: resolve(c, p) for p in _prefixes(names)}
        cb, _ = make_cli(typ, allowed=allowed_basic(typ))
        basic = {p: resolve(cb, p) for p in _prefixes(names)}
        snap[typ] = {
            'table': table,
            'allowed_full': allowed,
            'resolve_full': full,
            'resolve_basic': basic,
            'help': help_out,
            'shelp': shelp_out,
        }
    return snap


class TestCliBaseline(unittest.TestCase):
    maxDiff = None

    @classmethod
    def setUpClass(cls):
        with open(GOLDEN, encoding='utf-8') as f:
            cls.golden = json.load(f)
        cls.now = snapshot()

    def _cmp(self, key):
        for typ in CLI_TYPES:
            with self.subTest(cli=typ):
                self.assertEqual(self.now[typ][key], self.golden[typ][key])

    def test_command_tables(self):
        """Names, order, short form, StringVARS flag, short text."""
        self._cmp('table')

    def test_allowed_commands(self):
        self._cmp('allowed_full')

    def test_abbreviations_full_rights(self):
        self._cmp('resolve_full')

    def test_abbreviations_level_basic(self):
        self._cmp('resolve_basic')

    def test_help_output(self):
        self._cmp('help')

    def test_short_help_output(self):
        self._cmp('shelp')

    def test_known_tnn_abbreviations(self):
        """Spot check independent of the golden file (TNN habits)."""
        node = self.now['NODE']['resolve_full']
        for text, cmd in (('C', 'CONNECT'), ('N', 'NODES'), ('NA', 'NAME'), ('R', 'ROUTES'), ('L', 'LINKS'),
                          ('PA', 'PARMS'), ('PAT', 'PATH'), ('P', 'PORT'), ('Q', 'QUIT'), ('H', 'HELP'),
                          ('?', '?'), ('T', 'TALK'), ('TN', 'TNLOG'), ('S', 'STAT'), ('MH', 'MH')):
            self.assertEqual(node[text], cmd, text)


if __name__ == '__main__':
    if '--write' in sys.argv:
        with open(GOLDEN, 'w', encoding='utf-8') as f:
            json.dump(snapshot(), f, ensure_ascii=False, indent=1, sort_keys=True)
            f.write('\n')
        print(f'written: {GOLDEN}')
    else:
        unittest.main()
