import cli  # noqa: F401  (import order: avoids circular imports)
"""R58 (KOORDINATION>CONFIG-87, plan C 1): facade area onewire (core/onewire_ui_port.py) - onewire.available and
onewire.sensors, the 1-Wire bus of the core's computer for the settings window and the 1-Wire page. operator,
read only, no argument from the client, local only (network: a decision with DEV-Security). Counter-checks: a
viewer and a network client are refused, the readings are capped, a failing read gives its reason instead of
"no sensor", no bus gives nothing.

No bus, no Tk: the bus functions are replaced."""
import unittest
from unittest.mock import patch

import core.onewire_ui_port as OW
from core.ui_port import LocalClient, NetSession, QUERIES, QueryRefused
from log_assert import assert_no_logs
from test_ui_port_s2_facade import fake_core
from ui_port_area_check import AreaContract


class TestOneWireUiPortContract(AreaContract, unittest.TestCase):
    MODULE = 'core.onewire_ui_port'
    AREA = 'onewire'

    def make_core(self):
        return fake_core()


class OneWireQueriesTest(unittest.TestCase):

    def test_operator_read_only_local(self):
        for name, slow in (('onewire.available', False), ('onewire.sensors', True)):
            with self.subTest(name):
                q = QUERIES[name]
                self.assertEqual(q.role, 'operator')
                self.assertTrue(q.local_only)
                self.assertEqual(bool(q.slow), slow)
                self.assertEqual(dict(q.args or {}), {})       # nothing the client could point at a path with

    def test_available_viewer_and_network_refused(self):
        core = fake_core()
        self.addCleanup(core.ui_jobs.stop, 2.0)
        with patch('fnc.one_wire_fnc.is_1wire_device', return_value=True):
            self.assertIs(QUERIES['onewire.available'].fnc(core), True)
            for name in ('onewire.available', 'onewire.sensors'):
                with self.subTest(name):
                    with self.assertRaises(QueryRefused):                       # counter-check: role too low
                        LocalClient(core, role='viewer').query(name)
                    with self.assertRaises(QueryRefused):                       # counter-check: local only
                        NetSession(core, 'admin').query(name)
        with patch('fnc.one_wire_fnc.is_1wire_device', return_value=False):
            self.assertIs(QUERIES['onewire.available'].fnc(core), False)
        with patch('fnc.one_wire_fnc.is_1wire_device', side_effect=OSError('sysfs gone')):
            self.assertIs(OW.bus_available(), False)

    def test_sensors_read_the_bus(self):
        paths = ['/sys/bus/w1/devices/28-00000abcdef0', '/sys/bus/w1/devices/28-00000abcdef1']
        temps = {paths[0]: (21.5,), paths[1]: ()}
        with patch('fnc.one_wire_fnc.is_1wire_device', return_value=True), \
                patch('fnc.one_wire_fnc.get_all_1wire_paths', return_value=paths), \
                patch('fnc.one_wire_fnc.get_1wire_temperature', side_effect=lambda p: temps[p]), \
                patch('fnc.one_wire_fnc.get_max_1wire', return_value='10'), \
                assert_no_logs(self, OW.logger.name, level='WARNING'):
            answer = QUERIES['onewire.sensors'].fnc(fake_core())
        self.assertEqual(answer, {'readings': {paths[0]: '21.5', paths[1]: None}, 'max': 10, 'error': ''})
        with patch('fnc.one_wire_fnc.is_1wire_device', return_value=False), \
                patch('fnc.one_wire_fnc.get_all_1wire_paths') as all_paths:
            self.assertEqual(OW.read_result(), {'readings': {}, 'max': 0, 'error': ''})
        all_paths.assert_not_called()                       # counter-check: no bus, nothing listed

    def test_capped_and_failing_read(self):
        many = {f'/sys/bus/w1/devices/28-{n:012x}': '1.0' for n in range(OW.MAX_SENSORS + 5)}
        self.assertEqual(len(OW.read_result(lambda: (many, 99))['readings']), OW.MAX_SENSORS)

        def denied():
            raise PermissionError('/sys/bus/w1 denied')
        with self.assertLogs(OW.logger, level='WARNING') as logs:
            answer = OW.read_result(denied)
        self.assertEqual(answer, {'readings': {}, 'max': 0, 'error': 'PermissionError: /sys/bus/w1 denied'})
        self.assertEqual(len(logs.output), 1)


if __name__ == '__main__':
    unittest.main()
