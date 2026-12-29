import cli  # noqa: F401
"""
CONFIG-95 F5: map.tile_source (core/map/map_ui_port.py) - metadata of the offline tile source only: no tiles, no
path, only the two fixed sources; admin and local only.
"""
import json
import os
import tempfile
import threading
import unittest
from unittest import mock

from core.map import map_ui_port as mup
from core.ui_port.jobs import JobFailed
from core.ui_port import QUERIES, LocalClient, NetSession, QueryRefused
from log_assert import assert_no_logs
from test_ui_port_s2_facade import fake_core
from ui_port_area_check import AreaContract


class TestMapUiPortContract(AreaContract, unittest.TestCase):
    MODULE = 'core.map.map_ui_port'
    AREA = 'map'
    SAMPLE_ARGS = {'mode': 'folder'}


class TestTileSource(unittest.TestCase):
    def test_metadata_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            os.makedirs(os.path.join(tmp, '4', '1'))
            with open(os.path.join(tmp, '4', '1', '2.png'), 'wb') as f:
                f.write(b'\x89PNG-tile-bytes')
            with mock.patch('core.map.tile_source.default_root', lambda: tmp), assert_no_logs(self):
                ans = mup._tile_source(None, 'folder')
            self.assertEqual(set(ans), {'mode', 'exists', 'usable', 'zoom'})
            wire = json.dumps(ans)
            self.assertNotIn(tmp, wire)
            self.assertNotIn('PNG', wire)
            self.assertTrue(ans['exists'])
        with mock.patch('core.map.tile_source.default_root', lambda: os.path.join(tmp, 'gone')):
            self.assertEqual(mup._tile_source(None, 'folder'),
                             {'mode': 'folder', 'exists': False, 'usable': False, 'zoom': None})

    def test_only_the_two_modes(self):
        for mode in ('', 'fetch', '/etc', '../x', 'folder/..'):
            with self.subTest(mode=mode), self.assertRaises(JobFailed) as got:
                mup._tile_source(None, mode)
            self.assertEqual(str(got.exception), 'mode: one of folder, mbtiles')     # GUI-2-127: same text remote
            if mode:
                self.assertNotIn(mode, str(got.exception))       # the value sent is not echoed
        with mock.patch('core.map.tile_source.source_info', return_value=None):
            self.assertEqual(mup._tile_source(None, 'mbtiles')['exists'], False)     # counter-check: valid mode

    def test_errors_are_not_usable(self):
        with mock.patch('core.map.tile_source.source_info', side_effect=OSError('/secret/path')):
            ans = mup._tile_source(None, 'mbtiles')
        self.assertEqual(ans, {'mode': 'mbtiles', 'exists': False, 'usable': False, 'zoom': None})
        with mock.patch('core.map.tile_source.source_info',
                        return_value={'exists': True, 'usable': True, 'zoom': (2, 'x'), 'where': '/secret'}):
            ans = mup._tile_source(None, 'mbtiles')
        self.assertIsNone(ans['zoom'])
        self.assertNotIn('where', ans)


class TestRegistration(unittest.TestCase):
    def test_admin_local_only(self):
        q = QUERIES['map.tile_source']
        self.assertEqual((q.role, q.local_only), ('admin', True))
        from core.ui_port.areas import AREA_MODULES
        self.assertIn('core.map.map_ui_port', AREA_MODULES)

    def test_operator_and_net_refused(self):
        core = fake_core()
        self.addCleanup(core.ui_jobs.stop, 2.0)
        core.ui_tasker_thread = threading.current_thread()
        with self.assertRaises(QueryRefused):
            LocalClient(core, role='operator').query('map.tile_source', mode='folder')
        with self.assertRaises(QueryRefused):
            NetSession(core, 'operator').query('map.tile_source', mode='folder')


if __name__ == '__main__':
    unittest.main()
