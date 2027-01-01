"""
R83-1 C9 (KOORDINATION>CORE-354, user 01.01.): the default C-text said 'Letzer Login' (typo). All languages
checked: CZ, PL, IT, RU, UA were German copies (IT ended with 'v' instead of a line break), EN, NL and PT had the
German 'um:'. Now 'Letzter Login', every language its own text with the same variables as the German one, each
ending with a line break. Only the default (a station's saved C-text is its sysop's and stays as it is).
"""
import re
import unittest

from cfg.string_tab import STR_TABLE

VAR = re.compile(r'\$[A-Za-z]+')


class TestDefaultCtext(unittest.TestCase):
    def setUp(self):
        self.texts = STR_TABLE['default_ctext']

    def test_typo_gone(self):
        self.assertIn('Letzter Login am:', self.texts[0])
        self.assertFalse([i for i, t in enumerate(self.texts) if 'Letzer' in t])

    def test_every_language_its_own(self):
        self.assertEqual(len(self.texts), 11)                   # ES (10) from cfg/string_tab_SP
        for i, text in enumerate(self.texts[1:], 1):
            with self.subTest(lang=i):
                for german in ('willkommen', 'Terminal-Kanal', 'Das ist', ' um: '):
                    self.assertNotIn(german, text)

    def test_same_variables_and_line_end(self):
        want = sorted(VAR.findall(self.texts[0]))
        for i, text in enumerate(self.texts):
            with self.subTest(lang=i):
                self.assertEqual(sorted(VAR.findall(text)), want)
                self.assertTrue(text.endswith('\n'), repr(text[-5:]))


if __name__ == '__main__':
    unittest.main()
