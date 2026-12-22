import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
""" PRIO 66 'folder': map tiles from a folder the sysop fills (core/map/tile_folder.py) - read only, no host. """
import os
import tempfile
import unittest

from core.map.tile_folder import ATTRIBUTION_MAX, TileFolder, default_root

PNG = b'\x89PNG\r\n\x1a\n' + b'0' * 40
JPG = b'\xff\xd8\xff' + b'1' * 40


class TestTileFolder(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = os.path.join(self.tmp.name, 'tiles')
        os.makedirs(os.path.join(self.root, '5', '17'))
        with open(os.path.join(self.root, '5', '17', '10.png'), 'wb') as f:
            f.write(PNG)
        with open(os.path.join(self.root, '5', '17', '11.jpg'), 'wb') as f:
            f.write(JPG)
        self.folder = TileFolder(self.root, max_bytes=100)

    def test_reads_png_and_jpg(self):
        self.assertEqual(self.folder.get(5, 17, 10), PNG)
        self.assertEqual(self.folder.get(5, 17, 11), JPG)
        self.assertIsNone(self.folder.get(5, 17, 12))
        self.assertIsNone(self.folder.get(6, 17, 10))

    def test_only_plain_integers(self):
        for bad in ((-1, 17, 10), ('5', 17, 10), (5, True, 10), (5, 17, 1.0), (5, 17, None)):
            self.assertIsNone(self.folder.get(*bad), bad)

    def test_too_big_or_empty_is_missing(self):
        with open(os.path.join(self.root, '5', '17', '12.png'), 'wb') as f:
            f.write(b'x' * 101)
        with open(os.path.join(self.root, '5', '17', '13.png'), 'wb') as f:
            pass
        self.assertIsNone(self.folder.get(5, 17, 12))
        self.assertIsNone(self.folder.get(5, 17, 13))

    def test_directory_named_like_a_tile_is_missing(self):
        os.makedirs(os.path.join(self.root, '5', '17', '14.png'))
        self.assertIsNone(self.folder.get(5, 17, 14))

    @unittest.skipUnless(hasattr(os, 'symlink'), 'no symlinks')
    def test_link_out_of_the_folder_is_missing(self):
        outside = os.path.join(self.tmp.name, 'secret.png')
        with open(outside, 'wb') as f:
            f.write(PNG)
        try:
            os.symlink(outside, os.path.join(self.root, '5', '17', '20.png'))
        except OSError:
            self.skipTest('symlink not allowed here')
        self.assertIsNone(self.folder.get(5, 17, 20))
        inside = os.path.join(self.root, '5', '17', '21.png')
        os.symlink(os.path.join(self.root, '5', '17', '10.png'), inside)
        self.assertEqual(self.folder.get(5, 17, 21), PNG)                 # a link inside the folder is fine

    def test_attribution_first_line_clean_and_cut(self):
        self.assertEqual(self.folder.attribution(), '')                   # no file
        with open(os.path.join(self.root, 'ATTRIBUTION.txt'), 'wb') as f:
            f.write(b'\xef\xbb\xbf\n  Karte: \xc2\xa9 Beispiel\x1b[31m-Mitwirkende  \nzweite Zeile\n')
        self.assertEqual(self.folder.attribution(), 'Karte: © Beispiel [31m-Mitwirkende')
        with open(os.path.join(self.root, 'ATTRIBUTION.txt'), 'wb') as f:
            f.write(b'A' * 1000)
        self.assertEqual(len(self.folder.attribution()), ATTRIBUTION_MAX)

    def test_missing_root(self):
        folder = TileFolder(os.path.join(self.tmp.name, 'nope'))
        self.assertFalse(folder.exists())
        self.assertIsNone(folder.get(1, 1, 1))
        self.assertEqual(folder.attribution(), '')

    def test_zoom_range_from_folder_names(self):
        """ PRIO 66 O3: (min, max) of the zoom folders; other names, files and big numbers ignored. """
        self.assertEqual(self.folder.zoom_range(), (5, 5))
        for name in ('12', '3', 'x', '99', '007', '1\n', '٣'):
            try:
                os.makedirs(os.path.join(self.root, name))
            except OSError:
                pass                                    # a name the file system does not take
        with open(os.path.join(self.root, '2'), 'wb') as f:
            f.write(b'file')
        self.assertEqual(self.folder.zoom_range(), (3, 12))
        self.assertIsNone(TileFolder(os.path.join(self.tmp.name, 'nope')).zoom_range())
        empty = os.path.join(self.tmp.name, 'empty')
        os.makedirs(empty)
        self.assertIsNone(TileFolder(empty).zoom_range())

    def test_default_root_under_data(self):
        self.assertTrue(default_root().replace('\\', '/').endswith('data/map_tiles_web'))


if __name__ == '__main__':
    unittest.main()
