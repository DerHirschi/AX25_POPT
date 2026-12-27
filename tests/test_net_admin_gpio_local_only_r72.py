import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""KOORDINATION>CORE-147 B (R72, PRP_GPIO.md 5): what opens the remote GPIO only at the core's computer.

Also with gui.remote_system a network admin never turns remote_read / remote_set / mqtt_switch on, raises
remote_max_s or remote_pulse_ms (remote_max_s 0 = no limit), changes taken_despite (SECURITY>CORE-95) or releases a
sensor, and never switches prp_cfg.ui_gpio_enabled on. Closing ones stay free. Values invented.
"""
import copy
import re
import unittest

from core.ui_port import net_admin as N
from core.ui_port.commands import CommandRefused
from test_ui_port_net_admin_r69 import Base

PIN = {'pin': 17, 'pin_dir_in': False, 'value': False, 'remote_read': True, 'remote_set': False,
       'remote_max_s': 600, 'remote_pulse_ms': 2000, 'remote_name': 'PTT', 'taken_despite': ['bus']}
STORED = {'pin_17': PIN, 'pin_27': dict(PIN, pin=27, remote_read=False, remote_max_s=0, mqtt_read=True,
                                         mqtt_switch=True, mqtt_max_s=10),
          'remote_sensors': {'$cpuTemp': True, '$sens.bme280.temp': {'remote_read': False, 'pin': 4}}}


def changed(change):
    new = copy.deepcopy(STORED)
    change(new)
    return new


class TestRule(unittest.TestCase):
    def hits(self, change):
        return N.gpio_local_only_hits(copy.deepcopy(STORED), changed(change))

    def test_opening(self):
        for change, want in (
                (lambda v: v['pin_17'].update(remote_set=True), ['pin_17.remote_set']),
                (lambda v: v['pin_27'].update(remote_read=1), ['pin_27.remote_read']),
                (lambda v: v['pin_17'].update(mqtt_switch=True), ['pin_17.mqtt_switch']),
                (lambda v: v['pin_17'].update(remote_max_s=601), ['pin_17.remote_max_s']),
                (lambda v: v['pin_17'].update(remote_max_s=0), ['pin_17.remote_max_s']),      # no limit
                (lambda v: v['pin_17'].pop('remote_max_s'), ['pin_17.remote_max_s']),         # default 3600
                (lambda v: v['pin_17'].update(remote_max_s='x'), ['pin_17.remote_max_s']),
                (lambda v: v['pin_17'].update(remote_pulse_ms=2001), ['pin_17.remote_pulse_ms']),
                (lambda v: v['pin_17'].update(remote_max_s=599.5), ['pin_17.remote_max_s']),      # no int
                (lambda v: v['pin_17'].update(mqtt_read=True), ['pin_17.mqtt_read']),            # CORE-97
                (lambda v: v['pin_17'].update(mqtt_max_s=5), ['pin_17.mqtt_max_s']),             # from 0 (left out)
                (lambda v: v['pin_27'].update(mqtt_max_s=11), ['pin_27.mqtt_max_s']),
                (lambda v: v['pin_27'].update(mqtt_max_s=True), ['pin_27.mqtt_max_s']),
                (lambda v: v['pin_17'].update(taken_despite=['bus', 'alt']), ['pin_17.taken_despite']),
                (lambda v: v['pin_17'].update(taken_despite=[]), ['pin_17.taken_despite']),
                (lambda v: v['pin_17'].pop('taken_despite'), ['pin_17.taken_despite']),
                (lambda v: v['pin_27'].update(taken_despite=['unknown']), ['pin_27.taken_despite']),
                (lambda v: v['remote_sensors'].update({'$load': True}), ['remote_sensors.$load']),
                (lambda v: v['remote_sensors']['$sens.bme280.temp'].update(remote_read=True),
                 ['remote_sensors.$sens.bme280.temp']),
                (lambda v: v.update(remote_sensors=['$load']), ['remote_sensors']),
                (lambda v: v.update(pin_22=dict(PIN, pin=22)), None),
                (lambda v: v.update(pin_22='x'), ['pin_22'])):
            with self.subTest(want):
                got = self.hits(change)
                self.assertTrue(got)
                if want is not None:
                    self.assertEqual(got, want)
        self.assertEqual(N.gpio_local_only_hits({}, []), ['gpio_cfg'])

    def test_closing_and_other_fields(self):
        """ free of this rule (the R71 rule asks gui.remote_system for the other fields) """
        for change in (lambda v: None,
                       lambda v: v['pin_17'].update(remote_read=False, remote_set=False),
                       lambda v: v['pin_17'].pop('remote_read'),
                       lambda v: v['pin_17'].update(remote_max_s=60, remote_pulse_ms=0),
                       lambda v: v['pin_27'].update(remote_max_s=3600),                 # from no limit
                       lambda v: v['pin_27'].update(mqtt_max_s=3),
                       lambda v: v['pin_27'].update(mqtt_max_s=0),                      # 0 = not switchable
                       lambda v: v['pin_27'].pop('mqtt_max_s'),                         # default 0
                       lambda v: v['pin_27'].update(mqtt_read=False, mqtt_name='Relais'),
                       lambda v: v['pin_17'].update(remote_name='RLY'),
                       lambda v: v.update(pin_22={'pin': 22, 'pin_dir_in': True, 'value': True}),  # unreleased
                       lambda v: v.pop('pin_17'),
                       lambda v: v.update(pin_22={'pin': 22, 'remote_read': False}),
                       lambda v: v['remote_sensors'].pop('$cpuTemp'),
                       lambda v: v['remote_sensors'].update({'$cpuTemp': False}),
                       lambda v: v.pop('remote_sensors')):
            with self.subTest(change):
                self.assertEqual(self.hits(change), [])

    def test_line_of_a_released_pin_is_local(self):
        """ SECURITY>KOORDINATION-540 SOLL 3: the line of a released pin moves only at the core's computer """
        self.assertEqual(self.hits(lambda v: v['pin_17'].update(pin_dir_in=True, value=True)),
                         ['pin_17.pin_dir_in', 'pin_17.value'])
        self.assertEqual(self.hits(lambda v: v['pin_27'].update(pin=5)), ['pin_27.pin'])     # MQTT released

    def test_r71_rule_sensors(self):
        """ the R71 device rule: a sensor release withdrawn is closing, one given opens """
        self.assertEqual(N.gpio_device_hits(copy.deepcopy(STORED),
                                            changed(lambda v: v['remote_sensors'].pop('$cpuTemp'))), [])
        self.assertTrue(N.gpio_device_hits(copy.deepcopy(STORED),
                                           changed(lambda v: v['remote_sensors'].update({'$load': True}))))
        self.assertTrue(N.gpio_device_hits(copy.deepcopy(STORED),
                                           changed(lambda v: v['pin_17'].update(remote_pulse_ms=2001))))
        self.assertEqual(N.gpio_device_hits(copy.deepcopy(STORED),
                                            changed(lambda v: v['pin_17'].update(remote_pulse_ms=0))), [])

    def test_prp_gpio_service(self):
        self.assertEqual(N.opening_local_only('prp_cfg', {'ui_gpio_enabled': False}, {'ui_gpio_enabled': True}),
                         ['ui_gpio_enabled'])
        self.assertEqual(N.opening_local_only('prp_cfg', {'ui_gpio_enabled': True}, {'ui_gpio_enabled': False}), [])


class TestFromTheNet(Base):
    """ the real way (NetSession -> dispatch -> net_admin), with gui.remote_system on """
    def setUp(self):
        super().setUp()
        from unittest import mock
        self.stored = {'gpio_cfg': copy.deepcopy(STORED), 'prp_cfg': {'ui_gpio_enabled': False}}
        p = mock.patch.object(N, '_stored', lambda area: copy.deepcopy(self.stored.get(area, {})))
        p.start()
        self.addCleanup(p.stop)
        self.set = self.cmd('cfg.set', args={'area': str, 'value': dict})
        self.system(True)

    def test_opening_refused_also_with_remote_system(self):
        for area, value in (('gpio_cfg', changed(lambda v: v['pin_17'].update(remote_set=True))),
                            ('gpio_cfg', changed(lambda v: v['pin_27'].update(taken_despite=['unknown']))),
                            ('gpio_cfg', changed(lambda v: v['pin_17'].update(remote_max_s=0))),
                            ('gpio_cfg', changed(lambda v: v['remote_sensors'].update({'$load': True}))),
                            ('prp_cfg', {'ui_gpio_enabled': True})):
            with self.subTest(area), self.assertRaisesRegex(CommandRefused, re.escape(N.CORE_ONLY_TEXT[:20])):
                self.adm.call(self.set, area=area, value=value)
        self.run_jobs()
        self.assertEqual(self.ran, [])
        self.loc.call(self.set, area='gpio_cfg', value=changed(lambda v: v['pin_17'].update(remote_set=True)))
        self.run_jobs()
        self.assertEqual(len(self.ran), 1)                                  # at the core itself

    def test_mqtt_max_s(self):
        """ SECURITY>CORE-98: 0 = not switchable; 0 -> 60 refused also with remote_system, 60 -> 30 and 60 -> 0 go """
        self.stored['gpio_cfg']['pin_17'].update(mqtt_switch=True, mqtt_max_s=0)
        with self.assertRaisesRegex(CommandRefused, re.escape(N.CORE_ONLY_TEXT)):
            self.adm.call(self.set, area='gpio_cfg', value=self.mqtt(60))
        self.stored['gpio_cfg']['pin_17']['mqtt_max_s'] = 60
        for seconds in (30, 0):
            self.adm.call(self.set, area='gpio_cfg', value=self.mqtt(seconds))
            self.run_jobs()
        self.assertEqual(len(self.ran), 2)

    def mqtt(self, seconds):
        new = copy.deepcopy(self.stored['gpio_cfg'])
        new['pin_17']['mqtt_max_s'] = seconds
        return new

    def test_closing_and_other_fields_go(self):
        for value in (changed(lambda v: v['pin_17'].update(remote_read=False, remote_max_s=30)),
                      changed(lambda v: v['pin_17'].update(remote_name='RLY'))):
            self.adm.call(self.set, area='gpio_cfg', value=value)
            self.run_jobs()
        self.assertEqual(len(self.ran), 2)


if __name__ == '__main__':
    unittest.main()
