"""
Converse /help from help files (data/help/<lang>/converse/) and /restart of a sysop.
Made-up callsigns MD<n>xxx; no PoPT, no network.
"""
import os
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from cfg.converse_cfg import getNew_converse_cfg
from cli.cli_help.help_store import HelpStore, lint_help
from cli.converse_help import ConverseHelp, help_key, SUB_DIR
from converse.commands import ConverseCommands
from converse.engine import ConverseEngine

BASE = os.path.join('data', 'help')
LANGS = ('de', 'en')
# default converse settings, whatever config the process loaded from data/ (as test_converse_local)
_CFG_PATCH = patch('cfg.popt_config.POPT_CFG.get_converse_cfg', side_effect=getNew_converse_cfg)


def setUpModule():
    _CFG_PATCH.start()


def tearDownModule():
    _CFG_PATCH.stop()


def keys() -> set:
    return {help_key(e) for e in ConverseCommands.COMMANDS if e[0] != '?'}


class FilesTest(unittest.TestCase):
    def test_every_command_has_a_page(self):
        for lang in LANGS:
            folder = os.path.join(BASE, lang, 'converse')
            files = {f[:-4] for f in os.listdir(folder) if f.endswith('.txt')}
            self.assertEqual(sorted(keys() - files), [], lang)
            self.assertEqual(sorted(files - keys()), [], lang)      # no orphan pages

    def test_format(self):
        store = HelpStore()
        for lang in LANGS:
            for key in keys():
                path = os.path.join(BASE, lang, 'converse', key + '.txt')
                with open(path, encoding='utf-8') as f:
                    text = f.read()
                self.assertEqual(lint_help(text), [], path)
                page = store.get_page(SUB_DIR + key, 0 if lang == 'de' else 1)
                self.assertTrue(page.short and page.syntax, path)
                self.assertTrue(page.syntax[0].startswith('/'), path)


class RenderTest(unittest.TestCase):
    def setUp(self):
        self.help = ConverseHelp()
        self.user = SimpleNamespace(sysop=False, width=80)
        self.sysop = SimpleNamespace(sysop=True, width=80)

    def test_index(self):
        de = self.help.text('', self.user, 0)
        self.assertTrue(de.startswith('*** /help [befehl]\r'))
        self.assertIn('/join', de)
        self.assertIn('Kanal betreten', de)
        self.assertNotIn('/restart', de)                        # sysop only
        starts = [line.split(' ')[0] for line in de.split('\r')]
        self.assertNotIn('/bye', starts)                        # alias: named in /quit
        cmds = [line.split(' ')[0] for line in de.split('\r') if line.startswith('/') and '  ' in line]
        self.assertEqual(cmds, sorted(cmds))
        self.assertIn('/restart', self.help.text('', self.sysop, 1))
        self.assertIn('join or switch a channel', self.help.text('', self.user, 1))
        for line in de.split('\r'):
            self.assertLessEqual(len(line), 79, line)
        narrow = SimpleNamespace(sysop=False, width=40)
        self.assertTrue(all(len(l) <= 39 for l in self.help.text('', narrow, 0).split('\r')))

    def test_detail_and_abbreviation(self):
        text = self.help.text('j', self.user, 0)                # /j = /join, like the converse
        self.assertTrue(text.startswith('*** /join: Kanal betreten'))
        self.assertIn('    /join [kanal]\r', text)
        self.assertEqual(self.help.text('/join', self.user, 9), self.help.text('join', self.user, 9))
        self.assertIn('join or switch', self.help.text('join', self.user, 9))   # UA: English fallback
        self.assertEqual(self.help.text('restart', self.user, 0), '')            # sysop command
        self.assertIn('Sperren', self.help.text('restart', self.sysop, 0))
        self.assertEqual(self.help.text('xyz', self.user, 0), '')
        links = self.help.text('links', self.user, 0)
        self.assertNotIn('CONV C', links)                                         # @sysop part
        self.assertIn('CONV C', self.help.text('links', self.sysop, 0))

    def test_seven_bit_terminal(self):
        ascii_user = SimpleNamespace(sysop=False, width=80, encoding='ASCII')
        text = self.help.text('all', ascii_user, 0)
        self.assertIn('Kanaele', text)
        text.encode('ascii')                                    # nothing left to replace

    def test_missing_files_give_the_built_in_list(self):
        empty = ConverseHelp(HelpStore(shipped_base='/nonexistent/', override_base='/nonexistent/'))
        self.assertEqual(empty.text('', self.user, 0), '')
        self.assertEqual(empty.text('join', self.user, 0), '')


class EngineTest(unittest.TestCase):
    def _login(self, engine, handle, call, sysop=False):
        got = []
        engine.login(handle, call, got.append, sysop=sysop)
        got.clear()
        return got

    def test_help_through_the_facade_in_the_user_language(self):
        from cli.LocalConverse import LocalConverse
        lc = LocalConverse(None, hostname='md1nod')
        got_de, got_en = [], []
        lc.bridge_login('h1', 'MD1AAA', got_de.append, lang=0)
        lc.bridge_login('h2', 'MD2BBB', got_en.append)
        got_de.clear()
        got_en.clear()
        lc.bridge_input('h1', b'/help join')
        lc.bridge_input('h2', b'/h j')
        self.assertIn(b'Kanal betreten', b''.join(got_de))
        self.assertIn(b'join or switch a channel', b''.join(got_en))
        lc.bridge_logout('h1')
        self.assertNotIn('h1', lc._langs)

    def test_language_of_the_user_db(self):
        from cli.LocalConverse import LocalConverse
        from test_converse_local import make_conv_cli, text
        lc = LocalConverse(None, hostname='md1nod')
        de, _conn, sent_de = make_conv_cli(lc, 1, 'MD1AAA', lang=0)
        en, _conn, sent_en = make_conv_cli(lc, 2, 'MD2BBB')            # no language: English
        sent_de.clear()
        sent_en.clear()
        de.cli_exec(b'/help join\r')
        en.cli_exec(b'/help join\r')
        self.assertIn('Kanal betreten', text(sent_de))
        self.assertIn('join or switch a channel', text(sent_en))

    def test_built_in_list_without_provider(self):
        engine = ConverseEngine(hostname='md1nod')
        got = self._login(engine, 'u', 'MD1AAA')
        engine.on_line('u', b'/help')
        self.assertTrue(b''.join(got).startswith(b'*** Commands (may be abbreviated, start with /):\r'))

    def test_restart(self):
        engine = ConverseEngine(hostname='md1nod')
        got = self._login(engine, 's', 'MD1SYS', sysop=True)
        engine.on_line('s', b'/restart')
        self.assertEqual(b''.join(got), b'*** No host links.\r')
        calls = []
        engine.restart_hook = lambda: calls.append(1) or (True, 'restarted')
        got.clear()
        engine.on_line('s', b'/restart')
        self.assertEqual((calls, b''.join(got)), ([1], b'*** Host links restarted.\r'))
        user = self._login(engine, 'u', 'MD1AAA')
        engine.on_line('u', b'/restart')                        # users: not a command for them
        self.assertEqual(calls, [1])
        self.assertNotIn(b'restarted', b''.join(user))


if __name__ == '__main__':
    unittest.main()
