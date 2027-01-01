import cli  # noqa: F401  (import order: avoids circular imports)
"""R58 (KOORDINATION>CONFIG-87, plan C 1): facade area onewire (core/onewire_ui_port.py) - onewire.available and
onewire.sensors, the 1-Wire bus of the core's computer for the settings window and the 1-Wire page. operator,
read only, no argument from the client; network clients too (SECURITY>CONFIG-36): the bus is read at most once
per CACHE_S and never twice at a time, a failed read is logged throttled. Counter-checks: a viewer is refused, the
readings are capped, a failing read gives its reason instead of "no sensor", no bus gives nothing, after CACHE_S
the bus is read again.

No bus, no Tk: the bus functions are replaced."""
import threading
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

    def setUp(self):
        patcher = patch.dict(OW._last, clear=True)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_operator_read_only_network_allowed(self):
        for name, slow in (('onewire.available', False), ('onewire.sensors', True)):
            with self.subTest(name):
                q = QUERIES[name]
                self.assertEqual(q.role, 'operator')
                self.assertFalse(q.local_only)
                self.assertEqual(bool(q.slow), slow)
                self.assertEqual(dict(q.args or {}), {})       # nothing the client could point at a path with

    def test_available_viewer_refused(self):
        core = fake_core()
        self.addCleanup(core.ui_jobs.stop, 2.0)
        with patch('fnc.one_wire_fnc.is_1wire_device', return_value=True):
            self.assertIs(QUERIES['onewire.available'].fnc(core), True)
            for name in ('onewire.available', 'onewire.sensors'):
                with self.subTest(name):
                    with self.assertRaises(QueryRefused):                       # counter-check: role too low
                        LocalClient(core, role='viewer').query(name)
                    with self.assertRaises(QueryRefused):
                        NetSession(core, 'viewer').query(name)
        with patch('fnc.one_wire_fnc.is_1wire_device', return_value=False):
            self.assertIs(QUERIES['onewire.available'].fnc(core), False)
        with patch('fnc.one_wire_fnc.is_1wire_device', side_effect=OSError('sysfs gone')):
            self.assertIs(OW.bus_available(), False)

    def test_sensors_read_the_bus(self):
        paths = ['/sys/bus/w1/devices/28-00000abcdef0', '/sys/bus/w1/devices/28-00000abcdef1']
        temps = {paths[0]: (21.5, ''), paths[1]: (None, 'missing')}
        with patch('fnc.one_wire_fnc.is_1wire_device', return_value=True), \
                patch('fnc.one_wire_fnc.get_all_1wire_paths', return_value=paths), \
                patch('fnc.one_wire_fnc.read_1wire', side_effect=lambda p: temps[p]), \
                patch('fnc.one_wire_fnc.get_max_1wire', return_value='10'), \
                assert_no_logs(self, OW.logger.name, level='WARNING'):
            answer = QUERIES['onewire.sensors'].fnc(fake_core())
        self.assertEqual(answer, {'readings': {paths[0]: '21.5', paths[1]: None}, 'max': 10, 'error': '',
                                  'notes': {paths[1]: 'missing'}})
        with patch('fnc.one_wire_fnc.is_1wire_device', return_value=False), \
                patch('fnc.one_wire_fnc.get_all_1wire_paths') as all_paths:
            self.assertEqual(OW.read_result(), {'readings': {}, 'max': 0, 'error': '', 'notes': {}})
        all_paths.assert_not_called()                       # counter-check: no bus, nothing listed

    def test_capped_and_failing_read(self):
        many = {f'/sys/bus/w1/devices/28-{n:012x}': '1.0' for n in range(OW.MAX_SENSORS + 5)}
        self.assertEqual(len(OW.read_result(lambda: (many, 99))['readings']), OW.MAX_SENSORS)

        def denied():
            raise PermissionError('/sys/bus/w1 denied')
        from cfg.log_helpers import Throttle
        with patch('cfg.log_helpers._THROTTLE', Throttle(60.0)), \
                self.assertLogs(OW.logger, level='WARNING') as logs:
            answer = OW.read_result(denied)
            for _ in range(5):                                  # a client asking in a loop: one line
                OW.read_result(denied)
        self.assertEqual(answer, {'readings': {}, 'max': 0, 'error': 'PermissionError: /sys/bus/w1 denied',
                                  'notes': {}})
        self.assertEqual(len(logs.output), 1)

    def test_one_bus_read_per_cache_time(self):
        reads = []
        now = [100.0]

        def read():
            reads.append(1)
            return {'/sys/bus/w1/devices/28-00000abcdef0': str(len(reads))}, 10
        first = OW.cached_read(read, clock=lambda: now[0])
        first['readings'].clear()                               # a caller's change does not reach the cache
        now[0] += OW.CACHE_S - 1
        self.assertEqual(OW.cached_read(read, clock=lambda: now[0])['readings'],
                         {'/sys/bus/w1/devices/28-00000abcdef0': '1'})
        self.assertEqual(len(reads), 1)
        now[0] += 2                                             # counter-check: after CACHE_S read again
        self.assertEqual(OW.cached_read(read, clock=lambda: now[0])['readings'],
                         {'/sys/bus/w1/devices/28-00000abcdef0': '2'})
        self.assertEqual(len(reads), 2)

    def test_no_two_reads_at_a_time(self):
        OW._last.clear()
        started, release, reads, answers = threading.Event(), threading.Event(), [], []

        def slow_read():
            reads.append(1)
            started.set()
            release.wait(5)
            return {'/sys/bus/w1/devices/28-00000abcdef0': '20.0'}, 10
        first = threading.Thread(target=lambda: answers.append(OW.cached_read(slow_read)))
        first.start()
        self.assertTrue(started.wait(5))
        second = threading.Thread(target=lambda: answers.append(OW.cached_read(slow_read)))
        second.start()
        second.join(5)
        self.assertFalse(second.is_alive())                     # did not wait for the running read
        release.set()
        first.join(5)
        self.assertEqual(len(reads), 1)
        self.assertEqual(answers[0], OW.BUSY)                   # nothing read before: busy, at once
        self.assertEqual(answers[1]['readings'], {'/sys/bus/w1/devices/28-00000abcdef0': '20.0'})
        _last_at = OW._last['at']
        OW._last['at'] = _last_at - OW.CACHE_S - 1              # expired, a read running: the last answer
        with OW._read_lock:
            self.assertEqual(OW.cached_read(slow_read)['readings'], answers[1]['readings'])
        self.assertEqual(len(reads), 1)


if __name__ == '__main__':
    unittest.main()
