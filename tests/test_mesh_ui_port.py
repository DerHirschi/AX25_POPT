import cli  # noqa: F401
"""
R59 CONFIG-93: mesh.library (core/mesh_ui_port.py) - the core says whether its Python has the optional Meshtastic
packages; admin and local only, nothing is imported.
"""
import sys
import threading
import unittest
from unittest import mock

from core import mesh_ui_port as mui
from core.ui_port import QUERIES, LocalClient, NetSession, QueryRefused
from log_assert import assert_no_logs
from test_ui_port_s2_facade import fake_core
from ui_port_area_check import AreaContract


class TestMeshUiPortContract(AreaContract, unittest.TestCase):
    MODULE = 'core.mesh_ui_port'
    AREA = 'mesh'


class TestLibrary(unittest.TestCase):
    def test_answer(self):
        with mock.patch('ax25.ax25_ports.mesh.link.library_available', return_value=(False, 'x' * 999)), \
                assert_no_logs(self):
            ans = mui._library(None)
        self.assertEqual(set(ans), {'available', 'reason', 'install', 'guide'})
        self.assertFalse(ans['available'])
        self.assertEqual(len(ans['reason']), 200)
        self.assertIn('pip install', ans['install'])
        with mock.patch('ax25.ax25_ports.mesh.link.library_available', return_value=(True, '')):
            self.assertTrue(mui._library(None)['available'])                  # counter-check

    def test_imports_nothing(self):
        before = {m for m in sys.modules if m.split('.')[0] in ('meshtastic', 'pubsub')}
        mui._library(None)
        self.assertEqual({m for m in sys.modules if m.split('.')[0] in ('meshtastic', 'pubsub')}, before)

    def test_admin_local_only(self):
        q = QUERIES['mesh.library']
        self.assertEqual((q.role, q.local_only), ('admin', True))
        from core.ui_port.areas import AREA_MODULES
        self.assertIn('core.mesh_ui_port', AREA_MODULES)
        core = fake_core()
        self.addCleanup(core.ui_jobs.stop, 2.0)
        core.ui_tasker_thread = threading.current_thread()
        with self.assertRaises(QueryRefused):
            LocalClient(core, role='operator').query('mesh.library')
        with self.assertRaises(QueryRefused):
            NetSession(core, 'operator').query('mesh.library')
        self.assertIn('available', LocalClient(core, role='admin').query('mesh.library'))   # counter-check


if __name__ == '__main__':
    unittest.main()
