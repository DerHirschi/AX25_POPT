"""R69 S4 sys.serial_ports (KOORDINATION>CORE-138): the serial devices of the core's computer for a remote GUI's
settings pages - admin, local; from the net only with gui.remote_system (net_admin REMOTE_SYSTEM).
Counter check: without the name in REMOTE_SYSTEM test_net_admin_needs_the_switch fails."""
import sys
import threading
import types
import unittest
from unittest import mock

import cli  # noqa: F401  import order of PoPT
from core.ui_port import net_admin, sys_port
from core.ui_port.client import LocalClient, NetSession
from core.ui_port.queries import QUERIES, QueryRefused
from test_ui_port_s2_facade import fake_core


def _fake_serial(devices=(), boom=None):
    lp = types.ModuleType('serial.tools.list_ports')

    def comports():
        if boom:
            raise boom
        return [types.SimpleNamespace(device=d) for d in devices]
    lp.comports = comports
    tools = types.ModuleType('serial.tools')
    tools.list_ports = lp
    ser = types.ModuleType('serial')
    ser.tools = tools
    return {'serial': ser, 'serial.tools': tools, 'serial.tools.list_ports': lp}


class TestSerialPorts(unittest.TestCase):
    def setUp(self):
        self.core = fake_core()
        self.addCleanup(self.core.ui_jobs.stop, 2.0)
        self.core.ui_tasker_thread = threading.current_thread()

    def test_registration(self):
        q = QUERIES['sys.serial_ports']
        self.assertEqual((q.role, q.local_only), ('admin', True))
        self.assertIn('sys.serial_ports', net_admin.REMOTE_SYSTEM)

    def test_names_sorted_unique(self):
        with mock.patch.dict(sys.modules, _fake_serial(['/dev/ttyUSB1', '/dev/ttyACM0', '/dev/ttyUSB1'])):
            self.assertEqual(sys_port.serial_device_names(), ['/dev/ttyACM0', '/dev/ttyUSB1'])

    def test_without_pyserial_or_on_error_empty(self):
        with mock.patch.dict(sys.modules, {'serial': None, 'serial.tools': None, 'serial.tools.list_ports': None}):
            self.assertEqual(sys_port.serial_device_names(), [])
        with mock.patch.dict(sys.modules, _fake_serial(boom=OSError('no access'))):
            with self.assertLogs('PoPT', 'WARNING'):
                self.assertEqual(sys_port.serial_device_names(), [])

    def test_local_admin_and_operator(self):
        with mock.patch.object(sys_port, 'serial_device_names', lambda: ['/dev/ttyS0']):
            self.assertEqual(LocalClient(self.core, role='admin').query('sys.serial_ports'), ['/dev/ttyS0'])
        with self.assertRaises(QueryRefused):
            LocalClient(self.core, role='operator').query('sys.serial_ports')

    def test_net_admin_needs_the_switch(self):
        net = NetSession(self.core, 'admin')
        with mock.patch.object(sys_port, 'serial_device_names', lambda: ['/dev/ttyS0']):
            with mock.patch.object(net_admin, 'remote_system_on', lambda: False):
                with self.assertRaisesRegex(QueryRefused, 'remote system'):
                    net.query('sys.serial_ports')
            with mock.patch.object(net_admin, 'remote_system_on', lambda: True):
                self.assertEqual(net.query('sys.serial_ports'), ['/dev/ttyS0'])
        with self.assertRaises(QueryRefused):
            NetSession(self.core, 'operator').query('sys.serial_ports')


if __name__ == '__main__':
    unittest.main()
