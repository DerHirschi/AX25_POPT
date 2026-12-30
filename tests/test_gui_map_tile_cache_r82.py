import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""R82 (KOORDINATION>GUI-288): the tile cache of the map (gui/MapView/tkMapView_override.py).
* The key f"{zoom}{x}{y}" of the library was not unique: z1/x12/y3 and z11/x2/y3 were both '1123', so the map could
  show the tile of another zoom level. Now tile_key(zoom, x, y) = 'zoom/x/y' everywhere the cache is read or written,
  also in get_tile_image_from_cache (the library's reading path).
* The pre-cache ring did not check the range: at the edge of the world it asked the tile server for x/y < 0 or
  >= 2**zoom. Now only tiles that exist (tile_valid).
No tile server, no Tk window: the methods run on a stand-in object."""
import inspect
import unittest
from types import SimpleNamespace as NS

try:
    from gui.MapView import tkMapView_override as ov
    WHY = ''
except ImportError as ex:           # tkintermapview: the test hosts have it
    ov = None
    WHY = f'map module not importable here: {ex}'


def view(zoom=1, centre=(0, 0)):
    fetched = []
    obj = NS(running=True, zoom=zoom, pre_cache_position=centre, last_pre_cache_position=None, _radius=1,
             tile_image_cache={}, fetched=fetched)
    obj._pre_fetch = lambda z, x, y, db_cursor=None: fetched.append((z, x, y))
    return obj


@unittest.skipIf(ov is None, WHY)
class TestKey(unittest.TestCase):
    def test_unique_where_the_old_key_was_not(self):
        self.assertEqual(f"{1}{12}{3}", f"{11}{2}{3}")                     # the old key: the same
        self.assertNotEqual(ov.tile_key(1, 12, 3), ov.tile_key(11, 2, 3))
        keys = {ov.tile_key(z, x, y) for z in range(4) for x in range(1 << z) for y in range(1 << z)}
        self.assertEqual(len(keys), sum(4 ** z for z in range(4)))

    def test_cache_read_with_the_new_key(self):
        obj = NS(tile_image_cache={ov.tile_key(11, 2, 3): 'photo-z11'})
        get = ov.SafeTkinterMapView.get_tile_image_from_cache
        self.assertEqual(get(obj, 11, 2, 3), 'photo-z11')
        self.assertIs(get(obj, 1, 12, 3), False)                           # not the tile of zoom 11

    def test_no_old_key_left_in_the_module(self):
        src = inspect.getsource(ov)
        self.assertNotIn('f"{zoom}{x}{y}"', src.replace('The library\'s f"{zoom}{x}{y}"', ''))

    def test_every_library_method_on_the_cache_is_ours(self):
        """ a method of TkinterMapView that reads or writes tile_image_cache with its own key must be overridden """
        from tkintermapview import TkinterMapView
        own = []
        for name, fnc in inspect.getmembers(TkinterMapView, inspect.isfunction):
            try:
                src = inspect.getsource(fnc)
            except (OSError, TypeError):
                continue
            if 'tile_image_cache' in src and '{zoom}{x}{y}' in src.replace(' ', ''):
                own.append(name)
        for name in own:
            self.assertIsNot(getattr(ov.SafeTkinterMapView, name), getattr(TkinterMapView, name), name)


@unittest.skipIf(ov is None, WHY)
class TestPreCache(unittest.TestCase):
    def test_valid_range(self):
        self.assertTrue(ov.tile_valid(0, 0, 0))
        self.assertFalse(ov.tile_valid(0, 1, 0))
        self.assertTrue(ov.tile_valid(3, 7, 7))
        for bad in ((3, 8, 0), (3, 0, 8), (3, -1, 0), (3, 0, -1), (-1, 0, 0)):
            self.assertFalse(ov.tile_valid(*bad), bad)

    def test_ring_at_the_corner_of_the_world(self):
        obj = view(zoom=1, centre=(0, 0))
        ov.SafeTkinterMapView._pre_cache(obj)
        self.assertEqual(sorted(obj.fetched), [(1, 0, 1), (1, 1, 0), (1, 1, 1)])      # no x/y < 0
        self.assertEqual(obj._radius, 2)

    def test_ring_in_the_middle_eight_tiles_once(self):
        obj = view(zoom=5, centre=(10, 10))
        ov.SafeTkinterMapView._pre_cache(obj)
        self.assertEqual(len(obj.fetched), 8)
        self.assertEqual(len(set(obj.fetched)), 8)                         # no corner twice
        self.assertNotIn((5, 10, 10), obj.fetched)

    def test_cached_tile_not_fetched_again_new_key(self):
        obj = view(zoom=5, centre=(10, 10))
        obj.tile_image_cache[ov.tile_key(5, 9, 9)] = 'photo'
        obj.tile_image_cache[f"{5}{9}{11}"] = 'old key'                    # an old key does not count
        ov.SafeTkinterMapView._pre_cache(obj)
        self.assertNotIn((5, 9, 9), obj.fetched)
        self.assertIn((5, 9, 11), obj.fetched)

    def test_pre_fetched_tile_goes_in_with_the_new_key(self):
        obj = NS(running=True, _pre_cached=[], _fetch_tile=lambda z, x, y, db_cursor=None: 'pil')
        ov.SafeTkinterMapView._pre_fetch(obj, 11, 2, 3)
        self.assertEqual(obj._pre_cached, [('11/2/3', 'pil')])


if __name__ == '__main__':
    unittest.main()
