import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""gui/MapView/tkMapView_override.py: tile threads must not create (or drop) Tk images.
The worker and pre-cache threads download PIL images only; PhotoImages are made in the Tk thread.
(Random deadlock before: PhotoImage.__del__ ran in a worker while the Tk thread waited in Thread.start.)"""
import threading
import unittest
from unittest import mock

from PIL import Image

from gui.MapView import tkMapView_override as mv
from gui.MapView.tkMapView_override import SafeTkinterMapView


class FakePhoto:
    """ImageTk.PhotoImage stand-in that records the thread it was made in."""
    made_in = []

    def __init__(self, image):
        self.image = image
        FakePhoto.made_in.append(threading.current_thread())


class FakeTile:
    def __init__(self):
        self.images = []

    def set_image(self, image):
        self.images.append(image)


def bare_map(zoom=5):
    """SafeTkinterMapView without Tk: only the attributes the tile code uses."""
    m = object.__new__(SafeTkinterMapView)
    m.running = True
    m.zoom = zoom
    m.tile_image_cache = {}
    m.image_load_queue_tasks = []
    m.image_load_queue_results = []
    m.empty_tile_image = 'EMPTY'
    m._pre_cached = mv.deque()
    m.pre_cache_position = (10, 20)
    m.last_pre_cache_position = None
    m._radius = 1
    return m


def run_in_thread(fn):
    t = threading.Thread(target=fn, name='tile-worker')
    t.start()
    t.join(5)
    return t


class TestTileThreads(unittest.TestCase):
    def setUp(self):
        FakePhoto.made_in = []
        patcher = mock.patch.object(mv.ImageTk, 'PhotoImage', FakePhoto)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_worker_downloads_only_tk_thread_makes_photos(self):
        m = bare_map()
        tiles = [FakeTile(), FakeTile()]
        m.image_load_queue_tasks = [((5, 1, 2), tiles[0]), ((5, 3, 4), tiles[1])]
        m._fetch_tile = lambda z, x, y, db_cursor=None: Image.new('RGB', (4, 4))
        run_in_thread(m._load_images_background)
        self.assertEqual(FakePhoto.made_in, [])                 # nothing Tk in the worker
        self.assertEqual(len(m.image_load_queue_results), 2)
        m._update_canvas_tile_images()                          # Tk thread
        self.assertEqual(len(FakePhoto.made_in), 2)
        self.assertTrue(all(t is threading.main_thread() for t in FakePhoto.made_in))
        self.assertTrue(all(isinstance(t.images[0], FakePhoto) for t in tiles))
        self.assertEqual(set(m.tile_image_cache), {'512', '534'})

    def test_cached_tile_is_not_touched_in_the_worker(self):
        m = bare_map()
        cached = object()
        m.tile_image_cache['512'] = cached
        tile = FakeTile()
        m.image_load_queue_tasks = [((5, 1, 2), tile)]
        m._fetch_tile = mock.Mock(side_effect=AssertionError('no download for a cached tile'))
        run_in_thread(m._load_images_background)
        self.assertEqual(m.image_load_queue_results, [((5, 1, 2), tile, None)])
        m._update_canvas_tile_images()
        self.assertEqual(tile.images, [cached])

    def test_failed_download_shows_the_empty_tile(self):
        m = bare_map()
        tile = FakeTile()
        m.image_load_queue_tasks = [((5, 1, 2), tile)]
        m._fetch_tile = lambda z, x, y, db_cursor=None: None
        run_in_thread(m._load_images_background)
        m._update_canvas_tile_images()
        self.assertEqual(tile.images, ['EMPTY'])
        self.assertEqual(m.tile_image_cache, {})

    def test_pre_cache_thread_downloads_only(self):
        m = bare_map()
        m._fetch_tile = lambda z, x, y, db_cursor=None: Image.new('RGB', (4, 4))
        run_in_thread(m._pre_cache)
        self.assertEqual(FakePhoto.made_in, [])
        self.assertTrue(m._pre_cached)
        n = len(m._pre_cached)
        m._convert_pre_cached(n=100)                            # Tk thread
        self.assertEqual(len(m.tile_image_cache), len({k for k in m.tile_image_cache}))
        self.assertTrue(m.tile_image_cache)
        self.assertTrue(all(t is threading.main_thread() for t in FakePhoto.made_in))

    def test_fetch_tile_makes_no_tk_image(self):
        m = bare_map()
        m.tile_server = 'https://tiles.invalid/{z}/{x}/{y}.png'
        m.overlay_tile_server = None
        m.tile_size = 4
        resp = mock.Mock(raw=None)
        resp.raise_for_status = lambda: None
        with mock.patch.object(mv.requests, 'get', return_value=resp), \
                mock.patch.object(mv.Image, 'open', return_value=Image.new('RGB', (4, 4))):
            image = m._fetch_tile(5, 1, 2)
        self.assertIsInstance(image, Image.Image)
        self.assertEqual(FakePhoto.made_in, [])
        self.assertEqual(m.tile_image_cache, {})


if __name__ == '__main__':
    unittest.main()
