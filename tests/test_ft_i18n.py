"""
F5.2: the file transfer texts in all 11 languages (cfg/string_tab_ft.py, translations cfg/string_tab_ft_tr.py).
Every key has 11 texts; a translation keeps the placeholders ({} and {name}) in number and order, the leading state
symbol and the command letters of the CLI usage lines. No display, no PoPT start.
"""
import string
import unittest

from cfg.string_tab_ft import STR_TABLE_FT, _DE_EN
from cfg.string_tab_ft_tr import _TR_FT

LANGS = ('NL', 'FR', 'CZ', 'PL', 'PT', 'IT', 'RU', 'UA', 'ESP')
SYMBOLS = '↑↓✓✕‖?#+'


def fields(text: str) -> list:
    """ the placeholders of a format string, in order ('' for {}) """
    return [name for _lit, name, _spec, _conv in string.Formatter().parse(text) if name is not None]


class TestFtTranslations(unittest.TestCase):
    def test_every_key_has_eleven_texts(self):
        for key, row in STR_TABLE_FT.items():
            self.assertEqual(len(row), 11, key)
            self.assertTrue(all(isinstance(t, str) and t.strip() for t in row), key)

    def test_every_key_translated(self):
        """ no key falls back to English (keys of branches not merged yet may stand in _TR_FT ahead) """
        self.assertEqual(sorted(k for k in _DE_EN if k not in _TR_FT), [])
        for key, row in _TR_FT.items():
            self.assertEqual(len(row), len(LANGS), key)

    def test_placeholders_kept(self):
        for key, (_de, en) in _DE_EN.items():
            want = fields(en)
            for lang, text in zip(LANGS, _TR_FT.get(key, ())):
                with self.subTest(key=key, lang=lang):
                    self.assertEqual(fields(text), want, text)
                    text.format(*range(len(want)))      # never raises for the GUI/CLI

    def test_leading_symbol_kept(self):
        for key, (_de, en) in _DE_EN.items():
            if en[:1] not in SYMBOLS:
                continue
            for lang, text in zip(LANGS, _TR_FT.get(key, ())):
                self.assertEqual(text[:1], en[:1], (key, lang, text))

    def test_cli_usage_and_yes_letter_kept(self):
        for lang, text in zip(LANGS, _TR_FT['ft_cli_usage']):
            self.assertEqual(text, _DE_EN['ft_cli_usage'][1], lang)
        for lang, text in zip(LANGS, _TR_FT['ft_cli_abort_q']):
            self.assertIn('FT A {} J', text, lang)

    def test_cli_lines_survive_ft_text(self):
        """ the CLI keeps letters of every script (ft_text.clean), only symbols become ASCII """
        from ax25.ax25_ft import ft_text
        for key in (k for k in _DE_EN if k.startswith('ft_cli_')):
            for lang, text in zip(LANGS, _TR_FT[key]):
                self.assertEqual(ft_text.clean(text).count('?'), text.count('?'), (key, lang, text))


if __name__ == '__main__':
    unittest.main()
