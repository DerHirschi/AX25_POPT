import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""DEV-Rechte R72 PRIO 106 Fern-GPIO (KOORDINATION, DEV-PRP): gpio_read / gpio_set, explicit_only.

Decision KOORDINATION: an explicit_only right counts only from the own rights of the user DB entry (custom
rights of the call), never from a level - not by its lists, not by 'all', not by the custom base -, and only after
the login. Reading needs gpio_read, switching gpio_read and gpio_set (DEV-PRP checks both with is_cli_right).
The level editor does not offer them, the rights tab of an entry does; texts in 11 languages. Giving them from the
net is an opening of rights: step-up (rights_opening 'rights_more', line CORE-72). Calls invented (MD<n>xxx).
"""
import unittest

from cli.cli_const import CLI_EXPLICIT_RIGHTS, CLI_FUNCTION_RIGHTS
from core.rights.registry import FUNCTION_RIGHTS, default_registry
from UserDB import rights_manager as rights

from test_rights_n54 import RightsCase, entry

GPIO = ('gpio_read', 'gpio_set')


class TestRegistry(unittest.TestCase):

    def test_both_rights_explicit_only_with_login(self):
        reg = default_registry()
        for item in GPIO:
            with self.subTest(item=item):
                spec = reg.get(FUNCTION_RIGHTS[item])
                self.assertTrue(spec.explicit_only)
                self.assertTrue(spec.needs_login)

    def test_only_in_the_entry_editor_with_texts(self):
        from cfg.string_tab import STR_TABLE
        self.assertTrue(set(GPIO) <= set(CLI_EXPLICIT_RIGHTS))      # R72 PRIO 110 adds pacsat_tx
        self.assertFalse(set(GPIO) & set(CLI_FUNCTION_RIGHTS), 'the level editor would offer them')
        self.assertTrue(set(GPIO) <= set(rights.custom_rights_items()))
        for item in GPIO:
            texts = STR_TABLE['func_right_' + item]
            with self.subTest(item=item):
                self.assertEqual(len(texts), 11)
                self.assertTrue(all(item in t for t in texts))
                self.assertEqual(len(set(texts)), 11)


class TestWhoGetsGpio(RightsCase):

    def make(self, entries):
        return self.manager(entries)

    def gpio(self, rm, call, auth=True):
        return [item for item in GPIO if rm.is_cli_right(call, item, auth)]

    def test_own_rights_of_the_entry_after_the_login(self):
        rm = self.make({'MD1GPI': entry(rights={'no_login': ['gpio_read'], 'with_login': ['gpio_set']}),
                        'MD2RD': entry(rights={'no_login': [], 'with_login': ['gpio_read']})})
        self.assertEqual(self.gpio(rm, 'MD1GPI'), list(GPIO))
        self.assertEqual(self.gpio(rm, 'MD1GPI-5'), [], 'SSID: only this call (SECURITY>KOORDINATION-540 K1)')
        self.assertEqual(self.gpio(rm, 'MD2RD'), ['gpio_read'])
        self.assertEqual(self.gpio(rm, 'MD1GPI', auth=False), [], 'without the login: nothing, also from no_login')

    def test_never_from_a_level(self):
        for name in ('minimal', 'guest', 'basic', 'extended', 'admin'):
            self.levels[name]['no_login'] = list(self.levels[name].get('no_login', [])) + list(GPIO)
            self.levels[name]['with_login'] = list(self.levels[name].get('with_login', [])) + list(GPIO)
        self.levels['md_own'] = {'no_login': list(GPIO), 'with_login': list(GPIO)}
        rm = self.make({call: entry(rights=level) for call, level in (
            ('MD1MIN', 'minimal'), ('MD1BAS', 'basic'), ('MD1EXT', 'extended'), ('MD1ADM', 'admin'),
            ('MD1OWN', 'md_own'))})
        for call in ('MD1MIN', 'MD1BAS', 'MD1EXT', 'MD1ADM', 'MD1OWN', 'MD9NEW'):
            with self.subTest(call=call):
                self.assertEqual(self.gpio(rm, call), [])

    def test_never_through_all_or_the_custom_base(self):
        self.levels['custom'] = {'no_login': list(GPIO), 'with_login': list(GPIO)}
        rm = self.make({'MD1ALL': entry(rights={'no_login': ['all'], 'with_login': ['all']}),
                        'MD1CUS': entry(rights={'no_login': ['MH'], 'with_login': []}),
                        'MD1ADM': entry(rights='admin')})
        for call in ('MD1ALL', 'MD1CUS', 'MD1ADM'):
            with self.subTest(call=call):
                self.assertEqual(self.gpio(rm, call), [])

    def test_blocked_gets_nothing(self):
        rm = self.make({'MD5BAD': entry(rights={'no_login': [], 'with_login': list(GPIO)}, blocked=True)})
        self.assertEqual(self.gpio(rm, 'MD5BAD'), [])
        self.glb['block_list'] = ['MD1GPI']
        rm = self.make({'MD1GPI': entry(rights={'no_login': [], 'with_login': list(GPIO)})})
        self.assertEqual(self.gpio(rm, 'MD1GPI'), [])

    def test_other_rights_unchanged(self):
        """ a custom entry keeps the rights of today; only the explicit_only ones are new """
        rm = self.make({'MD1CUS': entry(rights={'no_login': ['udb_get'], 'with_login': ['gpio_read']})})
        self.assertTrue(rm.is_cli_right('MD1CUS', 'udb_get', False))
        self.assertEqual(self.gpio(rm, 'MD1CUS'), ['gpio_read'])


class TestGivingFromTheNet(unittest.TestCase):
    """ the rights tab from the net: an added gpio right opens rights - step-up (rights_opening, CORE-72) """

    def test_rights_more(self):
        from test_rights_net_admin_r68 import _client, _FakeDB
        old = _client('MD1GPI')
        old.rights = {'no_login': ['MH'], 'with_login': []}
        db = _FakeDB({'MD1GPI': old})
        for item in GPIO:
            new = {'no_login': ['MH'], 'with_login': [item]}
            with self.subTest(item=item):
                self.assertEqual(rights.rights_opening('userdb.entry_set', {'call': 'MD1GPI', 'fields': {
                    'rights': new}}, db, {'default_level': 'basic', 'block_list': []}), 'rights_more')


if __name__ == '__main__':
    unittest.main()
