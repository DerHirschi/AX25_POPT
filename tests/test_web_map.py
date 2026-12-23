""" APRS map on the BBS page (PRIO 66, K1): cleaning, box, symbols, HTTP, switch. """
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)

import json
import os
import tempfile
import unittest
from types import SimpleNamespace

from cfg import log_helpers
from web import api_map
from web.api_map import clean_item, clean_own, in_bbox, load_icons, parse_bbox
from web.auth import STATE_FULL

ICONS = {'0-01.png': b'\x89PNG-a', '1-30.png': b'\x89PNG-b'}


def raw(**kw):
    item = {'id': 'MD1ABC-9', 'kind': 'station', 'lat': 52.5, 'lon': 13.4, 'icon': '0-01.png', 'overlay': None,
            'last': 1766300000.0, 'via': 'rf', 'course': 90, 'speed': 12.5, 'alt': None, 'wx': None,
            'comment': 'hallo'}
    item.update(kw)
    return item


class TestClean(unittest.TestCase):
    def test_whitelisted_fields_only(self):
        item = clean_item(raw(path='WIDE1-1', port='ax0', secret='x'), ICONS)
        self.assertEqual(set(item), {'id', 'kind', 'lat', 'lon', 'icon', 'overlay', 'last', 'via', 'comment',
                                     'course', 'speed', 'alt'})
        self.assertEqual((item['lat'], item['lon'], item['course']), (52.5, 13.4, 90.0))

    def test_hostile_texts_cleaned_and_cut(self):
        item = clean_item(raw(id='MD1\x1b[2JABC\n', comment='a\x1b]0;x\x07b\r\n' + 'z' * 500), ICONS)
        self.assertEqual(item['id'], 'MD1[2JABC')
        self.assertNotIn('\x1b', item['comment'])
        self.assertNotIn('\n', item['comment'])
        self.assertEqual(len(item['comment']), api_map.COMMENT_MAX)

    def test_numbers_checked(self):
        for bad in (float('nan'), float('inf'), True, '52.5', None, 91, -91):
            self.assertIsNone(clean_item(raw(lat=bad), ICONS), bad)
        self.assertIsNone(clean_item(raw(lon=181), ICONS))
        self.assertIsNone(clean_item(raw(lat=0, lon=0), ICONS))          # no position
        item = clean_item(raw(speed=float('nan'), course=True), ICONS)
        self.assertEqual((item['speed'], item['course']), (None, None))

    def test_kind_icon_overlay_via(self):
        self.assertIsNone(clean_item(raw(kind='message'), ICONS))
        self.assertIsNone(clean_item(raw(id=''), ICONS))
        self.assertIsNone(clean_item(raw(icon='../../etc/passwd'), ICONS)['icon'])
        self.assertIsNone(clean_item(raw(icon='9-99.png'), ICONS)['icon'])         # not in the whitelist
        self.assertEqual(clean_item(raw(overlay='D'), ICONS)['overlay'], 'D')
        for bad in ('d', '##', '<', 1):
            self.assertIsNone(clean_item(raw(overlay=bad), ICONS)['overlay'])
        self.assertEqual(clean_item(raw(via='is'), ICONS)['via'], 'is')
        self.assertEqual(clean_item(raw(via='xyz'), ICONS)['via'], 'rf')

    def test_reporter_only_objects_wx_numbers(self):
        self.assertNotIn('reporter', clean_item(raw(reporter='MD2X'), ICONS))
        obj = clean_item(raw(kind='object', id='FIELDDAY', reporter='MD2X\x07'), ICONS)
        self.assertEqual(obj['reporter'], 'MD2X')
        wx = clean_item(raw(kind='wx', wx={'temp': 12.3, 'wind': 'stark', 'hum': float('nan'), 'evil': 1}), ICONS)['wx']
        self.assertEqual(wx, {'temp': 12.3, 'wind': None, 'gust': None, 'dir': None, 'rain_1h': None, 'press': None,
                              'hum': None})

    def test_own(self):
        self.assertEqual(clean_own({'call': 'MD1NOD', 'lat': 50.1, 'lon': 8.6, 'icon': '1-30.png'}, ICONS),
                         {'call': 'MD1NOD', 'lat': 50.1, 'lon': 8.6, 'icon': '1-30.png'})
        self.assertIsNone(clean_own({'call': 'MD1NOD', 'lat': 'x', 'lon': 8.6}, ICONS))
        self.assertIsNone(clean_own(None, ICONS))


class TestBox(unittest.TestCase):
    def test_parse(self):
        self.assertEqual(parse_bbox('50,5,55,15.5'), (50.0, 5.0, 55.0, 15.5))
        for bad in ('', '1,2,3', '55,5,50,15', '50,5,55,200', 'nan,5,55,15', 'a,b,c,d', '1,' * 50, None, '50,5,95,15'):
            self.assertIsNone(parse_bbox(bad), bad)

    def test_date_line(self):
        box = parse_bbox('-20,170,0,-170')                  # west > east: over the date line
        self.assertTrue(in_bbox(-10, 175, box))
        self.assertTrue(in_bbox(-10, -175, box))
        self.assertFalse(in_bbox(-10, 0, box))
        self.assertTrue(in_bbox(1, 2, None))


class TestIcons(unittest.TestCase):
    def test_only_plain_names_regular_files_small(self):
        with tempfile.TemporaryDirectory() as root:
            for name, size in (('0-01.png', 10), ('1-95.png', 10), ('x.png', 10), ('0-1.png', 10),
                               ('2-03.png', api_map.ICON_MAX_BYTES + 1), ('0-02.PNG', 10)):
                with open(os.path.join(root, name), 'wb') as f:
                    f.write(b'p' * size)
            os.symlink(os.path.join(root, '0-01.png'), os.path.join(root, '0-03.png'))
            self.assertEqual(sorted(load_icons(root)), ['0-01.png', '1-95.png'])

    def test_missing_dir_logged_empty(self):
        log_helpers._THROTTLE.reset()
        with self.assertLogs('PoPT', level='WARNING'):
            self.assertEqual(load_icons('/nonexistent/popt-test-icons'), {})

    def test_real_icon_set_loads(self):
        icons = load_icons()
        self.assertIn('0-01.png', icons)
        self.assertGreater(len(icons), 150)


class TestMapHttp(unittest.TestCase):
    """ /api/map/* over a real BBS listener. """
    def setUp(self):
        import http.client
        from tests import test_web_register as tr
        from tests.test_web_server import FakeSec, LOCAL, make_hook
        from web import register
        from web.api_bbs import install_bbs_api
        from web.server import WebListener
        p = tr.fast_hash()
        p.start()
        self.addCleanup(p.stop)
        self.addCleanup(register.set_active, None)
        log_helpers._THROTTLE.reset()
        self.sec = FakeSec()
        self.listener = WebListener('bbs', {'enabled': True, 'host': LOCAL}, security=make_hook('bbs', self.sec))
        self.listener.cfg['port'] = 0
        self.api = install_bbs_api(self.listener, tr.MemAccounts())
        self.calls = []
        self.answer = {'enabled': True, 'own': {'call': 'MD1NOD', 'lat': 50.1, 'lon': 8.6, 'icon': None},
                       'items': [raw(), raw(id='MD2ABC', lat=-10, lon=175, via='is')], 'truncated': False}
        self.map = api_map.install_map_api(self.listener, self.snapshot, 90, icons=ICONS)
        self.clock = [100.0]
        self.map._clock = lambda: self.clock[0]
        self.assertEqual(self.listener.start(), '')
        self.addCleanup(self.listener.stop)
        self.host = f'127.0.0.1:{self.listener.address[1]}'
        self.c = http.client.HTTPConnection(LOCAL, self.listener.address[1], timeout=5)
        self.addCleanup(self.c.close)
        self.tr = tr
        reg = self.api.registrations
        tr.box_web('MD1ABC', reg.start('MD1ABC', tr.PW, True, '192.0.2.1')[2])     # stays 'limited' (read only)

    def snapshot(self, bbox, max_age_s, limit):
        self.calls.append((bbox, max_age_s, limit))
        if isinstance(self.answer, Exception):
            raise self.answer
        return self.answer

    def req(self, path, cookie=''):
        headers = {'Host': self.host}
        if cookie:
            headers['Cookie'] = cookie
        self.c.request('GET', path, headers=headers)
        r = self.c.getresponse()
        body = r.read()
        return r.status, body, dict(r.getheaders())

    def login(self):
        self.c.request('GET', '/api/session', headers={'Host': self.host})
        r = self.c.getresponse()
        data, cookie = json.loads(r.read()), r.getheader('Set-Cookie').split(';')[0]
        body = json.dumps({'call': 'MD1ABC', 'password': self.tr.PW}).encode()
        self.c.request('POST', '/api/login', body=body, headers={'Host': self.host, 'Cookie': cookie,
                                                                  'X-CSRF': data['csrf']})
        r = self.c.getresponse()
        r.read()
        return r.getheader('Set-Cookie').split(';')[0]

    def test_anonymous_refused(self):
        self.assertEqual(self.req('/api/map/items')[0], 401)
        self.assertEqual(self.req('/api/map/icon?f=0-01.png')[0], 401)
        self.assertEqual(self.calls, [])

    def test_read_only_account_sees_map(self):
        cookie = self.login()
        status, body, _ = self.req('/api/map/items', cookie)
        self.assertEqual(status, 200)
        data = json.loads(body)
        self.assertEqual([i['id'] for i in data['items']], ['MD1ABC-9', 'MD2ABC'])
        self.assertEqual(data['own']['call'], 'MD1NOD')
        self.assertEqual((data['enabled'], data['truncated'], data['max_age_min']), (True, False, 90))
        self.assertEqual(self.calls, [(None, 90 * 60, api_map.SNAPSHOT_MAX)])

    def test_box_cut_here(self):
        cookie = self.login()
        data = json.loads(self.req('/api/map/items?bbox=50,10,55,15', cookie)[1])
        self.assertEqual([i['id'] for i in data['items']], ['MD1ABC-9'])
        data = json.loads(self.req('/api/map/items?bbox=-20,170,0,-170', cookie)[1])
        self.assertEqual([i['id'] for i in data['items']], ['MD2ABC'])

    def test_snapshot_shared_for_ttl(self):
        cookie = self.login()
        for _ in range(3):
            self.req('/api/map/items', cookie)
        self.assertEqual(len(self.calls), 1)
        self.clock[0] += api_map.SNAPSHOT_TTL + 0.1
        self.req('/api/map/items', cookie)
        self.assertEqual(len(self.calls), 2)

    def test_error_fail_closed_503_logged(self):
        cookie = self.login()
        self.answer = RuntimeError('store broken')
        with self.assertLogs('PoPT', level='ERROR') as logs:
            status, body, _ = self.req('/api/map/items', cookie)
        self.assertEqual(status, 503)
        self.assertNotIn(b'MD1ABC-9', body)
        self.assertIn('APRS data not available (RuntimeError)', '\n'.join(logs.output))
        self.answer = ['no', 'dict']
        self.clock[0] += 10
        with self.assertLogs('PoPT', level='ERROR'):
            self.assertEqual(self.req('/api/map/items', cookie)[0], 503)

    def test_aprs_off_or_missing(self):
        cookie = self.login()
        self.answer = None                                  # APRSmain without map_snapshot (yet)
        data = json.loads(self.req('/api/map/items', cookie)[1])
        self.assertEqual((data['enabled'], data['items'], data['own']), (False, [], None))
        self.answer = {'enabled': False, 'own': None, 'items': [], 'truncated': False}
        self.clock[0] += 10
        self.assertIs(json.loads(self.req('/api/map/items', cookie)[1])['enabled'], False)

    def test_truncated(self):
        cookie = self.login()
        self.answer = dict(self.answer, items=[raw(id=f'MD{i}X', lat=50 + i / 10000) for i in range(api_map.ITEMS_MAX + 5)])
        data = json.loads(self.req('/api/map/items', cookie)[1])
        self.assertEqual(len(data['items']), api_map.ITEMS_MAX)
        self.assertIs(data['truncated'], True)

    def test_audit_once_per_session_no_positions_in_log(self):
        cookie = self.login()
        with self.assertLogs('PoPT', level='DEBUG') as logs:
            self.req('/api/map/items', cookie)
            self.req('/api/map/items', cookie)
            import logging
            logging.getLogger('PoPT').debug('marker')
        audits = [c for c in self.sec.names('audit') if c[1][1] == 'web_map_open']
        self.assertEqual(len(audits), 1)
        self.assertEqual(audits[0][2]['call'], 'MD1ABC')
        text = '\n'.join(logs.output)
        self.assertNotIn('52.5', text)
        self.assertNotIn('MD2ABC', text)

    def test_icon_whitelist(self):
        cookie = self.login()
        status, body, headers = self.req('/api/map/icon?f=0-01.png', cookie)
        self.assertEqual((status, body, headers['Content-Type']), (200, ICONS['0-01.png'], 'image/png'))
        self.assertIn('max-age=604800', headers['Cache-Control'])
        for bad in ('../0-01.png', '0-01.png%00', '9-99.png', '', 'x.png', '%2e%2e%2fweb%2fapi_map.py'):
            self.assertEqual(self.req('/api/map/icon?f=' + bad, cookie)[0], 404, bad)


PNG = b'\x89PNG\r\n\x1a\n' + b'tile'
JPG = b'\xff\xd8\xff\xe0' + b'tile'


def tile_cache(root, tiles=(), limit=1024 * 1024):
    """ Real TileDiskCache in root, filled with tiles ((z, x, y, bytes), ...); the server must never be asked. """
    from core.map.tile_disk_cache import TileDiskCache

    def no_network(url, headers, timeout):
        raise AssertionError('the web map must never ask the tile server')
    cache = TileDiskCache(root, limit, http_get=no_network, clock=lambda: 1000.0)
    for z, x, y, data in tiles:
        cache._write(cache._path(api_map.TILE_TEMPLATE, z, x, y), data, {'expires': 0}, 1000.0)
    return cache


class TestPeek(unittest.TestCase):
    """ K2: peek reads the disk only - expired tiles too, never the network. """
    def test_disk_only(self):
        with tempfile.TemporaryDirectory() as root:
            cache = tile_cache(root, [(5, 3, 4, PNG)])
            self.assertEqual(cache.peek(api_map.TILE_TEMPLATE, 5, 3, 4), PNG)        # expired, still served
            self.assertIsNone(cache.peek(api_map.TILE_TEMPLATE, 5, 3, 5))             # missing: no fetch
            self.assertEqual(cache.stats['fetched'] + cache.stats['failed'], 0)

    def test_cache_off(self):
        with tempfile.TemporaryDirectory() as root:
            cache = tile_cache(root, [(5, 3, 4, PNG)])
            cache.limit = 0
            self.assertIsNone(cache.peek(api_map.TILE_TEMPLATE, 5, 3, 4))

    def test_same_folder_as_gui_map(self):
        """ The GUI map uses the tkintermapview default template; same template, same folder. """
        self.assertEqual(api_map.TILE_TEMPLATE, 'https://tile.openstreetmap.org/{z}/{x}/{y}.png')


class TestTileHttp(TestMapHttp):
    """ /api/map/tile with web.bbs.map_tiles 'cache'. """
    def setUp(self):
        super().setUp()
        self.root = tempfile.mkdtemp()
        self.addCleanup(__import__('shutil').rmtree, self.root, True)
        self.cache = tile_cache(self.root, [(5, 16, 10, PNG), (6, 1, 2, JPG), (7, 0, 0, b'GIF89a-not-allowed')])
        self.listener.stop()
        from tests.test_web_server import make_hook
        from web.api_bbs import install_bbs_api
        from web.server import WebListener
        import http.client
        self.listener = WebListener('bbs', {'enabled': True, 'host': '127.0.0.1'}, security=make_hook('bbs', self.sec))
        self.listener.cfg['port'] = 0
        self.api = install_bbs_api(self.listener, self.tr.MemAccounts())
        self.cache_error = None
        self.map = api_map.MapApi(self.listener, self.snapshot, 90, icons=ICONS, tiles='cache', get_cache=self.get_cache)
        self.map._clock = lambda: self.clock[0]
        self.assertEqual(self.listener.start(), '')
        self.addCleanup(self.listener.stop)
        self.host = f'127.0.0.1:{self.listener.address[1]}'
        self.c = http.client.HTTPConnection('127.0.0.1', self.listener.address[1], timeout=5)
        self.addCleanup(self.c.close)
        reg = self.api.registrations
        self.tr.box_web('MD1ABC', reg.start('MD1ABC', self.tr.PW, True, '192.0.2.1')[2])

    def get_cache(self):
        if self.cache_error:
            raise self.cache_error
        return self.cache

    def test_tile_from_disk(self):
        cookie = self.login()
        status, body, headers = self.req('/api/map/tile?z=5&x=16&y=10', cookie)
        self.assertEqual((status, body, headers['Content-Type']), (200, PNG, 'image/png'))
        self.assertIn('max-age=604800', headers['Cache-Control'])
        status, body, headers = self.req('/api/map/tile?z=6&x=1&y=2', cookie)
        self.assertEqual((status, headers['Content-Type']), (200, 'image/jpeg'))

    def test_missing_or_unknown_type_404(self):
        cookie = self.login()
        self.assertEqual(self.req('/api/map/tile?z=5&x=16&y=11', cookie)[0], 404)
        self.assertEqual(self.req('/api/map/tile?z=7&x=0&y=0', cookie)[0], 404)            # not PNG/JPEG

    def test_bad_coordinates_400(self):
        cookie = self.login()
        for q in ('z=19&x=0&y=0', 'z=5&x=32&y=0', 'z=5&x=0&y=32', 'z=-1&x=0&y=0', 'z=5&x=%2B1&y=0', 'z=5&x=1e1&y=0',
                  'z=5&x=+1&y=0', 'z=5&x=1', 'z=5&x=../../etc&y=0', 'z=5&x=0000001&y=0', ''):
            self.assertEqual(self.req('/api/map/tile?' + q, cookie)[0], 400, q)

    def test_anonymous_refused(self):
        self.assertEqual(self.req('/api/map/tile?z=5&x=16&y=10')[0], 401)

    def test_cache_error_404_logged(self):
        cookie = self.login()
        self.cache_error = OSError('disk gone')
        with self.assertLogs('PoPT', level='ERROR') as logs:
            self.assertEqual(self.req('/api/map/tile?z=5&x=16&y=10', cookie)[0], 404)
        self.assertIn('tile cache not readable (OSError)', '\n'.join(logs.output))

    def test_rate_per_session_not_reported(self):
        cookie = self.login()
        codes = [self.req('/api/map/tile?z=5&x=16&y=10', cookie)[0] for _ in range(api_map.TILE_BURST + 3)]
        self.assertEqual(codes[:api_map.TILE_BURST], [200] * api_map.TILE_BURST)
        self.assertEqual(codes[-1], 429)
        self.assertEqual(self.sec.reports('http_bad'), [])                  # panning is no attack
        self.clock[0] += 1.0                                                # refill: TILE_RATE per second
        self.assertEqual(self.req('/api/map/tile?z=5&x=16&y=10', cookie)[0], 200)

    def test_items_tell_the_page(self):
        cookie = self.login()
        data = json.loads(self.req('/api/map/items', cookie)[1])
        self.assertEqual((data['tiles'], data['attribution']), ('cache', api_map.TILE_ATTRIBUTION))


class FakeCache:
    """ peek/get like TileDiskCache; get records the call and the user agent. """
    def __init__(self, stored=None):
        self.stored = dict(stored or {})
        self.gets = []
        self.block = None

    def peek(self, template, z, x, y):
        return self.stored.get((z, x, y))

    def get(self, template, z, x, y, user_agent):
        self.gets.append((template, z, x, y, user_agent))
        if self.block:
            self.block.wait(5)
        self.stored[(z, x, y)] = PNG
        return PNG


class TestFolder(unittest.TestCase):
    """ 'folder': tiles the sysop put into data/map_tiles_web - never the disk cache, never a request. """
    def make(self, folder=None, get_folder=None):
        self.cache = FakeCache({(5, 1, 1): JPG})
        self.folder = folder or SimpleNamespace(get=lambda z, x, y: PNG if (z, x, y) == (6, 3, 4) else None,
                                                attribution=lambda: 'Kacheln: Beispiel-Mitwirkende', exists=lambda: True)
        return api_map.MapApi(SimpleNamespace(app=SimpleNamespace(route=lambda *a, **k: None)), lambda *a: None,
                              icons=ICONS, tiles='folder', get_cache=lambda: self.cache,
                              get_folder=get_folder or (lambda: self.folder))

    def req(self, api, z, x, y):
        return api.tile(SimpleNamespace(query=f'z={z}&x={x}&y={y}', session=SimpleNamespace(data={})))

    def test_tiles_from_the_folder_only(self):
        api = self.make()
        resp = self.req(api, 6, 3, 4)
        self.assertEqual((resp.status, resp.body, resp.ctype), (200, PNG, 'image/png'))
        self.assertEqual(self.req(api, 5, 1, 1).status, 404)               # the disk cache is not asked
        self.assertEqual(self.req(api, 7, 3, 4).status, 404)
        self.assertEqual(self.cache.gets, [])
        self.assertEqual(api.attribution, 'Kacheln: Beispiel-Mitwirkende')

    def test_bad_file_content_is_missing(self):
        api = self.make(SimpleNamespace(get=lambda z, x, y: b'GIF89a', attribution=lambda: '', exists=lambda: True))
        self.assertEqual(self.req(api, 6, 3, 4).status, 404)
        self.assertEqual(api.attribution, '')

    def test_folder_broken_means_grid(self):
        def broken():
            raise OSError('x')
        with self.assertLogs('PoPT', level='WARNING') as logs:
            api = self.make(get_folder=broken)
        self.assertIn('tile folder not usable', '\n'.join(logs.output))
        self.assertEqual(self.req(api, 6, 3, 4).status, 404)

    def test_folder_read_throws_refuses(self):
        def get(z, x, y):
            raise RuntimeError('disk')
        api = self.make(SimpleNamespace(get=get, attribution=lambda: '', exists=lambda: True))
        with self.assertLogs('PoPT', level='ERROR'):
            self.assertEqual(self.req(api, 6, 3, 4).status, 404)

    def test_real_folder(self):
        import os
        from core.map.tile_folder import TileFolder
        root = tempfile.mkdtemp()
        self.addCleanup(__import__('shutil').rmtree, root, True)
        os.makedirs(os.path.join(root, '6', '3'))
        with open(os.path.join(root, '6', '3', '4.png'), 'wb') as f:
            f.write(PNG)
        api = self.make(TileFolder(root))
        self.assertEqual(self.req(api, 6, 3, 4).body, PNG)
        self.assertEqual(api.attribution, '')

    def test_choice_in_config_and_schema(self):
        from cfg.web_cfg import CHOICES
        from cfg.schema.web import ENTRIES
        self.assertIn('folder', CHOICES['map_tiles'])
        entry = [e for e in ENTRIES if e['path'] == 'web.bbs.map_tiles'][0]
        self.assertIn('folder', [c[0] for c in entry['choices']])
        self.assertIn('folder', api_map.TILE_MODES)


class TestMBTiles(unittest.TestCase):
    """ O1 'mbtiles': one MBTiles file the sysop put there, read only - never the disk cache, never a request.
    O3: the page zooms no further than the offline source has tiles. """
    def make(self, source=None, get_mbtiles=None, tiles='mbtiles', get_folder=None):
        self.cache = FakeCache({(5, 1, 1): JPG})
        self.source = source or SimpleNamespace(get=lambda z, x, y: PNG if (z, x, y) == (6, 3, 4) else None,
                                                attribution=lambda: 'Kacheln: Beispiel', exists=lambda: True,
                                                zoom_range=lambda: (4, 12))
        return api_map.MapApi(SimpleNamespace(app=SimpleNamespace(route=lambda *a, **k: None)), lambda *a: None,
                              icons=ICONS, tiles=tiles, get_cache=lambda: self.cache,
                              get_mbtiles=get_mbtiles or (lambda: self.source),
                              get_folder=get_folder or (lambda: self.source))

    def req(self, api, z, x, y):
        return api.tile(SimpleNamespace(query=f'z={z}&x={x}&y={y}', session=SimpleNamespace(data={})))

    def test_tiles_from_the_file_only(self):
        api = self.make()
        resp = self.req(api, 6, 3, 4)
        self.assertEqual((resp.status, resp.body, resp.ctype), (200, PNG, 'image/png'))
        self.assertEqual(self.req(api, 5, 1, 1).status, 404)               # the disk cache is not asked
        self.assertEqual(self.cache.gets, [])
        self.assertEqual(api.attribution, 'Kacheln: Beispiel')
        self.assertEqual((api.zoom, api.tile_zmax()), ((4, 12), 12))

    def test_zoom_limit_for_both_offline_modes_only(self):
        self.assertEqual(self.make(tiles='folder').tile_zmax(), 12)
        self.assertEqual(self.make(tiles='cache').tile_zmax(), api_map.TILE_ZMAX)
        self.assertEqual(self.make(tiles='off').tile_zmax(), api_map.TILE_ZMAX)
        for zoom in (None, (5, 40), (9, 3), ('1', '9'), (True, 9), [2, 9], (1, 2, 3)):
            src = SimpleNamespace(get=lambda *a: None, attribution=lambda: '', exists=lambda: True,
                                  zoom_range=lambda z=zoom: z)
            self.assertEqual(self.make(src).tile_zmax(), api_map.TILE_ZMAX, zoom)
        src = SimpleNamespace(get=lambda *a: None, attribution=lambda: '', exists=lambda: True,
                              zoom_range=lambda: (0, 20))
        self.assertEqual(self.make(src).tile_zmax(), api_map.TILE_ZMAX)      # never above the server limit

    def test_zoom_range_throws_lifts_limit_only(self):
        class ZoomBroken(Exception):
            pass

        def broken():
            raise ZoomBroken('x')
        src = SimpleNamespace(get=lambda z, x, y: PNG, attribution=lambda: '', exists=lambda: True,
                              zoom_range=broken)
        with self.assertLogs('PoPT', level='WARNING'):
            api = self.make(src)
        self.assertEqual(api.tile_zmax(), api_map.TILE_ZMAX)
        self.assertEqual(self.req(api, 6, 3, 4).status, 200)

    def test_file_broken_means_grid(self):
        class FileBroken(Exception):
            pass

        def broken():
            raise FileBroken('x')
        with self.assertLogs('PoPT', level='WARNING') as logs:
            api = self.make(get_mbtiles=broken)
        self.assertIn('tile file not usable', '\n'.join(logs.output))
        self.assertEqual(self.req(api, 6, 3, 4).status, 404)
        self.assertEqual((api.zoom, api.attribution), (None, ''))

    def test_file_read_throws_refuses(self):
        class ReadBroken(Exception):
            pass

        def get(z, x, y):
            raise ReadBroken('disk')
        api = self.make(SimpleNamespace(get=get, attribution=lambda: '', exists=lambda: True, zoom_range=lambda: None))
        with self.assertLogs('PoPT', level='ERROR'):
            self.assertEqual(self.req(api, 6, 3, 4).status, 404)

    def test_real_file(self):
        import os
        from core.map.tile_mbtiles import TileMBTiles
        from test_core_map_tile_mbtiles import make_mbtiles
        root = tempfile.mkdtemp()
        self.addCleanup(__import__('shutil').rmtree, root, True)
        path = os.path.join(root, 'map_tiles_web.mbtiles')
        make_mbtiles(path, {(6, 3, 4): PNG, (7, 0, 0): b'GIF89a' + b'0' * 20},
                     {'attribution': 'Beispiel', 'minzoom': '6', 'maxzoom': '7'})
        src = TileMBTiles(path)
        self.addCleanup(src.close)
        api = self.make(src)
        self.assertEqual(self.req(api, 6, 3, 4).body, PNG)
        self.assertEqual(self.req(api, 7, 0, 0).status, 404)               # no PNG/JPEG: never sent
        self.assertEqual(self.req(api, 6, 3, 5).status, 404)
        self.assertEqual((api.attribution, api.tile_zmax()), ('Beispiel', 7))

    def test_choice_in_config_and_page(self):
        import os
        from cfg.web_cfg import CHOICES, normalize_web_area_cfg
        self.assertIn('mbtiles', CHOICES['map_tiles'])
        self.assertIn('mbtiles', api_map.TILE_MODES)
        self.assertEqual(normalize_web_area_cfg('bbs', {'map_tiles': 'mbtiles'})['map_tiles'], 'mbtiles')
        self.assertEqual(normalize_web_area_cfg('bbs', {'map_tiles': 'MBTILES'})['map_tiles'], 'off')
        js = os.path.join(os.path.dirname(api_map.__file__), 'static', 'bbs', 'map.js')
        with open(js, encoding='utf-8') as f:
            text = f.read()
        self.assertIn("'mbtiles'", text)
        self.assertIn('Math.min(zmax(), view.z + dz)', text)
        self.assertIn('view.z = Math.min(view.z, zmax());', text)


class TestFetch(unittest.TestCase):
    """ K3 'fetch': PoPT (never the browser) fetches missing tiles, server-wide rate, 2 at once, z <= 16. """
    def make(self, tiles='fetch', cache=None):
        self.clock = [100.0]
        self.cache = cache or FakeCache({(5, 1, 1): JPG})
        api = api_map.MapApi(SimpleNamespace(app=SimpleNamespace(route=lambda *a, **k: None)), lambda *a: None,
                             icons=ICONS, clock=lambda: self.clock[0], tiles=tiles, get_cache=lambda: self.cache)
        return api

    def req(self, api, z, x, y, sess=None):
        sess = sess or SimpleNamespace(data={})
        return api.tile(SimpleNamespace(query=f'z={z}&x={x}&y={y}', session=sess))

    def test_missing_tile_fetched_with_user_agent(self):
        from core.map.tile_disk_cache import USER_AGENT
        api = self.make()
        resp = self.req(api, 6, 3, 4)
        self.assertEqual((resp.status, resp.body), (200, PNG))
        self.assertEqual(self.cache.gets, [(api_map.TILE_TEMPLATE, 6, 3, 4, USER_AGENT)])
        self.assertEqual(self.req(api, 5, 1, 1).status, 200)                    # stored: no request
        self.assertEqual(len(self.cache.gets), 1)

    def test_user_agent_names_the_project_and_a_contact(self):
        """ OSM Tile Usage Policy: application and contact (public project address from the README). """
        from core.map.tile_disk_cache import USER_AGENT
        self.assertTrue(USER_AGENT.startswith('PoPT/'))
        self.assertIn('https://github.com/DerHirschi/AX25_POPT', USER_AGENT)
        self.assertIn('contact: ', USER_AGENT)

    def test_day_limit(self):
        from unittest import mock
        api = self.make()
        with mock.patch.object(api_map, 'FETCH_DAY_MAX', 3), mock.patch.object(api_map, 'FETCH_RATE', 1000.0), \
                mock.patch.object(api_map, 'log_throttled') as log:
            codes = []
            for x in range(5):
                self.clock[0] += 1
                codes.append(self.req(api, 8, x, 9).status)
            self.assertEqual(codes, [200, 200, 200, 404, 404])
            self.assertEqual(len(self.cache.gets), 3)
            self.assertIn('no more until tomorrow', log.call_args[0][3])
            api._fetch_day[0] -= 1                                              # next day
            self.clock[0] += 1
            self.assertEqual(self.req(api, 8, 7, 9).status, 200)

    def test_gui_map_uses_the_same_user_agent(self):
        from core.map.tile_disk_cache import USER_AGENT
        from gui.MapView import tkMapView_override
        self.assertIs(tkMapView_override.USER_AGENT, USER_AGENT)

    def test_cache_mode_never_fetches(self):
        api = self.make('cache')
        self.assertEqual(self.req(api, 6, 3, 4).status, 404)
        self.assertEqual(self.cache.gets, [])

    def test_no_fetch_above_zoom_16(self):
        api = self.make()
        self.assertEqual(self.req(api, 17, 3, 4).status, 404)
        self.assertEqual(self.cache.gets, [])

    def test_server_wide_rate(self):
        api = self.make()
        codes = [self.req(api, 8, x, 9).status for x in range(api_map.FETCH_BURST + 3)]     # other sessions each
        self.assertEqual(codes, [200] * api_map.FETCH_BURST + [404] * 3)
        self.assertEqual(len(self.cache.gets), api_map.FETCH_BURST)
        self.clock[0] += 1.0                                                     # FETCH_RATE (2) per second
        codes = [self.req(api, 8, 50 + x, 9).status for x in range(3)]
        self.assertEqual(codes, [200, 200, 404])

    def test_two_at_once_then_empty(self):
        import threading
        api = self.make()
        self.cache.block = threading.Event()
        threads = [threading.Thread(target=self.req, args=(api, 8, x, 1)) for x in range(2)]
        for t in threads:
            t.start()
        for _ in range(100):
            if len(self.cache.gets) == 2:
                break
            threading.Event().wait(0.02)
        self.assertEqual(self.req(api, 8, 9, 1).status, 404)                    # both slots busy: no wait
        self.cache.block.set()
        for t in threads:
            t.join(5)
        self.assertEqual(len(self.cache.gets), 2)

    def test_fetch_failure_404(self):
        cache = FakeCache()
        cache.get = lambda *a: None                                              # tile server said no
        api = self.make(cache=cache)
        self.assertEqual(self.req(api, 6, 3, 4).status, 404)


class TestMapSwitch(unittest.TestCase):
    """ web.bbs.aprs_map (default off) installs the routes; /api/me tells the page. """
    def setUp(self):
        from web import register
        self.addCleanup(register.set_active, None)

    def service(self, core, **bbs):
        from tests.test_web_service import Cfg, LOCAL, MemAccounts, factory
        from web.service import WebService
        svc = WebService(core, get_cfg=Cfg(bbs=dict(enabled=True, host=LOCAL, **bbs)), listener_factory=factory,
                         accounts=MemAccounts())
        svc.start()
        self.addCleanup(svc.stop)
        return svc

    def test_default_off(self):
        from cfg.web_cfg import getNew_web_cfg
        cfg = getNew_web_cfg()['bbs']
        self.assertEqual((cfg['aprs_map'], cfg['map_max_age_min']), (False, 120))
        svc = self.service(SimpleNamespace())
        self.assertNotIn(('GET', '/api/map/items'), svc.listeners['bbs'].app.routes)
        self.assertFalse(svc.apis['bbs'].aprs_map)

    def test_on_uses_aprs_main(self):
        asked = []

        def snap(bbox=None, max_age_s=0, limit=0):
            asked.append((bbox, max_age_s, limit))
            return {'enabled': True, 'own': None, 'items': [raw()], 'truncated': False}
        core = SimpleNamespace(get_aprs_ais=lambda: SimpleNamespace(map_snapshot=snap))
        svc = self.service(core, aprs_map=True, map_max_age_min=30)
        self.assertIn(('GET', '/api/map/items'), svc.listeners['bbs'].app.routes)
        self.assertTrue(svc.apis['bbs'].aprs_map)
        mapi = [h for h in svc.listeners['bbs'].app.routes.values() if getattr(h.fn, '__name__', '') == 'items'][0]
        data = mapi.fn.__self__._snapshot()
        self.assertEqual(asked, [(None, 30 * 60, api_map.SNAPSHOT_MAX)])
        self.assertEqual(data['items'][0]['id'], 'MD1ABC-9')

    def test_without_map_snapshot_not_enabled(self):
        svc = self.service(SimpleNamespace(get_aprs_ais=lambda: SimpleNamespace()), aprs_map=True)
        mapi = [h for h in svc.listeners['bbs'].app.routes.values() if getattr(h.fn, '__name__', '') == 'items'][0]
        self.assertIs(mapi.fn.__self__._snapshot()['enabled'], False)

    def test_tiles_default_off_no_route(self):
        from cfg.web_cfg import getNew_web_cfg, normalize_web_area_cfg
        self.assertEqual(getNew_web_cfg()['bbs']['map_tiles'], 'off')
        for bad, want in (('FETCH', 'off'), ('CACHE', 'off'), (1, 'off'), ('cache', 'cache'), ('fetch', 'fetch')):
            self.assertEqual(normalize_web_area_cfg('bbs', {'map_tiles': bad})['map_tiles'], want, bad)
        svc = self.service(SimpleNamespace(), aprs_map=True)
        self.assertNotIn(('GET', '/api/map/tile'), svc.listeners['bbs'].app.routes)
        svc2 = self.service(SimpleNamespace(), aprs_map=True, map_tiles='cache')
        self.assertIn(('GET', '/api/map/tile'), svc2.listeners['bbs'].app.routes)

    def test_schema_entry(self):
        from cfg.schema.web import ENTRIES
        entry = [e for e in ENTRIES if e['path'] == 'web.bbs.map_tiles'][0]
        self.assertEqual([c[0] for c in entry['choices']], ['off', 'cache', 'fetch', 'folder', 'mbtiles'])
        self.assertFalse(entry['remote'])

    def test_range_clamped(self):
        from cfg.web_cfg import normalize_web_area_cfg
        self.assertEqual(normalize_web_area_cfg('bbs', {'map_max_age_min': 5})['map_max_age_min'], 120)
        self.assertEqual(normalize_web_area_cfg('bbs', {'aprs_map': 'yes'})['aprs_map'], False)

    def test_me_flag(self):
        svc = self.service(SimpleNamespace())
        self.assertFalse(svc.apis['bbs'].aprs_map)


if __name__ == '__main__':
    unittest.main()


class TestKindFilter(unittest.TestCase):
    """ Filter by kind on the page (Koordination 22.12.: 'Filter nach Art im Web ja'), from kind of map_snapshot. """
    def test_select_and_filter(self):
        import os
        import re
        base = os.path.join(os.path.dirname(__file__), '..', 'web', 'static', 'bbs')
        with open(os.path.join(base, 'index.html'), encoding='utf-8') as f:
            html = f.read()
        with open(os.path.join(base, 'map.js'), encoding='utf-8') as f:
            js = f.read()
        sel = re.search(r'<select id="map-kind"[^>]*>(.*?)</select>', html, re.S)
        self.assertIsNotNone(sel)
        self.assertEqual(re.findall(r'value="([a-z]*)"', sel.group(1)), ['', 'station', 'wx', 'object'])
        self.assertIn("$('map-kind').value", js)
        self.assertIn("it.kind === 'item' ? 'object' : it.kind", js)
        self.assertIn("$('map-kind').addEventListener('change', redraw)", js)


class TestTrack(unittest.TestCase):
    """ Tracks (user: 'Tracks ja', DEV-APRS map_track 3151bf4b): only ids on the map, points cleaned, fail closed. """
    def make(self, get_track=None, items=None):
        self.routes = []
        self.calls = []
        snap = {'enabled': True, 'own': None, 'items': items if items is not None else [raw(), raw(id='FIELDDAY', kind='object')]}

        def track(ident, max_age_s, max_points):
            self.calls.append((ident, max_age_s, max_points))
            return {'call': ident, 'points': [(100, 52.0, 13.0), (200, 52.1, 13.1)], 'truncated': False}
        listener = SimpleNamespace(app=SimpleNamespace(route=lambda m, p, fn, **k: self.routes.append(p)))
        return api_map.MapApi(listener, lambda *a: snap, max_age_min=60, icons=ICONS,
                              get_track=get_track if get_track is not None else track)

    def req(self, api, ident, sess=None):
        return api.track(SimpleNamespace(query='id=' + ident, session=sess or SimpleNamespace(data={})))

    def test_track_of_a_station_on_the_map(self):
        api = self.make()
        self.assertIn('/api/map/track', self.routes)
        resp = self.req(api, 'MD1ABC-9')
        self.assertEqual(resp.status, 200)
        self.assertEqual(json.loads(resp.body), {'id': 'MD1ABC-9', 'points': [[100, 52.0, 13.0], [200, 52.1, 13.1]],
                                                 'truncated': False})
        self.assertEqual(self.calls, [('MD1ABC-9', 3600, api_map.TRACK_POINTS)])
        self.assertEqual(self.req(api, 'FIELDDAY').status, 200)              # objects by name

    def test_only_ids_on_the_map(self):
        api = self.make()
        self.assertEqual(self.req(api, 'MD9XYZ').status, 404)               # no probing of other calls
        self.assertEqual(self.req(api, '').status, 400)
        self.assertEqual(self.calls, [])

    def test_points_cleaned_and_limited(self):
        pts = [(1, 52.0, 13.0), ('x', 1, 2), (2, 95.0, 13.0), (3, 0, 0), (4, 52.0), [5, 52.2, 13.2]] + \
              [(10 + i, 50.0, 10.0) for i in range(300)]
        api = self.make(lambda *a: {'points': pts, 'truncated': True})
        body = json.loads(self.req(api, 'MD1ABC-9').body)
        self.assertEqual(len(body['points']), api_map.TRACK_POINTS)
        self.assertTrue(body['truncated'])
        api = self.make(lambda *a: {'points': pts[:6]})
        self.assertEqual(json.loads(self.req(api, 'MD1ABC-9').body)['points'], [[1, 52.0, 13.0], [5, 52.2, 13.2]])
        api = self.make(lambda *a: None)                                    # tracks off on the APRS side
        self.assertEqual(json.loads(self.req(api, 'MD1ABC-9').body)['points'], [])

    def test_track_throws_fail_closed(self):
        """ B-0318: a throwing APRS side -> 503, one ERROR line without the call. """
        def boom(*a):
            raise RuntimeError('MD1ABC-9')
        api = self.make(boom)
        with self.assertLogs('PoPT', level='ERROR') as logs:
            self.assertEqual(self.req(api, 'MD1ABC-9').status, 503)
        self.assertNotIn('MD1ABC', '\n'.join(logs.output))

    def test_rate_per_session(self):
        api = self.make()
        sess = SimpleNamespace(data={})
        codes = [self.req(api, 'MD1ABC-9', sess).status for _ in range(api_map.TRACK_BURST + 2)]
        self.assertEqual(codes.count(429), 2)

    def test_without_tracks_no_route_and_flag_off(self):
        self.routes = []
        listener = SimpleNamespace(app=SimpleNamespace(route=lambda m, p, fn, **k: self.routes.append(p)))
        api = api_map.MapApi(listener, lambda *a: {'items': []}, icons=ICONS)
        self.assertNotIn('/api/map/track', self.routes)
        resp = api.items(SimpleNamespace(query='', session=SimpleNamespace(data={'map_seen': True}, user='MD3USR'),
                                         ip='127.0.0.1'))
        self.assertFalse(json.loads(resp.body)['tracks'])

    def test_page_draws_the_track(self):
        with open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'web', 'static', 'bbs',
                               'map.js'), encoding='utf-8') as f:
            js = f.read()
        self.assertIn("'/api/map/track?id=' + encodeURIComponent(id)", js)
        self.assertIn('drawTrack();', js)
        self.assertNotRegex(js, r'innerHTML|insertAdjacentHTML')


class TestMarkersPage(unittest.TestCase):
    """ APRS>WEB-8: a failed symbol fetch is tried once more (W1); with more than LABEL_MAX visible markers the
    labels are hidden, the own one stays (W2) """
    def read(self, *parts):
        with open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'web', 'static',
                               *parts), encoding='utf-8') as f:
            return f.read()

    def test_icon_retried_once(self):
        js = self.read('bbs', 'map.js')
        self.assertRegex(js, r"img\.addEventListener\('error', function retry\(\) \{\s*"
                             r"img\.removeEventListener\('error', retry\);")       # once: the handler removes itself
        self.assertIn('ICON_RETRY_MS', js)

    def test_labels_hidden_when_crowded(self):
        js = self.read('bbs', 'map.js')
        css = self.read('common', 'app.css')
        self.assertIn("layer.classList.toggle('nolbl', shown.length > LABEL_MAX)", js)
        self.assertRegex(js, r'const LABEL_MAX = \d+;')
        self.assertIn('.map-marks.nolbl .map-mark:not(.own) .lbl { display: none; }', css)
