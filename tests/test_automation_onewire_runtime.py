import cli  # noqa: F401  (import order: avoids circular imports)
"""
DEV-Automation S0, W1: 1-Wire readings are runtime data.

oneWire_task wrote the reading into the inner dicts of 1wire_cfg (shallow copy from the
config), from a thread and into the autosave. Now the readings live in a module store in
fnc/one_wire_fnc.py, $1wire-<n> in texts reads from there. Sensor ids are made up.
"""
import copy
import unittest
from unittest.mock import MagicMock, patch

from cfg.default_config import getNew_1wire_device_cfg
from cli import StringVARS
from fnc import one_wire_fnc as ow

SENS_A, SENS_B = '28-0000000000a1', '28-0000000000b2'


def sensor_cfg():
    out = {}
    for var, path in (('$1wire-1', SENS_A), ('$1wire-2', SENS_B)):
        cfg = getNew_1wire_device_cfg(path)
        cfg['StringVar'] = var
        out[var] = cfg
    return out


class OneWireRuntimeTest(unittest.TestCase):
    def setUp(self):
        ow.clear_1wire_values()
        self.addCleanup(ow.clear_1wire_values)
        # the config object as POPT_CFG holds it; get_1wire_sensor_cfg returns a SHALLOW copy
        self.stored = sensor_cfg()
        self.cfg = MagicMock()
        self.cfg.get_1wire_sensor_cfg.side_effect = lambda: dict(self.stored)
        temps = {SENS_A: (21.5, 70.7), SENS_B: ()}          # B does not answer
        for p in (patch.object(ow, 'POPT_CFG', self.cfg),
                  patch.object(StringVARS, 'POPT_CFG', self.cfg),
                  patch.object(ow, 'is_1wire_device', return_value=True),
                  patch.object(ow, 'get_1wire_temperature', side_effect=lambda path: temps[path])):
            p.start()
            self.addCleanup(p.stop)

    def test_task_does_not_touch_config(self):
        before = copy.deepcopy(self.stored)
        ow.oneWire_task()
        self.assertEqual(self.stored, before)
        self.assertIsNone(self.stored['$1wire-1']['device_value'])

    def test_value_in_runtime_store(self):
        ow.oneWire_task()
        self.assertEqual(ow.get_1wire_value('$1wire-1'), '21.5')
        self.assertIsNone(ow.get_1wire_value('$1wire-2'))

    def test_text_variable(self):
        ow.oneWire_task()
        text = StringVARS.replace_StringVARS('T1 $1wire-1 C, T2 $1wire-2 C')
        self.assertEqual(text, 'T1 21.5 C, T2 n/a C')

    def test_before_first_reading(self):
        """ an old value stored in the config is not shown (it may be days old) """
        self.stored['$1wire-1']['device_value'] = '5.0'
        self.assertEqual(StringVARS.replace_StringVARS('$1wire-1'), 'n/a')

    def test_keeps_last_value_on_failed_read(self):
        ow.oneWire_task()
        with patch.object(ow, 'get_1wire_temperature', return_value=()):
            ow.oneWire_task()
        self.assertEqual(ow.get_1wire_value('$1wire-1'), '21.5')


if __name__ == '__main__':
    unittest.main()
