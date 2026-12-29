import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""gui/MapView/tkMapView_override.py: tile threads must not create (or drop) Tk images.
The worker and pre-cache threads download PIL images only; PhotoImages are made in the Tk thread.
The threads live as long as the map; the tasker does not start threads (random deadlock before: a GC
in a freshly started thread ran tkinter Variable.__del__ while the Tk thread waited in Thread.start)."""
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
    m._pre_cached = mv.deque(maxlen=getattr(mv, 'PRE_CACHED_MAX', None))
    m.pre_cache_position = (10, 20)
    m.last_pre_cache_position = None
    m._radius = 1
    m._wake = threading.Condition()
    m._stop = threading.Event()
    m._image_load_thread_pool = []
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
        self.assertEqual(set(m.tile_image_cache), {'5/1/2', '5/3/4'})             # R82: tile_key, unique

    def test_cached_tile_is_not_touched_in_the_worker(self):
        m = bare_map()
        cached = object()
        m.tile_image_cache['5/1/2'] = cached                     # R82: tile_key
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
        cache = mock.Mock()
        cache.get.return_value = b'tile'
        with mock.patch.object(mv, 'shared_cache', return_value=cache), \
                mock.patch.object(mv.Image, 'open', return_value=Image.new('RGB', (4, 4))):
            image = m._fetch_tile(5, 1, 2)
        cache.get.assert_called_once_with(m.tile_server, 5, 1, 2, mv.USER_AGENT)
        self.assertIsInstance(image, Image.Image)
        self.assertEqual(FakePhoto.made_in, [])
        self.assertEqual(m.tile_image_cache, {})


class TestThreadLifetime(unittest.TestCase):
    def test_tasker_starts_no_thread_while_workers_live(self):
        m = bare_map()
        alive = mock.Mock(is_alive=lambda: True)
        m._image_load_thread_pool = [alive] * mv.TILE_WORKERS
        m.pre_cache_thread = alive
        m.image_load_queue_tasks = [((5, 1, 2), FakeTile())]
        with mock.patch.object(mv.threading, 'Thread', side_effect=AssertionError('Thread.start in Tk thread')):
            m._img_loader_task()
            self.assertFalse(m._pre_cache_task())

    def test_dead_worker_is_replaced(self):
        m = bare_map()
        m._image_load_thread_pool = [mock.Mock(is_alive=lambda: False)]
        started = []
        with mock.patch.object(mv.threading, 'Thread',
                               side_effect=lambda **kw: mock.Mock(start=lambda: started.append(kw['target']))):
            m._img_loader_task()
        self.assertEqual(len(started), mv.TILE_WORKERS)
        self.assertTrue(all(t == m._worker_loop for t in started))

    def test_worker_wakes_for_work_and_ends_on_destroy(self):
        m = bare_map()
        done = threading.Event()
        m._fetch_tile = lambda z, x, y, db_cursor=None: (done.set(), Image.new('RGB', (4, 4)))[1]
        worker = threading.Thread(target=m._worker_loop)
        worker.start()
        m.image_load_queue_tasks.append(((5, 1, 2), FakeTile()))
        with m._wake:
            m._wake.notify_all()
        self.assertTrue(done.wait(3), 'worker did not pick up the task')
        # what destroy() does for the threads
        m.running = False
        m._stop.set()
        with m._wake:
            m._wake.notify_all()
        worker.join(3)
        self.assertFalse(worker.is_alive())

    def test_pre_cache_loop_ends_on_stop(self):
        m = bare_map()
        m._fetch_tile = lambda z, x, y, db_cursor=None: None
        t = threading.Thread(target=m._pre_cache_loop)
        t.start()
        m.running = False
        m._stop.set()
        t.join(3)
        self.assertFalse(t.is_alive())



class TestPreCacheR46(unittest.TestCase):
    """ R46: with the MH window hidden the Tk thread takes no tiles; the pre-cache fetched and queued the same ring
        every 0.2 s (the radius never grew) into an endless deque - memory grew for days """

    def fetch_counts(self, rounds):
        m = bare_map()
        calls = []
        with mock.patch.object(SafeTkinterMapView, '_fetch_tile',
                               lambda _self, z, x, y, db_cursor=None: calls.append((z, x, y)) or Image.new('RGB', (2, 2))):
            for _ in range(rounds):
                m._pre_cache()
        return m, calls

    def test_each_position_fetched_once(self):
        m, calls = self.fetch_counts(rounds=50)            # 10 s of a hidden map
        self.assertEqual(len(calls), len(set(calls)))       # was the same ring again and again (and its corners twice)
        self.assertEqual(len(calls), 8)                     # ring 1 around the centre, once

    def test_new_position_fetches_again(self):
        m, calls = self.fetch_counts(rounds=3)
        n = len(calls)
        m.pre_cache_position = (11, 20)
        with mock.patch.object(SafeTkinterMapView, '_fetch_tile',
                               lambda _self, z, x, y, db_cursor=None: calls.append((z, x, y)) or Image.new('RGB', (2, 2))):
            m._pre_cache()
        self.assertGreater(len(calls), n)


if __name__ == '__main__':
    unittest.main()
