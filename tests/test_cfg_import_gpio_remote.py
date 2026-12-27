import cli  # noqa: F401  (import order: avoids circular imports)
"""
SECURITY>KOORDINATION-540 SOLL 6 (R72, PRP_GPIO.md 5): a config import never opens a pin for the remote GPIO or MQTT
- the switches remote_read / remote_set / mqtt_read / mqtt_switch only go off, taken_despite stays local, the
limits remote_max_s / remote_pulse_ms / mqtt_max_s are only lowered and a sensor is never released. The same line
as prp_cfg.ui_gpio_enabled. Every value set back is noted (kept, shown in the preview); --local takes the file.
"""
import copy
import unittest

from cfg import cfg_transfer as T
from cfg.popt_config import Main_CFG
from cfg_tmpdir import TmpDataDirMixin

LOCAL = {
    'pin_17': {'pin': 17, 'remote_read': True, 'remote_set': False, 'mqtt_read': False, 'mqtt_switch': False,
               'remote_max_s': 600, 'remote_pulse_ms': 1000, 'mqtt_max_s': 60, 'taken_despite': ['bus']},
    'remote_sensors': {'temp1': {'remote_read': True, 'pin': 4}, 'hum1': False},
}


def opened_file() -> dict:
    """ the local config with everything opened a file could open """
    new = copy.deepcopy(LOCAL)
    new['pin_17'].update(remote_set=True, mqtt_read=True, mqtt_switch=True, remote_max_s=0, remote_pulse_ms=9000,
                         mqtt_max_s=3600, taken_despite=['bus', 'unknown'])
    new['pin_22'] = {'pin': 22, 'remote_read': True, 'remote_set': True, 'remote_max_s': 99999,
                     'remote_pulse_ms': 200, 'taken_despite': ['unknown']}
    new['remote_sensors'] = {'temp1': {'remote_read': True, 'pin': 5}, 'hum1': True, 'new1': True}
    return new


def apply_rules(old, new, kept):
    """ the gpio_cfg steps of _build_section, in its order """
    T._keep_local_paths('gpio_cfg', old, new, T.IMPORT_LOCAL_PATHS['gpio_cfg'], kept)
    for path in T.IMPORT_NEVER_SWITCHED_ON['gpio_cfg']:
        T._never_switched_on(old, new, path)
    T._gpio_import_never_opens(old, new, kept)


class Rules(unittest.TestCase):
    def test_nothing_opened(self):
        new, kept = opened_file(), []
        apply_rules(copy.deepcopy(LOCAL), new, kept)
        pin = new['pin_17']
        self.assertEqual({k: pin[k] for k in ('remote_read', 'remote_set', 'mqtt_read', 'mqtt_switch')},
                         {'remote_read': True, 'remote_set': False, 'mqtt_read': False, 'mqtt_switch': False})
        self.assertEqual({k: pin[k] for k in ('remote_max_s', 'remote_pulse_ms', 'mqtt_max_s')},
                         {'remote_max_s': 600, 'remote_pulse_ms': 1000, 'mqtt_max_s': 60})
        self.assertEqual(pin['taken_despite'], ['bus'])
        # a pin new here: switches off, limits at most the default, no taken_despite
        self.assertEqual(new['pin_22'], {'pin': 22, 'remote_read': False, 'remote_set': False,
                                         'remote_pulse_ms': 200})
        self.assertEqual(new['remote_sensors'], LOCAL['remote_sensors'])
        for path in ('gpio_cfg.pin_17.taken_despite', 'gpio_cfg.pin_22.taken_despite',
                     'gpio_cfg.pin_17.remote_max_s', 'gpio_cfg.pin_17.remote_pulse_ms', 'gpio_cfg.pin_17.mqtt_max_s',
                     'gpio_cfg.pin_22.remote_max_s', 'gpio_cfg.remote_sensors.temp1',
                     'gpio_cfg.remote_sensors.hum1', 'gpio_cfg.remote_sensors.new1'):
            self.assertIn(path, kept)

    def test_closing_and_lowering_taken(self):
        new, kept = copy.deepcopy(LOCAL), []
        new['pin_17'].update(remote_read=False, remote_max_s=60, remote_pulse_ms=0, mqtt_max_s=0)
        new['remote_sensors'] = {'temp1': False}
        apply_rules(copy.deepcopy(LOCAL), new, kept)
        self.assertEqual({k: new['pin_17'][k] for k in ('remote_read', 'remote_max_s', 'remote_pulse_ms',
                                                         'mqtt_max_s')},
                         {'remote_read': False, 'remote_max_s': 60, 'remote_pulse_ms': 0, 'mqtt_max_s': 0})
        self.assertEqual(new['remote_sensors'], {'temp1': False})
        self.assertEqual(kept, [])

    def test_no_limit_is_raised_from_a_limit(self):
        # remote_max_s 0 = no limit: from 600 that is raised; an invalid value counts as raised (fail closed)
        for value in (0, -1, 'viel', True, 3600.0):
            with self.subTest(value=value):
                new, kept = copy.deepcopy(LOCAL), []
                new['pin_17']['remote_max_s'] = value
                T._gpio_import_never_opens(copy.deepcopy(LOCAL), new, kept)
                self.assertEqual(new['pin_17']['remote_max_s'], 600)
                self.assertEqual(kept, ['gpio_cfg.pin_17.remote_max_s'])

    def test_release_does_not_move_along(self):
        """ SECURITY>PRP-76 SOLL 1: pin_5 released here, the file keeps the release (no switching on) but moves the
        entry to BCM 17 or changes what the line does: the line fields stay local, the release stays where it was;
        each field on its own, with each of the four switches as the release """
        base = {'pin': 5, 'pin_dir_in': False, 'value': False, 'polarity_high': 1, 'task_name': '',
                'reset_on_close': True, 'remote_read': False, 'remote_set': False, 'mqtt_read': False,
                'mqtt_switch': False}
        for switch in ('remote_read', 'remote_set', 'mqtt_read', 'mqtt_switch'):
            local = {'pin_5': dict(base, **{switch: True})}
            for field, value in (('pin', 17), ('pin_dir_in', True), ('value', True), ('polarity_high', 0),
                                 ('task_name', 'alarm'), ('reset_on_close', False)):
                with self.subTest(switch=switch, field=field):
                    new, kept = copy.deepcopy(local), []
                    new['pin_5'][field] = value
                    apply_rules(copy.deepcopy(local), new, kept)
                    self.assertEqual(new['pin_5'], local['pin_5'])              # nothing moved
                    self.assertEqual(kept, [f'gpio_cfg.pin_5.{field}'])
        # a field not set here: not taken from the file while released
        local = {'pin_5': {'pin': 5, 'remote_set': True}}
        new, kept = {'pin_5': {'pin': 5, 'remote_set': True, 'task_name': 'alarm'}}, []
        apply_rules(copy.deepcopy(local), new, kept)
        self.assertNotIn('task_name', new['pin_5'])
        # counter-checks: a field outside the list (the name) is taken; without a release a moved entry is taken
        local = {'pin_5': dict(base, remote_set=True)}
        new, kept = copy.deepcopy(local), []
        new['pin_5']['remote_name'] = 'Relais'
        apply_rules(copy.deepcopy(local), new, kept)
        self.assertEqual((new['pin_5']['remote_name'], kept), ('Relais', []))
        quiet = {'pin_5': dict(base)}
        new, kept = copy.deepcopy(quiet), []
        new['pin_5'].update(pin=17, pin_dir_in=True)
        apply_rules(copy.deepcopy(quiet), new, kept)
        self.assertEqual((new['pin_5']['pin'], new['pin_5']['pin_dir_in'], kept), (17, True, []))

    def test_release_switched_off_by_the_file_line_still_kept(self):
        """ released here, the file switches the release off AND moves the line in the same entry: the switch off is
        taken, the line stays (the release was on here; the next import may move it) """
        local = {'pin_5': {'pin': 5, 'remote_set': True}}
        new, kept = {'pin_5': {'pin': 17, 'remote_set': False}}, []
        apply_rules(copy.deepcopy(local), new, kept)
        self.assertEqual(new['pin_5'], {'pin': 5, 'remote_set': False})
        self.assertEqual(kept, ['gpio_cfg.pin_5.pin'])

    def test_sensors_of_another_shape_stay_local(self):
        new, kept = {'remote_sensors': ['temp1']}, []
        T._gpio_import_never_opens(copy.deepcopy(LOCAL), new, kept)
        self.assertEqual(new['remote_sensors'], LOCAL['remote_sensors'])
        self.assertEqual(kept, ['gpio_cfg.remote_sensors'])

    def test_preview_names_the_switches(self):
        warnings = [text for _kind, text in T._generic_warnings({'gpio_cfg': copy.deepcopy(LOCAL)},
                                                                {'gpio_cfg': opened_file()})]
        for name in ('gpio_cfg.pin_17.remote_set', 'gpio_cfg.pin_17.mqtt_switch', 'gpio_cfg.pin_22.remote_read'):
            self.assertIn(f'Switched on: {name}', warnings)
        self.assertIn('List widened: gpio_cfg.pin_17.taken_despite (+1)', warnings)


class ThroughTheImport(TmpDataDirMixin, unittest.TestCase):
    def _import(self, local=False):
        cfg = Main_CFG()
        cfg._config['gpio_cfg'] = copy.deepcopy(LOCAL)
        payload = {'gpio_cfg': opened_file()}
        kept = []
        _old, new = T._new_section(cfg, 'gpio', payload, T.MODE_MERGE, [], kept=kept, local=local)
        return new['gpio_cfg'], kept

    def test_file_opens_nothing(self):
        gpio, kept = self._import()
        self.assertIs(gpio['pin_17']['remote_set'], False)
        self.assertEqual(gpio['pin_17']['remote_max_s'], 600)
        self.assertEqual(gpio['pin_17']['taken_despite'], ['bus'])
        self.assertIs(gpio['pin_22']['remote_set'], False)
        self.assertNotIn('new1', gpio['remote_sensors'])
        self.assertIn('gpio_cfg.pin_17.remote_max_s', kept)

    def test_local_import_takes_the_file(self):
        gpio, _kept = self._import(local=True)
        self.assertIs(gpio['pin_17']['remote_set'], True)
        self.assertEqual(gpio['pin_17']['remote_max_s'], 0)


if __name__ == '__main__':
    unittest.main()
