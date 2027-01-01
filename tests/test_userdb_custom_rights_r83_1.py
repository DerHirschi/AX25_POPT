"""
R83-1 B7 (KOORDINATION>CORE-352, user live 01.01.): User-DB window, tab remote rights, level Custom -> saving failed
with "ValueError: rights: no_login: no function name", the entry was NOT saved. The SECURITY-255 M2 check of
userdb.entry_set allowed names of [alnum _ - .] only; the rights tab (custom_rights_items) offers the CLI commands
'?', 'C!', 'L<', 'L>', 'L@' - any custom choice with one (e.g. '?' of 'minimal') could not be saved.
Now a name the rights tab offers always passes (case as normalize_custom_items); an unknown one keeps the narrow
rule; control characters, non-ASCII, blanks and over-long names stay refused. Over the S2 facade (the command the
local window and the remote GUI send). Harness of tests/test_userdb_ui_port_sec. Calls MD<n>xxx.
"""
import unittest
from unittest import mock

import UserDB.userdb_ui_port  # noqa: F401  registers the userdb.* commands
from UserDB.rights_manager import custom_rights_items
from test_userdb_ui_port_sec import Hunt

ODD = ('?', 'C!', 'L<', 'L>', 'L@')


class TestCustomRightsSaved(Hunt):
    def test_the_tab_offers_them(self):
        items = set(custom_rights_items())
        self.assertTrue(set(ODD) <= items, set(ODD) - items)

    def test_custom_with_cli_signs_saved(self):
        custom = {'no_login': ['?', 'C!', 'QUIT'], 'with_login': ['L<', 'L>', 'L@', 'all'], 'cli_rights': 2}
        with mock.patch('core.security.get_security'):
            self.assertTrue(self.ok(rights=custom))
        self.assertEqual(self.ent().rights, custom)

    def test_every_item_of_the_tab_saved(self):
        items = list(custom_rights_items())
        with mock.patch('core.security.get_security'):
            self.assertTrue(self.ok(rights={'no_login': [], 'with_login': items[:40]}))
            self.assertTrue(self.ok(rights={'no_login': items[40:80], 'with_login': items[80:120]}))
            self.assertTrue(self.ok(rights={'no_login': items[120:], 'with_login': []}))

    def test_case_of_a_known_name(self):
        with mock.patch('core.security.get_security'):
            self.assertTrue(self.ok(rights={'no_login': ['l@'], 'with_login': []}))

    def test_garbage_still_refused(self):
        for name in ('?\r', 'C!\x00', 'L<\x7f', 'Lä', 'L >', '<>', '!' * 41, '', '*', 'x;y'):
            with self.subTest(name=name):
                self.assertFalse(self.ok(rights={'no_login': [name], 'with_login': []}))
        self.assertIsNone(getattr(self.ent(), 'rights', None))


def load_tests(loader, tests, pattern):
    """ only this module's cases (the inherited ones of Hunt run in their own module) """
    names = [n for n in vars(TestCustomRightsSaved) if n.startswith('test_')]
    return unittest.TestSuite(TestCustomRightsSaved(n) for n in names)


if __name__ == '__main__':
    unittest.main()
