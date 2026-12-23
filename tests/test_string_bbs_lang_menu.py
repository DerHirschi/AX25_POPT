""" TESTBBS>BBS-59 (KOORDINATION>BBS-65 a): 'bbs_new_user_reg0' heads the language menu for a new BBS user. In EN,
NL, FR and ES it asked the home BBS question instead, which mixed two questions in one output
("Use this BBS as your home BBS? Y/N> DE > 0 ..."). Every language: a language choice line, no question. """
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import unittest

from cfg.constant import LANG_IND
from fnc.str_fnc import get_strTab


class TestLangMenuHead(unittest.TestCase):
    def test_every_language_is_a_language_choice(self):
        for name, lang in LANG_IND.items():
            text = get_strTab('bbs_new_user_reg0', lang)
            with self.subTest(lang=name):
                self.assertTrue(text.endswith('\r'), repr(text))
                self.assertNotIn('BBS', text)
                self.assertNotIn('?', text)
                self.assertNotIn('/N>', text)

    def test_home_bbs_question_unchanged(self):
        self.assertEqual(get_strTab('bbs_new_user_reg2_2', LANG_IND['EN']), 'Use this BBS as your home BBS? Y/N> ')


if __name__ == '__main__':
    unittest.main()
