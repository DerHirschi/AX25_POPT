import cli  # noqa: F401
"""R66 (KOORDINATION 26.12., DEV-Rechte): the help shows only what the station may use.

One source for help and execution: DefaultCLI.get_allowed_cmds() (cli/cli_main/cliMain.py) feeds both the
dispatcher (_find_cmd) and the help module (cli/cli_commands/cli_cmd_help.py: HELP, ?, HELP <cmd>). The
converse has its own table: converse/commands.py checks (sysop only, user.sysop) for the execution and
cli/converse_help.py for /help, with the same two values.

Roles: guest (level 'guest', no login), user (level 'basic', no login), sysop (SYS login, everything).
Ratchet: per frontend and role the names in HELP (short), HELP ALL and in ? are exactly the commands the dispatcher runs,
minus HIDDEN (aliases and commands without a table text, never listed). A new hidden command must be named
here on purpose.
"""
import re
import unittest

from cli_fake import make_cli, allowed_full, resolve
from cli.cli_const import CLI_GUEST_CMDS, CLI_DEF_CMD_ALL, CLI_SYSOP_ONLY_CMDS

FRONTENDS = ('NODE', 'BOX', 'MCAST', 'SYSOP')
ROLES = ('guest', 'user', 'sysop')
_ALIASES = {'BIRTHDAY', 'CITY', 'GEB', 'LOCATOR', 'PERSONAL', 'SI', 'TEL'}
HIDDEN = {
    'NODE':  _ALIASES | {'CONVERS', 'PARAMETER'},
    'BOX':   _ALIASES | {'CONVERS', 'WEBCODE'},
    'MCAST': _ALIASES,
    'SYSOP': _ALIASES | {'CONVERS'},
}
UNKNOWN = 'QQXZQ'


def _txt(out) -> str:
    return out.decode('UTF-8', 'replace') if isinstance(out, bytes) else str(out)


def make(typ, role):
    full = allowed_full(typ)
    allowed = {'guest': [c for c in full if c in CLI_GUEST_CMDS],
               'user': [c for c in full if c in CLI_DEF_CMD_ALL] + ['cli_esc'],
               'sysop': full}[role]
    c, _ = make_cli(typ, allowed=allowed, sysop=(role == 'sysop'))
    return c


def ask(c, method, *words) -> str:
    c._parameter = [w.encode() for w in words]
    return _txt(getattr(c._help_cmds, method)())


def _strip(n):
    return n[2:] if n.startswith('//') else n


def help_all_names(c) -> set:
    """ HELP ALL: the long list, one command with its one-liner a line """
    out = ask(c, 'cmd_help', 'ALL').replace('\r', '\n')
    return {_strip(n) for n in re.findall(r'(?m)^\s*(\S+) +=', out)}


def help_lines(c) -> list:
    return [line for line in ask(c, 'cmd_help').split('\r') if line]


def help_short_names(c) -> set:
    """ HELP (R66 short form): group lines of names only, between the heading and the hint line """
    names = set()
    for line in help_lines(c):
        if line.startswith('===') or line.startswith('--') or '=' in line:
            continue
        names |= {_strip(n) for n in line.split()}
    return names


def help_names(c) -> set:
    short, full = help_short_names(c), help_all_names(c)
    assert short == full, (short ^ full)
    return short


def shelp_names(c) -> set:
    out = ask(c, 'cmd_shelp').replace('#', ' ')
    return {n[2:] if n.startswith('//') else n for n in out.split()}


def runnable(typ, role) -> set:
    """ what the real dispatcher (_find_cmd) runs when the full name is typed """
    c = make(typ, role)
    return {name for name in list(c.command_set) if resolve(c, name) == name}


class TestHelpEqualsExecution(unittest.TestCase):
    """ the ratchet: help and execution never drift apart """

    def test_help_lists_exactly_what_runs(self):
        for typ in FRONTENDS:
            for role in ROLES:
                with self.subTest(cli=typ, role=role):
                    run = runnable(typ, role)
                    c = make(typ, role)
                    self.assertEqual(help_short_names(c), run - HIDDEN[typ])
                    self.assertEqual(help_all_names(c), run - HIDDEN[typ])
                    self.assertEqual(shelp_names(c), run - HIDDEN[typ])

    def test_hidden_list_is_not_stale(self):
        """ every name of HIDDEN exists in the frontend and is really left out of the help """
        for typ in FRONTENDS:
            c = make(typ, 'sysop')
            with self.subTest(cli=typ):
                self.assertLessEqual(HIDDEN[typ], set(c.command_set))
                self.assertFalse(HIDDEN[typ] & help_names(c))

    def test_roles_get_shorter_help(self):
        for typ in FRONTENDS:
            with self.subTest(cli=typ):
                g, u, s = (help_names(make(typ, r)) for r in ROLES)
                self.assertLess(g, u)
                self.assertLess(u, s)


class TestShortForm(unittest.TestCase):
    """ R66 B: HELP is names in columns, HELP ALL the long list """

    def test_width_and_no_trailing_blank(self):
        for typ in FRONTENDS:
            for role in ROLES:
                with self.subTest(cli=typ, role=role):
                    for line in help_lines(make(typ, role)):
                        self.assertLessEqual(len(line), 79, line)
                        self.assertEqual(line, line.rstrip(), line)

    def test_hint_and_shorter(self):
        c = make('NODE', 'user')
        short, full = ask(c, 'cmd_help'), ask(c, 'cmd_help', 'ALL')
        self.assertIn('HELP ALL = all with text', short)
        self.assertNotIn(' = ', short.split('\r')[2])          # first group line: names only
        self.assertLess(len(help_lines(c)) * 2, len([x for x in full.split('\r') if x]))
        self.assertEqual(ask(c, 'cmd_help', 'all'), full)       # any case


class TestRoles(unittest.TestCase):
    """ one test per role, each with its counter-check """

    def _sysop_cmds(self, c) -> list:
        return [cmd for cmd in CLI_SYSOP_ONLY_CMDS if cmd in c.command_set]

    def _assert_like_unknown(self, c, name):
        for method in ('cmd_help', 'cmd_shelp'):
            self.assertEqual(ask(c, method, name).replace(name, '*'), ask(c, method, UNKNOWN).replace(UNKNOWN, '*'))

    def test_guest(self):
        c = make('NODE', 'guest')
        names = help_names(c)
        self.assertIn('QUIT', names)
        user_only = sorted(help_names(make('NODE', 'user')) - names)
        self.assertTrue(user_only)
        for cmd in user_only + ['MESH', 'EXTPROC']:
            with self.subTest(cmd=cmd):
                self.assertNotIn(cmd, names)
                self.assertNotEqual(resolve(make('NODE', 'guest'), cmd), cmd)
                self._assert_like_unknown(c, cmd)
        # counter-check: a guest command is described
        self.assertNotEqual(ask(c, 'cmd_help', 'QUIT'), ask(c, 'cmd_help', UNKNOWN))

    def test_user(self):
        c = make('NODE', 'user')
        names = help_names(c)
        self.assertIn('NAME', names)
        self.assertIn('SYS', names)                        # the login itself is a user command
        for cmd in self._sysop_cmds(c):
            with self.subTest(cmd=cmd):
                self.assertNotIn(cmd, names)
                self._assert_like_unknown(c, cmd)
        self.assertNotEqual(ask(c, 'cmd_help', 'NAME'), ask(c, 'cmd_help', UNKNOWN))

    def test_sysop(self):
        c = make('NODE', 'sysop')
        names = help_names(c)
        for cmd in self._sysop_cmds(c):
            with self.subTest(cmd=cmd):
                self.assertIn(cmd, names)
                self.assertNotEqual(ask(c, 'cmd_help', cmd), ask(c, 'cmd_help', UNKNOWN))
        # counter-check: the same frontend without the SYS login hides them again
        self.assertFalse(set(self._sysop_cmds(c)) & help_names(make('NODE', 'user')))

    def test_box_roles(self):
        g, u, s = (make('BOX', r) for r in ROLES)
        user_only = sorted(help_names(u) - help_names(g))
        self.assertTrue(user_only)
        for cmd in user_only:
            with self.subTest(cmd=cmd):
                self._assert_like_unknown(g, cmd)
        self.assertIn('S', help_names(u))                  # S follows SP/SB (cliBOX.get_allowed_cmds)
        self.assertIn('FT', help_names(s))
        self.assertNotIn('FT', help_names(u))
        self._assert_like_unknown(u, 'FT')


class TestConverse(unittest.TestCase):
    """ converse: /help and the execution use (sysop only, user.sysop) of the same table """

    def test_help_follows_the_execution_check(self):
        from types import SimpleNamespace
        from converse.commands import ConverseCommands
        from cli.converse_help import ConverseHelp
        helper = ConverseHelp()
        sysop_cmds = [e for e in ConverseCommands.COMMANDS if e[3]]
        self.assertTrue(sysop_cmds)
        for sysop in (False, True):
            user = SimpleNamespace(sysop=sysop, width=80, encoding='UTF-8')
            for entry in sysop_cmds:
                with self.subTest(cmd=entry[0], sysop=sysop):
                    shown = helper._text(entry[0], user) != ''
                    if not sysop:
                        self.assertFalse(shown)
            index = helper._text('', user)
            for entry in sysop_cmds:
                if not sysop and index:
                    self.assertNotIn('/' + entry[0] + ' ', index + ' ')


if __name__ == '__main__':
    unittest.main()
