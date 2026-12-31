import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""
GCV-98 (Blackbox R83 E17.10): LANG ESP confirmed with 'Lenguaje cambiado a Ingles' (English named), LANG FR with
'Lange changé pour Français' ('Lange' is no French word). Every language's LANG confirmation now names its own
language in that language. Counter-check: the old texts were red here.
"""
import unittest

from cfg.constant import LANG_IND
from fnc.str_fnc import get_strTab

# the own name of each language as its confirmation writes it (case ignored)
OWN = {'DE': 'deutsch', 'EN': 'english', 'NL': 'nederlands', 'FR': 'français', 'CZ': 'češtinu', 'PL': 'polski',
       'PT': 'português', 'IT': 'italiano', 'RU': 'русский', 'UA': 'українську', 'ESP': 'español'}


class TestLangSetNames(unittest.TestCase):
    def test_every_language_names_itself(self):
        self.assertEqual(set(OWN), set(LANG_IND))
        for code, ind in LANG_IND.items():
            with self.subTest(code=code):
                text = get_strTab('cli_lang_set', ind).lower()
                self.assertIn(OWN[code], text)
                others = [n for c, n in OWN.items() if c != code and n in text]
                self.assertEqual([], others, text)
                self.assertNotIn('ingles', text)

    def test_french_word(self):
        text = get_strTab('cli_lang_set', LANG_IND['FR'])
        self.assertTrue(text.startswith('Langue '), text)


if __name__ == '__main__':
    unittest.main()
