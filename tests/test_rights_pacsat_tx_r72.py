import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""R72 PRIO 110 (KOORDINATION>FILETRANSFER-64, SECURITY>FILETRANSFER-24 SOLL 3): the right pacsat_tx (FS PACSAT).

explicit_only like gpio_read/gpio_set: only from the own rights of the user DB entry, only after the login; never
from a level, never through 'all' (also not for a level admin), never from the custom base. SSIDs as gpio_*: only
an SSID's own entry, never the base call's (SECURITY>KOORDINATION-540 K1). Texts in 11 languages, offered only in the rights tab of an entry. Calls invented.
"""
import unittest

from cli.cli_const import CLI_EXPLICIT_RIGHTS, CLI_FUNCTION_RIGHTS
from core.rights.registry import FUNCTION_RIGHTS, default_registry

from test_rights_n54 import RightsCase, entry

ITEM = 'pacsat_tx'


class TestRegistry(unittest.TestCase):
    def test_explicit_only_with_login_and_texts(self):
        from cfg.string_tab import STR_TABLE
        spec = default_registry().get(FUNCTION_RIGHTS[ITEM])
        self.assertTrue(spec.explicit_only)
        self.assertTrue(spec.needs_login)
        self.assertIn(ITEM, CLI_EXPLICIT_RIGHTS)
        self.assertNotIn(ITEM, CLI_FUNCTION_RIGHTS, 'the level editor would offer it')
        texts = STR_TABLE['func_right_' + ITEM]
        self.assertEqual(len(set(texts)), 11)
        self.assertTrue(all(ITEM in t for t in texts))


class TestWhoGetsIt(RightsCase):
    def has(self, rm, call, auth=True):
        return rm.is_cli_right(call, ITEM, auth)

    def test_own_entry_after_the_login(self):
        rm = self.manager({'MD1PAC': entry(rights={'no_login': [ITEM], 'with_login': []})})
        self.assertTrue(self.has(rm, 'MD1PAC'))
        self.assertFalse(self.has(rm, 'MD1PAC-3'), 'SSID: only this call (K1), not from the base entry')
        self.assertFalse(self.has(rm, 'MD1PAC', auth=False), 'without the login: never')

    def test_ssid_with_its_own_entry(self):
        rm = self.manager({'MD1PAC': entry(rights='basic'),
                           'MD1PAC-3': entry(rights={'no_login': [ITEM], 'with_login': []})})
        self.assertTrue(self.has(rm, 'MD1PAC-3'))
        self.assertFalse(self.has(rm, 'MD1PAC'))
        self.assertFalse(self.has(rm, 'MD1PAC-5'))

    def test_never_from_levels_all_or_custom_base(self):
        for name in ('minimal', 'guest', 'basic', 'extended', 'admin'):
            self.levels[name]['with_login'] = list(self.levels[name].get('with_login', [])) + [ITEM]
        self.levels['custom'] = {'no_login': [ITEM], 'with_login': [ITEM]}
        rm = self.manager({'MD1ALL': entry(rights={'no_login': ['all'], 'with_login': ['all']}),
                           'MD1ADM': entry(rights='admin'), 'MD1BAS': entry(rights='basic'),
                           'MD1CUS': entry(rights={'no_login': ['MH'], 'with_login': []})})
        for call in ('MD1ALL', 'MD1ADM', 'MD1BAS', 'MD1CUS', 'MD9NEW'):
            with self.subTest(call=call):
                self.assertFalse(self.has(rm, call))

    def test_blocked_gets_nothing(self):
        rm = self.manager({'MD5BAD': entry(rights={'no_login': [], 'with_login': [ITEM]}, blocked=True)})
        self.assertFalse(self.has(rm, 'MD5BAD'))


if __name__ == '__main__':
    unittest.main()
