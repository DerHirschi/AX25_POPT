import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
""" PRIO 66 O1 'mbtiles': map tiles from one MBTiles file the sysop put there (core/map/tile_mbtiles.py) -
read only, no host. The fixture is a small MBTiles file made here with sqlite3 (no file from outside). """
import os
import sqlite3
import tempfile
import unittest
from contextlib import ExitStack
from types import SimpleNamespace
from unittest.mock import patch

from core.map import tile_mbtiles
from core.map.tile_mbtiles import ATTRIBUTION_MAX, REOPEN_S, TileMBTiles, default_path

PNG = b'\x89PNG\r\n\x1a\n' + b'0' * 40
JPG = b'\xff\xd8\xff' + b'1' * 40


def make_mbtiles(path, tiles, metadata=None, views=False):
    """ Small MBTiles 1.3 file. tiles: {(z, x, y): bytes} in XYZ (as the page asks), stored in TMS rows.
    views: the deduplicated layout (map + images, 'tiles' is a view) as many tools write it. """
    db = sqlite3.connect(path)
    try:
        db.execute('CREATE TABLE metadata (name TEXT, value TEXT)')
        for name, value in (metadata or {}).items():
            db.execute('INSERT INTO metadata VALUES (?, ?)', (name, value))
        rows = [(z, x, (1 << z) - 1 - y, data) for (z, x, y), data in tiles.items()]
        if views:
            db.execute('CREATE TABLE map (zoom_level INTEGER, tile_column INTEGER, tile_row INTEGER, tile_id TEXT)')
            db.execute('CREATE TABLE images (tile_id TEXT, tile_data BLOB)')
            for n, (z, x, row, data) in enumerate(rows):
                db.execute('INSERT INTO map VALUES (?, ?, ?, ?)', (z, x, row, f't{n}'))
                db.execute('INSERT INTO images VALUES (?, ?)', (f't{n}', data))
            db.execute('CREATE VIEW tiles AS SELECT map.zoom_level AS zoom_level, map.tile_column AS tile_column, '
                       'map.tile_row AS tile_row, images.tile_data AS tile_data FROM map '
                       'JOIN images ON images.tile_id = map.tile_id')
        else:
            db.execute('CREATE TABLE tiles (zoom_level INTEGER, tile_column INTEGER, tile_row INTEGER, '
                       'tile_data BLOB)')
            db.executemany('INSERT INTO tiles VALUES (?, ?, ?, ?)', rows)
        db.commit()
    finally:
        db.close()


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


class TestTileMBTiles(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = os.path.join(self.tmp.name, 'map_tiles_web.mbtiles')
        make_mbtiles(self.path, {(5, 17, 10): PNG, (5, 17, 11): JPG, (6, 0, 0): PNG},
                     {'name': 'Beispiel', 'minzoom': '5', 'maxzoom': '6',
                      'attribution': '<a href="https://example.org/">&copy; Beispiel-Mitwirkende</a>\x1b[31m'})
        self.src = TileMBTiles(self.path, max_bytes=100)
        self.addCleanup(self.src.close)

    def test_reads_xyz_from_tms_rows(self):
        self.assertEqual(self.src.get(5, 17, 10), PNG)
        self.assertEqual(self.src.get(5, 17, 11), JPG)
        self.assertEqual(self.src.get(6, 0, 0), PNG)
        self.assertIsNone(self.src.get(5, 17, 12))
        self.assertIsNone(self.src.get(5, 17, 21))          # the TMS row of (5, 17, 10) as y: not the same tile
        self.assertIsNone(self.src.get(7, 17, 10))

    def test_deduplicated_layout_with_views(self):
        path = os.path.join(self.tmp.name, 'views.mbtiles')
        make_mbtiles(path, {(3, 2, 1): JPG}, {'minzoom': '3', 'maxzoom': '3'}, views=True)
        src = TileMBTiles(path)
        self.addCleanup(src.close)
        self.assertEqual(src.get(3, 2, 1), JPG)
        self.assertEqual(src.zoom_range(), (3, 3))

    def test_only_plain_integers_in_range(self):
        for bad in ((-1, 17, 10), ('5', 17, 10), (5, True, 10), (5, 17, 1.0), (5, 17, None), (5, 32, 0),
                    (5, 0, 32), (31, 0, 0)):
            self.assertIsNone(self.src.get(*bad), bad)

    def test_too_big_or_empty_is_missing(self):
        path = os.path.join(self.tmp.name, 'big.mbtiles')
        make_mbtiles(path, {(2, 0, 0): b'x' * 101, (2, 0, 1): b'', (2, 1, 0): PNG})
        src = TileMBTiles(path, max_bytes=100)
        self.addCleanup(src.close)
        self.assertIsNone(src.get(2, 0, 0))
        self.assertIsNone(src.get(2, 0, 1))
        self.assertEqual(src.get(2, 1, 0), PNG)

    def test_attribution_plain_text_cut(self):
        self.assertEqual(self.src.attribution(), '© Beispiel-Mitwirkende [31m')
        path = os.path.join(self.tmp.name, 'long.mbtiles')
        make_mbtiles(path, {}, {'attribution': 'A' * 500})
        src = TileMBTiles(path)
        self.addCleanup(src.close)
        self.assertEqual(len(src.attribution()), ATTRIBUTION_MAX)
        path2 = os.path.join(self.tmp.name, 'none.mbtiles')
        make_mbtiles(path2, {})
        src2 = TileMBTiles(path2)
        self.addCleanup(src2.close)
        self.assertEqual(src2.attribution(), '')

    def test_zoom_range_metadata_else_tiles(self):
        self.assertEqual(self.src.zoom_range(), (5, 6))
        for meta in ({}, {'minzoom': 'x', 'maxzoom': '9'}, {'minzoom': '2', 'maxzoom': '99'}):
            path = os.path.join(self.tmp.name, f'z{len(meta)}{meta.get("minzoom", "")}.mbtiles')
            make_mbtiles(path, {(4, 0, 0): PNG, (9, 1, 1): PNG}, meta)
            src = TileMBTiles(path)
            self.addCleanup(src.close)
            self.assertEqual(src.zoom_range(), (4, 9), meta)
        path = os.path.join(self.tmp.name, 'empty.mbtiles')
        make_mbtiles(path, {})
        src = TileMBTiles(path)
        self.addCleanup(src.close)
        self.assertIsNone(src.zoom_range())

    def test_read_only(self):
        with open(self.path, 'rb') as f:
            before = f.read()
        self.src.get(5, 17, 10)
        self.src.attribution()
        with self.assertRaises(sqlite3.Error):
            self.src._db.execute('DELETE FROM tiles')
        self.src.close()
        with open(self.path, 'rb') as f:
            self.assertEqual(f.read(), before)
        self.assertEqual(sorted(os.listdir(self.tmp.name)), ['map_tiles_web.mbtiles'])     # no journal, no -wal

    def test_missing_file_then_later_there(self):
        clock = Clock()
        path = os.path.join(self.tmp.name, 'later.mbtiles')
        src = TileMBTiles(path, clock=clock)
        self.addCleanup(src.close)
        self.assertFalse(src.exists())
        self.assertIsNone(src.get(5, 17, 10))
        self.assertFalse(src.readable())
        self.assertIsNone(src.zoom_range())
        self.assertEqual(src.attribution(), '')
        make_mbtiles(path, {(5, 17, 10): PNG})
        self.assertIsNone(src.get(5, 17, 10))               # not tried again at once
        clock.now += REOPEN_S + 1
        self.assertEqual(src.get(5, 17, 10), PNG)
        self.assertTrue(src.readable())

    def test_not_an_mbtiles_file(self):
        for name, content in (('text.mbtiles', b'no database ' * 100), ('empty.mbtiles', b'')):
            path = os.path.join(self.tmp.name, name)
            with open(path, 'wb') as f:
                f.write(content)
            src = TileMBTiles(path)
            self.addCleanup(src.close)
            self.assertTrue(src.exists())
            self.assertIsNone(src.get(5, 17, 10), name)
            self.assertFalse(src.readable(), name)
            self.assertIsNone(src.zoom_range(), name)
        path = os.path.join(self.tmp.name, 'other.sqlite')
        db = sqlite3.connect(path)
        db.execute('CREATE TABLE notes (t TEXT)')
        db.commit()
        db.close()
        src = TileMBTiles(path)
        self.addCleanup(src.close)
        self.assertFalse(src.readable())

    def test_query_error_drops_connection(self):
        clock = Clock()
        src = TileMBTiles(self.path, clock=clock)
        self.addCleanup(src.close)
        self.assertEqual(src.get(5, 17, 10), PNG)

        class Broken:
            def execute(self, *_a):
                raise sqlite3.OperationalError('disk')

            def close(self):
                pass
        src._db = Broken()
        self.assertIsNone(src.get(5, 17, 10))
        self.assertIsNone(src._db)
        clock.now += REOPEN_S + 1
        self.assertEqual(src.get(5, 17, 10), PNG)

    def endless(self, table):
        """ A hostile file: 'tiles' or 'metadata' is a view over a recursive CTE without end (SECURITY>WEB-21 S1). """
        path = os.path.join(self.tmp.name, f'endless_{table}.mbtiles')
        db = sqlite3.connect(path)
        endless = ('WITH RECURSIVE n(i) AS (SELECT 1 UNION ALL SELECT i + 1 FROM n) SELECT {} FROM n '
                   'WHERE i < 0')
        if table == 'tiles':
            db.execute('CREATE TABLE metadata (name TEXT, value TEXT)')
            db.execute('CREATE VIEW tiles AS ' + endless.format(
                'i AS zoom_level, i AS tile_column, i AS tile_row, x\'00\' AS tile_data'))
        else:
            make_mbtiles(path, {(1, 1, 1): PNG})
            db.execute('DROP TABLE metadata')
            db.execute('CREATE VIEW metadata AS ' + endless.format("'attribution' AS name, 'x' AS value"))
        db.commit()
        db.close()
        return path

    def stepping_clock(self):
        """ the brake's clock: every reading 0.1 s later, so the brake fires after a few progress steps however
        loaded the host is (KOORDINATION>GUI-166: no wall-time limit); .cut counts the cut-offs """
        clock = SimpleNamespace(now=1000.0, cut=0)

        def monotonic():
            clock.now += 0.1
            return clock.now
        brake = TileMBTiles._brake

        def counting_brake(src):
            stop = brake(src)
            clock.cut += bool(stop)
            return stop
        stack = ExitStack()
        stack.enter_context(patch.object(tile_mbtiles, 'time', SimpleNamespace(monotonic=monotonic)))
        stack.enter_context(patch.object(TileMBTiles, '_brake', counting_brake))
        self.addCleanup(stack.close)
        return clock

    def test_endless_view_is_cut_off(self):
        for table in ('tiles', 'metadata'):
            src = TileMBTiles(self.endless(table))
            self.addCleanup(src.close)
            clock = self.stepping_clock()
            with patch.object(tile_mbtiles, 'log_throttled'):
                if table == 'tiles':
                    self.assertIsNone(src.get(1, 1, 1))
                    self.assertFalse(src.readable())
                else:
                    self.assertEqual(src.attribution(), '')
                    self.assertIsNone(src.zoom_range())
                    self.assertIsNone(src.get(1, 1, 1))         # dropped with the connection, tried again later
            self.assertGreater(clock.cut, 0, table)             # the brake ended it, not the query
            self.assertIsNone(src._db)

    def test_hint_check_cut_off_too(self):
        from core.map.tile_source import source_info
        clock = self.stepping_clock()
        with patch.object(tile_mbtiles, 'log_throttled'):
            info = source_info('mbtiles', path=self.endless('tiles'))
        self.assertGreater(clock.cut, 0)                        # the brake ended it, not the query
        self.assertEqual((info['exists'], info['usable']), (True, False))

    def test_broken_file_warns_missing_does_not(self):
        path = os.path.join(self.tmp.name, 'broken.mbtiles')
        with open(path, 'wb') as f:
            f.write(b'no database' * 50)
        with patch.object(tile_mbtiles, 'log_throttled') as log:
            TileMBTiles(os.path.join(self.tmp.name, 'none.mbtiles')).get(1, 1, 1)
            log.assert_not_called()
            TileMBTiles(path).get(1, 1, 1)
        log.assert_called_once()
        self.assertIn('MBTiles file not usable (DatabaseError)', log.call_args[0][3])
        self.assertNotIn(self.tmp.name, log.call_args[0][3])

    def test_attribution_escaped_tags_removed_too(self):
        path = os.path.join(self.tmp.name, 'esc.mbtiles')
        make_mbtiles(path, {}, {'attribution': '&lt;b&gt;Karte&lt;/b&gt; &amp; Beispiel &#27;x'})
        src = TileMBTiles(path)
        self.addCleanup(src.close)
        self.assertEqual(src.attribution(), 'Karte & Beispiel x')

    def test_odd_path_characters(self):
        folder = os.path.join(self.tmp.name, 'a ?b#c%20')
        os.makedirs(folder)
        path = os.path.join(folder, 'x.mbtiles')
        make_mbtiles(path, {(1, 1, 1): PNG})
        src = TileMBTiles(path)
        self.addCleanup(src.close)
        self.assertEqual(src.get(1, 1, 1), PNG)

    def test_default_path_and_stdlib_only(self):
        self.assertTrue(default_path().endswith(os.path.join('data', 'map_tiles_web.mbtiles')))
        with open(tile_mbtiles.__file__, encoding='utf-8') as f:
            source = f.read()
        for word in ('urllib', 'http', 'socket', 'requests', 'tkinter'):
            self.assertNotIn(f'import {word}', source)


if __name__ == '__main__':
    unittest.main()
