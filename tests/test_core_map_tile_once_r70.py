import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""PRIO 101 N177.3 (before the Lagebild map): no tile is loaded twice - two maps (one shared disk cache), two
threads at the same time, and a restart (a new cache on the same folder) never ask the server again for a fresh
tile. Fake server and clock, temp folder (like test_core_map_tile_cache)."""
import shutil
import tempfile
import threading
import unittest

from core.map import tile_disk_cache as tdc
from log_assert import assert_no_logs
from test_core_map_tile_cache import UA, URL, Clock, FakeServer


class SlowServer(FakeServer):
    """the first request blocks until released, so a second thread asks while it runs"""
    def __init__(self):
        super().__init__()
        self.inside = threading.Event()
        self.release = threading.Event()

    def __call__(self, url, headers, timeout):
        self.inside.set()
        self.release.wait(5)
        return super().__call__(url, headers, timeout)


class TileOnceTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix='popt_tiles_')
        self.clock = Clock()

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def _cache(self, server, limit=10 * 1024 * 1024):
        return tdc.TileDiskCache(self.dir, limit, http_get=server, clock=self.clock)

    def _parallel(self, cache, server, n=3):
        out = []
        first = threading.Thread(target=lambda: out.append(cache.get(URL, 5, 1, 2, UA)))
        first.start()
        self.assertTrue(server.inside.wait(5))
        others = [threading.Thread(target=lambda: out.append(cache.get(URL, 5, 1, 2, UA))) for _ in range(n - 1)]
        for t in others:
            t.start()
        for _ in range(200):                    # the others are waiting for the running request
            if cache.stats['joined'] == n - 1:
                break
            threading.Event().wait(0.01)
        server.release.set()
        for t in [first] + others:
            t.join(5)
        return out

    def test_same_tile_at_the_same_time_one_request(self):
        server = SlowServer()
        cache = self._cache(server)
        with assert_no_logs(self, 'PoPT', 'WARNING'):
            out = self._parallel(cache, server)
        self.assertEqual(out, [b'PNG1'] * 3)
        self.assertEqual(len(server.calls), 1)
        self.assertEqual(cache.stats['joined'], 2)

    def test_cache_off_still_one_request_at_a_time(self):
        server = SlowServer()
        cache = self._cache(server, limit=0)
        out = self._parallel(cache, server, n=2)
        self.assertEqual((out, len(server.calls)), ([b'PNG1'] * 2, 1))

    def test_second_map_and_restart_take_the_disk(self):
        server = FakeServer()
        self.assertEqual(self._cache(server).get(URL, 5, 1, 2, UA), b'PNG1')
        server.fail = True                      # a request now would be counted and fail
        self.assertEqual(self._cache(server).get(URL, 5, 1, 2, UA), b'PNG1')     # restart: new index, same folder
        self.assertEqual(len(server.calls), 1)

    def test_after_the_request_the_next_get_is_a_hit(self):
        server = FakeServer()
        cache = self._cache(server)
        for _ in range(3):
            cache.get(URL, 5, 1, 2, UA)
        self.assertEqual((len(server.calls), cache.stats['hit']), (1, 2))
        self.assertEqual(cache._flight, {})

    def test_counter_check_other_tiles_are_not_joined(self):
        server = FakeServer()
        cache = self._cache(server)
        cache.get(URL, 5, 1, 2, UA)
        cache.get(URL, 5, 1, 3, UA)
        self.assertEqual((len(server.calls), cache.stats['joined']), (2, 0))


if __name__ == '__main__':
    unittest.main()
