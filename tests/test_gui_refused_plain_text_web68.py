"""
KOORDINATION>GUI-2-139 (R81, after WEB-68, user 29.12.): the error of a refused connect without TLS
(rcon_err_refused_plain, connect_model.error_kind 'refused_plain') said "without TLS only home network addresses" -
since WEB-68 a public address without TLS is allowed after the warning. Now it says so in every language, as the
help fern_gui. Counter-check: the check finds the old text.
"""
import cli  # noqa: F401  (import order: avoids circular imports)
import unittest

from fnc.str_fnc import get_strTab

HOME = ('Heimnetz', 'home network', 'thuisnet', 'domestique', 'domácí', 'domowej', 'doméstica', 'di casa', 'de casa',
        'домашн')


def says_home_network(text: str) -> bool:
    return any(word in text for word in HOME)


class TestRefusedPlainText(unittest.TestCase):
    def test_every_language(self):
        texts = [get_strTab('rcon_err_refused_plain', lang) for lang in range(11)]
        self.assertEqual(len(set(texts)), 11)
        self.assertEqual([t for t in texts if says_home_network(t)], [])
        self.assertTrue(all('TLS' in t for t in texts))
        self.assertIn('confirm the warning', texts[1])

    def test_counter_check_finds_the_old_text(self):
        self.assertTrue(says_home_network('Without TLS only home network addresses: under this name the station is '
                                          'no home network address.'))

    def test_still_the_kind_of_the_refusal(self):
        from gui.remote_connect import connect_model as cm
        self.assertEqual(cm.error_kind('Refused: without TLS only home network (WEB-68 marker)'), 'refused_plain')


if __name__ == '__main__':
    unittest.main()
