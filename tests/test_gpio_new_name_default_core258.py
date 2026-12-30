"""
KOORDINATION>CORE-258 B (found on the real way of CORE-257): a pin entry made by the pin setup has no release fields;
the remote GPIO page writes remote_name='' and mqtt_name='' with every save, and net_admin.gpio_device_hits took a
name field new in the entry as opening - lowering remote_max_s alone needed the switch 'remote system'. Now a name
field new with its empty default opens nothing; a name that is not empty still opens, and so does every other new
field that is not closing. Inventions only, no Tk.
"""
import cli  # noqa: F401  (import order)
import unittest

from cfg.default_config import getNew_gpio_pin_cfg
from core.ui_port import net_admin as na


def setup_entry():
    return {'pin_17': getNew_gpio_pin_cfg(17)[1]}


def page_save(**change):
    """ what the remote page sends back for a pin-setup entry: every release field, closed, plus change """
    new = setup_entry()
    new['pin_17'].update(remote_read=False, remote_set=False, mqtt_read=False, mqtt_switch=False, remote_max_s=3600,
                         remote_pulse_ms=5000, mqtt_max_s=0, remote_name='', mqtt_name='')
    new['pin_17'].update(change)
    return new


class TestDefaults(unittest.TestCase):
    def test_the_same_as_the_gpio_defaults(self):
        from poptGPIO.mqtt_gate import MQTT_PIN_DEFAULTS
        from poptGPIO.remote_gpio import REMOTE_PIN_DEFAULTS
        self.assertEqual(na.GPIO_NEW_DEFAULTS, {'remote_name': REMOTE_PIN_DEFAULTS['remote_name'],
                                                'mqtt_name': MQTT_PIN_DEFAULTS['mqtt_name']})
        self.assertEqual(set(na.GPIO_NEW_DEFAULTS), {'remote_name', 'mqtt_name'}, 'only the name fields')


class TestRule(unittest.TestCase):
    def test_closing_save_of_a_setup_entry_opens_nothing(self):
        for change in ({}, {'remote_max_s': 30}, {'remote_pulse_ms': 1000}):
            with self.subTest(change=change):
                self.assertEqual(na.gpio_device_hits(setup_entry(), page_save(**change)), [])
                self.assertEqual(na._cfg_item_rule('gpio_cfg', setup_entry(), page_save(**change)), '')

    def test_a_name_still_opens(self):
        """ counter-check: a name that is not empty, from the net without the switch: refused """
        for key in ('remote_name', 'mqtt_name'):
            with self.subTest(key=key):
                new = page_save(**{key: 'Relais 1'})
                self.assertEqual(na.gpio_device_hits(setup_entry(), new), [f'pin_17.{key}'])
                self.assertEqual(na._cfg_item_rule('gpio_cfg', setup_entry(), new), na.REMOTE_SYSTEM_TEXT)

    def test_not_the_default_type_or_another_field(self):
        for value in (0, False, ' ', []):           # None: was None too, no change (as before)
            with self.subTest(value=value):
                self.assertEqual(na.gpio_device_hits(setup_entry(), page_save(remote_name=value)),
                                 ['pin_17.remote_name'])
        new = page_save()
        new['pin_17']['task_name'] = 'x'                         # a stored field changed: as before
        new['pin_17']['new_field'] = ''                          # another new field, even empty: as before
        self.assertEqual(na.gpio_device_hits(setup_entry(), new), ['pin_17.new_field', 'pin_17.task_name'])

    def test_a_stored_name_changed_as_before(self):
        old = page_save(remote_name='Alt')
        self.assertEqual(na.gpio_device_hits(old, page_save(remote_name='Neu')), ['pin_17.remote_name'])
        self.assertEqual(na.gpio_device_hits(old, page_save(remote_name='Alt')), [])

    def test_opening_switches_and_limits_as_before(self):
        self.assertEqual(na.gpio_device_hits(setup_entry(), page_save(remote_read=True)), ['pin_17.remote_read'])
        self.assertEqual(na.gpio_device_hits(page_save(remote_max_s=60), page_save(remote_max_s=600)),
                         ['pin_17.remote_max_s'])


if __name__ == '__main__':
    unittest.main()
