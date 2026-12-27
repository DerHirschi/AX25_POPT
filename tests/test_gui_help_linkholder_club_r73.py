"""KOORDINATION R73, two help texts in 11 languages:
  * when the link holder stays silent (DEV-Core) - a tooltip of the link holder window's box, no new line in the
    window (user N198), there is no help topic of its own
  * the club call note in fern_gui (PRIO 108 d, DEV-Core sketch 'Nachträge'): one call, one account, shared limits
Tk-free (the window by its source); calls MD<n>xxx.
"""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import inspect
import os
import unittest

from cfg.string_tab_qsomenu import STR_TABLE_QSOMENU as TAB
from gui.settings import guiLinkholderSettings

LANGS = ('de', 'en', 'nl', 'fr', 'cz', 'pl', 'pt', 'it', 'ru', 'ua', 'esp')
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# a word of the club note per language: the call shared by several people and the limit of 3 connections
CLUB = {'de': 'Klubrufzeichen', 'en': 'club call', 'nl': 'clubroepnaam', 'fr': 'indicatif de club',
        'cz': 'klubovou značkou', 'pl': 'znakiem klubowym', 'pt': 'indicativo de clube', 'it': 'nominativo di club',
        'ru': 'клубным', 'ua': 'клубним', 'esp': 'indicativo de club'}


class TestLinkHolderTip(unittest.TestCase):
    def test_eleven_languages_all_cases(self):
        texts = TAB['linkholder_when_tip']
        self.assertEqual(len(texts), len(LANGS))
        self.assertEqual(len(set(texts)), len(LANGS))
        for text in texts:
            self.assertIn('QSO', text)
            for word in ('pipe', 'digi', 'C'):
                self.assertIn(word, text.lower() if word != 'C' else text)

    def test_window_has_the_tooltip_and_no_new_line(self):
        src = inspect.getsource(guiLinkholderSettings.LinkHolderSettings.__init__)
        self.assertIn("Tooltip(self.l_holder_chk, lambda: self._getTabStr('linkholder_when_tip')", src)
        self.assertNotIn('linkholder_when_tip', src.replace("_getTabStr('linkholder_when_tip')", ''))
        self.assertEqual(src.count('ttk.Label('), 1)                  # only the interval label, as before


class TestClubCallHelp(unittest.TestCase):
    def test_in_every_language(self):
        for lang in LANGS:
            with self.subTest(lang=lang):
                path = os.path.join(ROOT, 'data', 'help', lang, 'topics', 'fern_gui.txt')
                with open(path, encoding='utf-8') as f:
                    text = f.read()
                lines = text.split('\n')
                self.assertIn(CLUB[lang], ' '.join(lines))
                self.assertIn('3', ' '.join(lines[lines.index(next(x for x in lines if CLUB[lang].split()[0]
                                                                     in x)):]))
                self.assertEqual([x for x in lines[1:] if len(x) > 79], [])


if __name__ == '__main__':
    unittest.main()
