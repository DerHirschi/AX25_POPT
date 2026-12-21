import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""PRIO 27: disk cache for map tiles (core/map/tile_disk_cache.py, before gui/MapView). Fake server and clock, temp folder."""
import os
import shutil
import tempfile
import threading
import unittest

from core.map import tile_disk_cache as tdc

URL = 'https://tile.example.test/{z}/{x}/{y}.png'
DAY = 24 * 3600
UA = 'PoPT-test'


class FakeServer:
    def __init__(self):
        self.calls = []
        self.reply = (200, {'ETag': '"v1"', 'Cache-Control': 'max-age=60'}, b'PNG1')
        self.fail = False

    def __call__(self, url, headers, timeout):
        self.calls.append((url, dict(headers)))
        if self.fail:
            raise OSError('network down')
        status, hdrs, body = self.reply
        if status == 200 and hdrs.get('ETag') and headers.get('If-None-Match') == hdrs.get('ETag'):
            return 304, {'Cache-Control': 'max-age=60'}, b''
        return status, hdrs, body


class Clock:
    def __init__(self):
        self.now = 1_000_000.0

    def __call__(self):
        return self.now


class Base(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix='popt_tiles_')
        self.server, self.clock = FakeServer(), Clock()
        self.cache = tdc.TileDiskCache(self.dir, 10 * 1024 * 1024, http_get=self.server, clock=self.clock)

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)


class TestExpiry(unittest.TestCase):
    def test_at_least_seven_days(self):
        self.assertEqual(tdc.expiry_of({'Cache-Control': 'max-age=60'}, 0), tdc.MIN_FRESH_S)
        self.assertEqual(tdc.expiry_of({}, 100), 100 + tdc.MIN_FRESH_S)

    def test_longer_max_age_and_expires(self):
        self.assertEqual(tdc.expiry_of({'cache-control': 'public, max-age=1209600'}, 0), 1209600)
        exp = 'Thu, 01 Jan 1970 00:00:00 GMT'
        self.assertEqual(tdc.expiry_of({'Expires': exp}, 0), tdc.MIN_FRESH_S)
        self.assertEqual(tdc.expiry_of({'Expires': 'garbage'}, 0), tdc.MIN_FRESH_S)

    def test_no_store_and_server_dir(self):
        self.assertTrue(tdc.no_store({'Cache-Control': 'no-store'}))
        self.assertFalse(tdc.no_store({'Cache-Control': 'max-age=1'}))
        name = tdc.server_dir_name('https://../evil/{z}')
        self.assertNotIn('/', name)
        self.assertNotEqual(tdc.server_dir_name(URL), tdc.server_dir_name(URL + '?b'))


class TestCache(Base):
    def test_second_get_comes_from_disk(self):
        self.assertEqual(self.cache.get(URL, 3, 4, 5, UA), b'PNG1')
        self.assertEqual(self.cache.get(URL, 3, 4, 5, UA), b'PNG1')
        self.assertEqual(len(self.server.calls), 1)
        self.assertEqual(self.server.calls[0][0], 'https://tile.example.test/3/4/5.png')
        self.assertEqual(self.server.calls[0][1]['User-Agent'], UA)
        fresh = tdc.TileDiskCache(self.dir, 10 * 1024 * 1024, http_get=self.server, clock=self.clock)
        self.assertEqual(fresh.get(URL, 3, 4, 5, UA), b'PNG1')          # survives a restart
        self.assertEqual(len(self.server.calls), 1)

    def test_expired_tile_is_revalidated(self):
        self.cache.get(URL, 1, 1, 1, UA)
        self.clock.now += 8 * DAY
        self.assertEqual(self.cache.get(URL, 1, 1, 1, UA), b'PNG1')
        self.assertEqual(self.server.calls[-1][1].get('If-None-Match'), '"v1"')
        self.assertEqual(self.cache.stats['revalidated'], 1)
        self.cache.get(URL, 1, 1, 1, UA)                                # fresh again for 7 days
        self.assertEqual(len(self.server.calls), 2)

    def test_changed_tile_replaces_the_old_one(self):
        self.cache.get(URL, 1, 1, 1, UA)
        self.clock.now += 8 * DAY
        self.server.reply = (200, {'ETag': '"v2"'}, b'PNG2')
        self.assertEqual(self.cache.get(URL, 1, 1, 1, UA), b'PNG2')
        self.assertEqual(self.cache.get(URL, 1, 1, 1, UA), b'PNG2')

    def test_stale_tile_when_offline_and_none_without_tile(self):
        self.cache.get(URL, 1, 1, 1, UA)
        self.clock.now += 8 * DAY
        self.server.fail = True
        self.assertEqual(self.cache.get(URL, 1, 1, 1, UA), b'PNG1')
        self.assertIsNone(self.cache.get(URL, 1, 2, 2, UA))
        self.server.fail = False
        self.server.reply = (404, {}, b'not found')
        self.assertIsNone(self.cache.get(URL, 1, 3, 3, UA))

    def test_no_store_is_not_written(self):
        self.server.reply = (200, {'Cache-Control': 'no-store'}, b'X')
        self.assertEqual(self.cache.get(URL, 1, 1, 1, UA), b'X')
        self.cache.get(URL, 1, 1, 1, UA)
        self.assertEqual(len(self.server.calls), 2)
        self.assertEqual(self.cache.size(), 0)

    def test_limit_zero_means_no_disk_cache(self):
        cache = tdc.TileDiskCache(self.dir, 0, http_get=self.server, clock=self.clock)
        cache.get(URL, 1, 1, 1, UA)
        cache.get(URL, 1, 1, 1, UA)
        self.assertEqual(len(self.server.calls), 2)
        self.assertEqual(os.listdir(self.dir), [])


class TestLru(Base):
    def test_oldest_tiles_go_first(self):
        self.server.reply = (200, {}, b'x' * 1000)
        meta = len(b'{"expires": 0.0, "etag": "", "last_modified": ""}') + 20
        cache = tdc.TileDiskCache(self.dir, 3 * (1000 + meta), http_get=self.server, clock=self.clock)
        for i in range(3):
            cache.get(URL, 1, i, 0, UA)
            self.clock.now += 2 * tdc.TOUCH_S
        cache.get(URL, 1, 0, 0, UA)                     # tile 0 used again: now newest
        self.clock.now += 2 * tdc.TOUCH_S
        cache.get(URL, 1, 3, 0, UA)                     # over the limit
        self.assertGreater(cache.stats['evicted'], 0)
        self.assertLessEqual(cache.size(), cache.limit)
        calls = len(self.server.calls)
        cache.get(URL, 1, 0, 0, UA)
        self.assertEqual(len(self.server.calls), calls)         # kept
        cache.get(URL, 1, 1, 0, UA)
        self.assertEqual(len(self.server.calls), calls + 1)     # evicted (least recently used)

    def test_index_from_disk_and_tmp_leftovers(self):
        self.cache.get(URL, 1, 1, 1, UA)
        folder = os.path.dirname(self.cache._path(URL, 1, 1, 1))
        with open(os.path.join(folder, 'x.img.1.tmp'), 'wb') as f:
            f.write(b'junk')
        fresh = tdc.TileDiskCache(self.dir, 10 * 1024 * 1024, http_get=self.server, clock=self.clock)
        self.assertGreater(fresh.size(), 0)
        self.assertFalse(any(n.endswith('.tmp') for n in os.listdir(folder)))


class TestQuietPaths(Base):
    """ AP-10: the two quiet excepts - missing meta file counts the image alone; a file that cannot be
    removed is logged (throttled DEBUG), a file already gone is not. """
    def test_tile_without_meta_counts_image(self):
        self.cache.get(URL, 1, 1, 1, UA)
        img = self.cache._path(URL, 1, 1, 1)
        os.remove(self.cache._meta_path(img))
        fresh = tdc.TileDiskCache(self.dir, 10 * 1024 * 1024, http_get=self.server, clock=self.clock)
        self.assertEqual(fresh.size(), os.path.getsize(img))

    def test_remove_gone_quiet_other_error_logged(self):
        from unittest import mock
        img = os.path.join(self.dir, 'gone.img')
        with mock.patch('core.map.tile_disk_cache.log_throttled') as logged:
            self.cache._remove(img)                         # neither file there: quiet
        logged.assert_not_called()
        with mock.patch('core.map.tile_disk_cache.os.remove', side_effect=PermissionError('ro')), \
                mock.patch('core.map.tile_disk_cache.log_throttled') as logged:
            self.cache._remove(img)
        self.assertEqual(logged.call_count, 2)
        self.assertIn('not removed (PermissionError)', logged.call_args[0][3])


class TestThreads(Base):
    def test_parallel_gets(self):
        errors = []

        def work(n):
            try:
                for i in range(20):
                    self.assertEqual(self.cache.get(URL, 2, i % 5, n % 3, UA), b'PNG1')
            except Exception as e:      # noqa: BLE001
                errors.append(e)
        threads = [threading.Thread(target=work, args=(n,)) for n in range(8)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(errors, [])
        self.assertLessEqual(len({c[0] for c in self.server.calls}), 15)


class TestShared(unittest.TestCase):
    def test_limit_from_config(self):
        from unittest.mock import patch
        saved = tdc._shared['cache']
        tdc._shared['cache'] = None
        try:
            with patch('cfg.popt_config.POPT_CFG.get_guiPARM_main_param_by_key', return_value=7):
                cache = tdc.shared_cache()
            self.assertEqual(cache.limit, 7 * 1024 * 1024)
            self.assertIs(tdc.shared_cache(), cache)
            self.assertTrue(cache.root.endswith('map_tiles'))
        finally:
            tdc._shared['cache'] = saved


class TestMovedModule(unittest.TestCase):
    """ PRIO 66: the old name gui.MapView.tile_disk_cache is the same module object as core.map.tile_disk_cache,
    so the one shared cache stays one (GUI map and web map). """
    def test_old_name_same_module(self):
        import importlib
        old = importlib.import_module('gui.MapView.tile_disk_cache')
        self.assertIs(old, tdc)
        self.assertIs(old.shared_cache, tdc.shared_cache)
        from gui.MapView.tile_disk_cache import shared_cache
        self.assertIs(shared_cache, tdc.shared_cache)


if __name__ == '__main__':
    unittest.main()
