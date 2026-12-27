"""
R72 SECURITY>KOORDINATION-540 (KOORDINATION>RECHTE-53): remote GPIO from the net and from the rights.
  SOLL 3  gpio_local_only_hits: while a pin is released, a change of its line (pin, direction, start value,
          polarity, task, reset_on_close) is for the core's computer only - also with gui.remote_system
  SOLL 8  gpio.init_pin (a new pin: direction and start value drive hardware) only with gui.remote_system
  K1      an SSID never takes gpio_read / gpio_set from the base call's entry ("only this call")
  K2      'all' does not cover an explicit_only right: adding gpio_set to an entry with 'all' is an opening
  K3      the legacy path (_legacy_is_cli_right) gives explicit_only rights only from the own rights with login
Calls invented (MD<n>xxx).
"""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)

import unittest
from types import SimpleNamespace
from unittest import mock

from core.ui_port import net_admin as na
from UserDB import rights_manager as rights
from test_rights_n54 import RightsCase, entry

GPIO = ('gpio_read', 'gpio_set')
LINE = {'pin': 5, 'pin_dir_in': True, 'value': None, 'polarity_high': 1, 'task_name': 'relay', 'blink': 1}
CHANGED = {'pin': 17, 'pin_dir_in': False, 'value': False, 'polarity_high': 0, 'task_name': '',
           'reset_on_close': False}


def pin(**kw):
    conf = dict(LINE)
    conf.update(kw)
    return conf


class TestLineOfAReleasedPin(unittest.TestCase):
    """ SOLL 3 """

    def test_every_line_field_of_a_released_pin_is_local(self):
        for switch in sorted(na.GPIO_CLOSE_SWITCHES):
            old = {'pin_5': pin(**{switch: True})}
            for key, value in sorted(CHANGED.items()):
                with self.subTest(switch=switch, key=key):
                    new = {'pin_5': dict(old['pin_5'], **{key: value})}
                    self.assertIn(f'pin_5.{key}', na.gpio_local_only_hits(old, new))
                    self.assertEqual(na._cfg_item_rule('gpio_cfg', old, new), na.CORE_ONLY_TEXT)

    def test_a_removed_line_field_counts(self):
        old = {'pin_5': pin(remote_set=True)}
        new = {'pin_5': {k: v for k, v in old['pin_5'].items() if k != 'task_name'}}
        self.assertIn('pin_5.task_name', na.gpio_local_only_hits(old, new))

    def test_releasing_and_moving_at_once(self):
        """ the switch turned on in the same change: released after the change counts too """
        old = {'pin_5': pin()}
        new = {'pin_5': pin(pin=17, remote_set=True)}
        hits = na.gpio_local_only_hits(old, new)
        self.assertIn('pin_5.remote_set', hits)
        self.assertIn('pin_5.pin', hits)

    def test_closing_a_released_pin_stays_open(self):
        old = {'pin_5': pin(remote_set=True, remote_read=True)}
        for new in ({'pin_5': pin(remote_set=False, remote_read=False)}, {'pin_5': pin()}, {}):
            with self.subTest(new=new):
                self.assertEqual(na.gpio_local_only_hits(old, new), [])

    def test_unreleased_pin_line_is_no_local_hit(self):
        """ an unreleased pin: its line is a device field (gui.remote_system, gpio_device_hits), not core_only """
        old = {'pin_5': pin(remote_set=False)}
        for key, value in sorted(CHANGED.items()):
            with self.subTest(key=key):
                self.assertEqual(na.gpio_local_only_hits(old, {'pin_5': dict(old['pin_5'], **{key: value})}), [])

    def test_unchanged_released_pin_and_other_fields(self):
        old = {'pin_5': pin(remote_set=True)}
        self.assertEqual(na.gpio_local_only_hits(old, {'pin_5': pin(remote_set=True)}), [])
        self.assertEqual(na.gpio_local_only_hits(old, {'pin_5': pin(remote_set=True, remote_name='Relais')}), [])


class TestLineOverTheNetPath(unittest.TestCase):
    """ SOLL 3 through refusal() of a network admin: cfg.set and cfg.set_many of gpio_cfg, per field, with the
    switch gui.remote_system off and on (CORE_ONLY either way); locally nothing is refused """

    def setUp(self):
        import core.ui_port.cfg_port  # noqa: F401  (registers cfg.set / cfg.set_many)
        from core.ui_port.commands import COMMANDS
        self.set_one, self.set_many = COMMANDS['cfg.set'], COMMANDS['cfg.set_many']

    def refused(self, entry, args, old, switch):
        stored = SimpleNamespace(get_area=lambda area: (1, old))
        with mock.patch('core.ui_port.cfg_port._cfg', return_value=stored), \
                mock.patch.object(na, 'remote_system_on', return_value=switch):
            return na.refusal(entry, 'net', 'admin', args)

    def test_every_line_field(self):
        for switch_key in ('remote_set', 'mqtt_switch', 'remote_read'):
            old = {'pin_5': pin(**{switch_key: True})}
            for key, value in sorted(CHANGED.items()):
                new = {'pin_5': dict(old['pin_5'], **{key: value})}
                for remote_system in (False, True):
                    with self.subTest(switch=switch_key, key=key, remote_system=remote_system):
                        self.assertEqual(self.refused(self.set_one, {'area': 'gpio_cfg', 'value': new,
                                                                     'base_version': 1}, old, remote_system),
                                         na.CORE_ONLY_TEXT)
                        many = {'items': [{'area': 'gpio_cfg', 'value': new, 'base_version': 1}]}
                        self.assertEqual(self.refused(self.set_many, many, old, remote_system), na.CORE_ONLY_TEXT)
                self.assertEqual(na.refusal(self.set_one, 'local', 'admin', {'area': 'gpio_cfg', 'value': new,
                                                                              'base_version': 1}), '')

    def test_closing_over_the_net(self):
        old = {'pin_5': pin(remote_set=True)}
        new = {'pin_5': pin(remote_set=False)}
        self.assertEqual(self.refused(self.set_one, {'area': 'gpio_cfg', 'value': new, 'base_version': 1}, old,
                                      False), '')


class TestSharedFieldList(unittest.TestCase):
    """ one list for net_admin and the config import (cfg/gpio_fields.py, KOORDINATION: DEV-PRP uses it) """

    def test_net_admin_uses_the_shared_lists(self):
        from cfg import gpio_fields
        self.assertIs(na.GPIO_LINE_FIELDS, gpio_fields.GPIO_LINE_FIELDS)
        self.assertIs(na.GPIO_CLOSE_SWITCHES, gpio_fields.GPIO_RELEASE_SWITCHES)
        self.assertEqual(gpio_fields.GPIO_LINE_FIELDS, frozenset(CHANGED))

    def test_no_imports(self):
        """ reachable from cfg_transfer without a cycle: the module imports nothing """
        import ast
        import inspect
        from cfg import gpio_fields
        tree = ast.parse(inspect.getsource(gpio_fields))
        self.assertEqual([n for n in ast.walk(tree) if isinstance(n, (ast.Import, ast.ImportFrom))], [])

    def test_released(self):
        from cfg.gpio_fields import gpio_released
        self.assertFalse(gpio_released(pin()))
        self.assertFalse(gpio_released(pin(remote_set=False)))
        self.assertTrue(gpio_released(pin(mqtt_read=True)))
        self.assertTrue(gpio_released(pin(remote_set=1)))      # any value but False
        self.assertTrue(gpio_released('pin_5'))                 # another shape: fail closed


class TestInitPin(unittest.TestCase):
    """ SOLL 8 """

    def test_needs_the_switch(self):
        self.assertIn('gpio.init_pin', na.REMOTE_SYSTEM)
        e = SimpleNamespace(name='gpio.init_pin', role='admin', local_only=True)
        with mock.patch.object(na, 'remote_system_on', return_value=False):
            self.assertEqual(na.refusal(e, 'net', 'admin', {'pin_conf': {'pin': 5}}), na.REMOTE_SYSTEM_TEXT)
        with mock.patch.object(na, 'remote_system_on', return_value=True):
            self.assertEqual(na.refusal(e, 'net', 'admin', {'pin_conf': {'pin': 5}}), '')
        self.assertEqual(na.refusal(e, 'local', 'admin', {'pin_conf': {'pin': 5}}), '')

    def test_reinit_stays_open(self):
        self.assertNotIn('gpio.reinit', na.REMOTE_SYSTEM)


class TestSsidAndLegacy(RightsCase):
    """ K1, K3 """

    def gpio(self, rm, call, auth=True):
        return [item for item in GPIO if rm.is_cli_right(call, item, auth)]

    def test_ssid_without_own_entry_gets_no_gpio(self):
        rm = self.manager({'MD1GPI': entry(rights={'no_login': ['udb_get'], 'with_login': list(GPIO)})})
        self.assertEqual(self.gpio(rm, 'MD1GPI'), list(GPIO))
        self.assertEqual(self.gpio(rm, 'MD1GPI-7'), [])
        self.assertTrue(rm.is_cli_right('MD1GPI-7', 'udb_get', False), 'the other rights still come from the base')

    def test_ssid_with_own_rights_gets_its_own(self):
        rm = self.manager({'MD1GPI': entry(rights={'no_login': [], 'with_login': list(GPIO)}),
                           'MD1GPI-7': entry(rights={'no_login': [], 'with_login': ['gpio_read']})})
        self.assertEqual(self.gpio(rm, 'MD1GPI-7'), ['gpio_read'])

    def test_ssid_entry_without_own_rights_gets_no_gpio(self):
        rm = self.manager({'MD1GPI': entry(rights={'no_login': [], 'with_login': list(GPIO)}),
                           'MD1GPI-7': entry(rights=None)})
        self.assertEqual(self.gpio(rm, 'MD1GPI-7'), [])

    def test_stored_rights_unchanged(self):
        stored = {'no_login': [], 'with_login': list(GPIO)}
        rm = self.manager({'MD1GPI': entry(rights=stored)})
        self.gpio(rm, 'MD1GPI-7')
        self.assertEqual(stored, {'no_login': [], 'with_login': list(GPIO)})

    def test_legacy_path_never_through_all_or_a_level(self):
        self.levels['admin']['with_login'] = ['all'] + list(GPIO)
        rm = self.manager({'MD1ALL': entry(rights={'no_login': ['all'], 'with_login': ['all']}),
                           'MD1ADM': entry(rights='admin'),
                           'MD1GPI': entry(rights={'no_login': [], 'with_login': list(GPIO)})})
        for call in ('MD1ALL', 'MD1ADM'):
            for item in GPIO:
                with self.subTest(call=call, item=item):
                    self.assertFalse(rm._legacy_is_cli_right(call, item, True))
        self.assertTrue(rm._legacy_is_cli_right('MD1GPI', 'gpio_set', True))
        self.assertFalse(rm._legacy_is_cli_right('MD1GPI', 'gpio_set', False), 'only after the login')
        self.assertFalse(rm._legacy_is_cli_right('MD1GPI-7', 'gpio_set', True), 'only this call')
        self.assertTrue(rm._legacy_is_cli_right('MD1ALL', 'udb_get', True), 'other rights: all as before')


class TestAllCoversNoExplicitRight(unittest.TestCase):
    """ K2: adding gpio_* to an entry with 'all' is an opening (step-up from the net, notice) """

    def test_opened(self):
        old = {'no_login': [], 'with_login': ['all']}
        for item in GPIO:
            with self.subTest(item=item):
                self.assertIn(item, rights.rights_opened(old, {'no_login': [], 'with_login': ['all', item]}, {}))
                self.assertIn(item, rights.rights_opened(old, {'no_login': [item], 'with_login': ['all']}, {}))
        self.assertEqual(rights.rights_opened(old, {'no_login': [], 'with_login': ['all', 'udb_get']}, {}), [])

    def test_rights_opening_from_the_net(self):
        from test_rights_net_admin_r68 import _client, _FakeDB
        old = _client('MD1ALL')
        old.rights = {'no_login': [], 'with_login': ['all']}
        db = _FakeDB({'MD1ALL': old})
        new = {'no_login': [], 'with_login': ['all', 'gpio_set']}
        self.assertEqual(rights.rights_opening('userdb.entry_set', {'call': 'MD1ALL', 'fields': {'rights': new}},
                                               db, {'default_level': 'basic', 'block_list': []}), 'rights_more')


if __name__ == '__main__':
    unittest.main()
