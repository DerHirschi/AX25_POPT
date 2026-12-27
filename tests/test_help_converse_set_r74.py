"""R74 H7 (GUI audit R72, GUI-2-246): a help topic for Settings > Converse (host links, TCP server, limits) - before
none. data/help/<lang>/topics/converse_set.txt in all 11 languages, lint free, found by the help store, the numbers as
the code has them (cfg/converse_cfg.py), and converse_win points to it. Calls MD<n>xxx."""
import os
import re
import unittest

from cfg import converse_cfg as cc
from cli.cli_help import help_store

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LANGS = ('de', 'en', 'nl', 'fr', 'cz', 'pl', 'pt', 'it', 'ru', 'ua', 'esp')


def _path(lang, name='converse_set'):
    return os.path.join(ROOT, 'data', 'help', lang, 'topics', name + '.txt')


class TestConverseSetHelp(unittest.TestCase):
    def test_in_every_language_and_lint_free(self):
        for lang in LANGS:
            with self.subTest(lang=lang):
                with open(_path(lang), encoding='utf-8') as fh:
                    text = fh.read()
                self.assertEqual(help_store.lint_help(text), [])
                self.assertTrue(all(len(line) <= 79 for line in text.split('\n')))
                page = help_store.parse_help(text)
                self.assertTrue(page.short)
                self.assertIn('CONVERSE_WIN', page.see)

    def test_numbers_as_in_the_code(self):
        self.assertEqual(cc.TCP_PORT_DEFAULT, 3600)
        self.assertTrue(cc._HOSTNAME_RE.match('abcd') and cc._HOSTNAME_RE.match('abcdefghi'))
        self.assertFalse(cc._HOSTNAME_RE.match('abc') or cc._HOSTNAME_RE.match('abcdefghij'))
        self.assertIsNotNone(cc.normalize_host_link({'call': 'MD2ABC', 'mode': 'l2', 'port_id': 1, 'via': ['MD3DIG'] * 7}))
        self.assertIsNone(cc.normalize_host_link({'call': 'MD2ABC', 'mode': 'l2', 'port_id': 1, 'via': ['MD3DIG'] * 8}))
        for lang in LANGS:
            with self.subTest(lang=lang):
                with open(_path(lang), encoding='utf-8') as fh:
                    body = '\n'.join(line for line in fh.read().split('\n') if not line.startswith('#'))
                numbers = re.findall(r'\d+(?:\.\d+)*', body)
                for need in ('3600', '7', '4', '9', '127.0.0.1', '0.0.0.0'):
                    self.assertIn(need, numbers)

    def test_converse_win_points_to_it(self):
        for lang in LANGS:
            with self.subTest(lang=lang):
                with open(_path(lang, 'converse_win'), encoding='utf-8') as fh:
                    self.assertIn('CONVERSE_SET', help_store.parse_help(fh.read()).see)


if __name__ == '__main__':
    unittest.main()
