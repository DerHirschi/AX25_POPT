"""
R83 A19 (gap audit, P133c): the remote GUI settings page said in rgui_intro "another address works only with TLS"
and in the tooltip rgui_tip_plain "access only from home network addresses" - wrong since N199 / WEB-68 (another
address without TLS, public sources too, warning in the log and audit; the help fern_gui says so since 51c065e90).
Now both say it in every language. Counter-check: the check finds the old texts.
"""
import cli  # noqa: F401  (import order: avoids circular imports)
import unittest

from fnc.str_fnc import get_strTab
from tests.test_gui_refused_plain_text_web68 import says_home_network

ONLY_TLS = ('only with TLS', 'nur mit TLS', 'alleen met TLS', 'seulement avec TLS', 'jen s TLS', 'tylko z TLS',
            'só com TLS', 'solo con TLS', 'только с TLS', 'лише з TLS')


def says_only_tls(text: str) -> bool:
    return any(words in text for words in ONLY_TLS)


class TestRemoteGuiIntro(unittest.TestCase):
    def test_intro_every_language(self):
        texts = [get_strTab('rgui_intro', lang) for lang in range(11)]
        self.assertEqual(len(set(texts)), 11)
        self.assertEqual([t for t in texts if says_only_tls(t)], [])
        self.assertTrue(all('TLS' in t and '127.0.0.1' in t for t in texts))

    def test_plain_tooltip_every_language(self):
        texts = [get_strTab('rgui_tip_plain', lang) for lang in range(11)]
        self.assertEqual(len(set(texts)), 11)
        self.assertEqual([t for t in texts if says_home_network(t)], [])
        self.assertTrue(all('TLS' in t for t in texts))

    def test_counter_check_finds_the_old_texts(self):
        self.assertTrue(says_only_tls('(127.0.0.1). Another address works only with TLS.'))
        self.assertTrue(says_only_tls('(127.0.0.1). Otra dirección solo con TLS.'))
        self.assertTrue(says_home_network('Access only from home network addresses.'))


if __name__ == '__main__':
    unittest.main()
