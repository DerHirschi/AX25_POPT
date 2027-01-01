import cli  # noqa: F401  (import order: avoids circular imports)
"""
R71 gap audit: tooltip of "DCD GPIO" on the Dire Wolf tab (Dire Wolf's own DCD output) and the help topic
DIREWOLF in every language
"""
import os
import unittest

from cfg.string_tab_direwolf import STR_TABLE_DIREWOLF
from cli.cli_help.help_store import HelpStore, lint_help

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HELP_DIR = os.path.join(ROOT, 'data', 'help')
LANGS = ('de', 'en', 'nl', 'fr', 'cz', 'pl', 'pt', 'it', 'ru', 'ua', 'esp')


class DcdGpioTip(unittest.TestCase):
    def test_tip_in_every_language(self):
        tip = STR_TABLE_DIREWOLF['dw_g_dcd_gpio_tip']
        self.assertEqual(len(tip), 11)
        self.assertEqual(len(set(tip)), 11)                      # translated, not copied
        for lang, text in enumerate(tip):
            with self.subTest(lang=lang):
                self.assertIn('DCD GPIO n', text)
                self.assertIn('-1', text)
                self.assertIn('HELP DIREWOLF', text)

    def test_view_uses_it(self):
        try:
            from gui.settings.port_settings import direwolf_views as dv
        except ImportError as ex:           # no Tk on this machine
            self.skipTest(f'no Tk ({ex})')
        self.assertEqual(dv.TIMING_TIPS, {'dcd_gpio': 'dw_g_dcd_gpio_tip'})
        self.assertIn('dcd_gpio', dv.TIMING_ROWS)


class DirewolfTopic(unittest.TestCase):
    def test_every_language(self):
        for lang in LANGS:
            path = os.path.join(HELP_DIR, lang, 'topics', 'direwolf.txt')
            with self.subTest(lang=lang):
                with open(path, encoding='utf-8') as f:
                    text = f.read()
                self.assertTrue(all(len(line) <= 79 for line in text.splitlines()))
                self.assertIn('DCD GPIO n', text)
                self.assertIn('doc/anleitungen/direwolf_dcd_gpio.md', text)
                self.assertEqual(lint_help(text), [])

    def test_store_lists_topic(self):
        store = HelpStore(HELP_DIR + os.sep, os.path.join(ROOT, 'no_such_dir') + os.sep)
        self.assertIn('DIREWOLF', store.list_topics(1))
        self.assertIn('DIREWOLF', store.list_topics(0))


if __name__ == '__main__':
    unittest.main()
