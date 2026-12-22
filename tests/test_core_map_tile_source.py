import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
""" PRIO 66 O2: state of the offline tile sources for the hint in Settings > Web (core/map/tile_source.py). """
import os
import tempfile
import unittest

from core.map.tile_source import source_info
from test_core_map_tile_mbtiles import PNG, make_mbtiles


class TestSourceInfo(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def test_online_modes_none(self):
        for mode in ('off', 'cache', 'fetch', '', None):
            self.assertIsNone(source_info(mode), mode)

    def test_mbtiles(self):
        path = os.path.join(self.tmp.name, 'map_tiles_web.mbtiles')
        self.assertEqual(source_info('mbtiles', path=path),
                         {'mode': 'mbtiles', 'where': path, 'exists': False, 'usable': False, 'zoom': None})
        make_mbtiles(path, {(4, 1, 1): PNG, (8, 2, 2): PNG})
        info = source_info('mbtiles', path=path)
        self.assertEqual((info['exists'], info['usable'], info['zoom']), (True, True, (4, 8)))
        bad = os.path.join(self.tmp.name, 'bad.mbtiles')
        with open(bad, 'wb') as f:
            f.write(b'no database' * 50)
        info = source_info('mbtiles', path=bad)
        self.assertEqual((info['exists'], info['usable'], info['zoom']), (True, False, None))

    def test_folder(self):
        root = os.path.join(self.tmp.name, 'map_tiles_web')
        self.assertFalse(source_info('folder', root=root)['exists'])
        os.makedirs(root)
        info = source_info('folder', root=root)
        self.assertEqual((info['exists'], info['usable']), (True, False))      # no zoom folder yet
        os.makedirs(os.path.join(root, '6', '1'))
        os.makedirs(os.path.join(root, '9'))
        info = source_info('folder', root=root)
        self.assertEqual((info['exists'], info['usable'], info['zoom']), (True, True, (6, 9)))


if __name__ == '__main__':
    unittest.main()
