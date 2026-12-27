"""
APRS map on the BBS page (PRIO 66, sketch DEV-Web/berichte/SKIZZE_APRS_KARTE_WEB.md, released by DEV-Koordination).

K1: stations, weather stations and objects this PoPT heard, over a grid background (no tiles, no request
to any other host - the browser only talks to PoPT).

* GET /api/map/items?bbox=s,w,n,e  -> {'enabled', 'own', 'items', 'truncated', 'max_age_min'}
  Data from DEV-APRS: aprs_main.map_snapshot(bbox=None, max_age_s, limit) (ax25aprs/aprs_map.py). The
  snapshot is shared by all users for SNAPSHOT_TTL seconds, the box is cut here (date line: west > east).
* GET /api/map/icon?f=0-12.png     -> APRS symbol from data/image/APRS_icons, names from a whitelist read
  once (never a path from the request).
* GET /api/map/tile?z=&x=&y=       -> K2, web.bbs.map_tiles 'cache': a tile the GUI map already has on disk
  (core/map/tile_disk_cache, peek: never a request to the tile server). z, x, y are checked integers, the
  path is computed from them. Missing -> 404, the page shows the grid there. Per session at most TILE_BURST
  tiles at once and TILE_RATE per second (429, not counted as a bad request: panning is bursty).
  K3, 'fetch' (local switch with a confirmation in the GUI only): a missing tile up to FETCH_ZMAX is fetched by
  the PoPT server - never by the browser - through the same cache (OSM user agent, stored 7 days), at most
  FETCH_RATE per second for the whole server, FETCH_PARALLEL at once and FETCH_DAY_MAX a day; otherwise nothing
  is fetched and the answer is 404 at once (the page shows the grid there and asks again later).
  OSM Tile Usage Policy: user agent with application and contact (public project address), attribution on the
  page, tiles stored at least 7 days with conditional requests after that (core/map/tile_disk_cache), only on
  demand of a viewer (no prefetch, zoom <= FETCH_ZMAX, rate and day limits), never a proxy for others (fixed
  server, own path).

Everything from APRS came over radio or the internet and is hostile: only whitelisted fields leave, numbers
checked, texts cleaned of control characters and cut. No positions or calls in the log; the audit has one
'web_map_open' per session. Role bbs_user: read-only accounts see the map as well (DEV-Koordination, PRIO 66
answer 2). Errors of the snapshot -> 503 map_unavailable, never partial or foreign data (B-0318).
"""
import logging
import math
import os
import re
import threading
import time

from cfg.constant import CFG_aprs_icon_path
from cfg.log_helpers import log_throttled
from cfg.logger_config import logger
from web.api_bbs import _query
from web.app import Response, error_response, json_response

ROLE_BBS_USER = 'bbs_user'
SNAPSHOT_TTL = 5.0              # seconds one snapshot is shared
SNAPSHOT_MAX = 5000             # entries asked from APRS (whole map), the box is cut here
ITEMS_MAX = 2000                # entries of one answer, more -> truncated
COMMENT_MAX = 120
ID_MAX = 12
ICON_MAX_BYTES = 32 * 1024
ICON_CACHE = 'private, max-age=604800'
ICON_RE = re.compile(r'^[0-9]-\d{2}\.png\Z')      # \Z: '$' lets a trailing '\n' through
KINDS = ('station', 'wx', 'object', 'item')
WX_KEYS = ('temp', 'wind', 'gust', 'dir', 'rain_1h', 'press', 'hum')
NUM_KEYS = ('course', 'speed', 'alt')
# K2: the tile template of the GUI map (tkintermapview default, the GUI has no setting for it). The same
# template gives the same folder in data/map_tiles, so the web map finds what the GUI map stored.
TILE_TEMPLATE = 'https://tile.openstreetmap.org/{z}/{x}/{y}.png'
TILE_ATTRIBUTION = '© OpenStreetMap-Mitwirkende'
TILE_MODES = ('off', 'cache', 'fetch', 'folder', 'mbtiles')
OFFLINE_MODES = ('folder', 'mbtiles')      # tiles the sysop put there himself; never a request to any host
FETCH_ZMAX = 16                 # K3: no fetching above this zoom
FETCH_RATE = 2.0                # tiles per second fetched for the whole server (OSM Tile Usage Policy: modest)
FETCH_BURST = 4
FETCH_PARALLEL = 2              # requests to the tile server at once; more -> 404 at once
FETCH_DAY_MAX = 1000            # tiles fetched per day for the whole server: never bulk downloading (OSM policy)
TILE_ZMAX = 18
TRACK_POINTS = 200               # points of one track (DEV-APRS map_track: 1..200, newest kept)
TRACK_RATE = 1.0                # track requests per second and session (refill)
TRACK_BURST = 5
TILE_MAX_BYTES = 512 * 1024
TILE_CACHE = 'private, max-age=604800'
TILE_RATE = 30.0                # tiles per second and session (refill)
TILE_BURST = 60                 # tiles at once (first view, quick pan)


def clean_text(value, limit: int) -> str:
    """ Printable characters only (no ESC, C0/C1, DEL, no line breaks), cut. Anything else -> ''. """
    if not isinstance(value, str):
        return ''
    return ''.join(c for c in value[:limit * 2] if c.isprintable())[:limit]


def _num(value, low=None, high=None):
    """ Finite number in [low, high] or None. bool is no number. """
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    value = float(value)
    if not math.isfinite(value) or (low is not None and value < low) or (high is not None and value > high):
        return None
    return round(value, 5)


def parse_bbox(text):
    """ 's,w,n,e' in degrees -> (s, w, n, e) or None (whole map). Invalid -> None as well. """
    if not isinstance(text, str) or not text or len(text) > 80:
        return None
    parts = text.split(',')
    if len(parts) != 4:
        return None
    try:
        s, w, n, e = (float(p) for p in parts)
    except ValueError:
        return None
    if not all(math.isfinite(v) for v in (s, w, n, e)):
        return None
    if not (-90 <= s <= n <= 90 and -180 <= w <= 180 and -180 <= e <= 180):
        return None
    return s, w, n, e


def in_bbox(lat: float, lon: float, bbox) -> bool:
    if bbox is None:
        return True
    s, w, n, e = bbox
    if not s <= lat <= n:
        return False
    return w <= lon <= e if w <= e else (lon >= w or lon <= e)        # west > east: over the date line


def clean_item(raw, icons) -> dict:
    """ One snapshot entry -> answer entry with whitelisted, checked fields; None if unusable. """
    if not isinstance(raw, dict):
        return None
    lat, lon = _num(raw.get('lat'), -90, 90), _num(raw.get('lon'), -180, 180)
    ident = clean_text(raw.get('id'), ID_MAX)
    kind = raw.get('kind') if raw.get('kind') in KINDS else None
    if lat is None or lon is None or not ident or kind is None or (lat == 0 and lon == 0):
        return None
    icon = raw.get('icon') if isinstance(raw.get('icon'), str) and raw.get('icon') in icons else None
    overlay = raw.get('overlay')
    overlay = overlay if isinstance(overlay, str) and len(overlay) == 1 and (overlay.isdigit() or 'A' <= overlay <= 'Z') else None
    item = {'id': ident, 'kind': kind, 'lat': lat, 'lon': lon, 'icon': icon, 'overlay': overlay,
            'last': _num(raw.get('last'), 0), 'via': 'is' if raw.get('via') == 'is' else 'rf',
            'comment': clean_text(raw.get('comment'), COMMENT_MAX)}
    for key in NUM_KEYS:
        item[key] = _num(raw.get(key), -1e6, 1e6)
    if kind in ('object', 'item'):
        item['reporter'] = clean_text(raw.get('reporter'), ID_MAX)
    wx = raw.get('wx')
    if isinstance(wx, dict):
        item['wx'] = {key: _num(wx.get(key), -1e4, 1e5) for key in WX_KEYS}
    return item


def clean_own(raw, icons):
    if not isinstance(raw, dict):
        return None
    lat, lon = _num(raw.get('lat'), -90, 90), _num(raw.get('lon'), -180, 180)
    call = clean_text(raw.get('call'), ID_MAX)
    if lat is None or lon is None or not call:
        return None
    icon = raw.get('icon') if isinstance(raw.get('icon'), str) and raw.get('icon') in icons else None
    return {'call': call, 'lat': lat, 'lon': lon, 'icon': icon}


def load_icons(root: str = CFG_aprs_icon_path) -> dict:
    """ name -> bytes of every APRS symbol file (plain names, regular files, size bounded). """
    icons = {}
    try:
        names = sorted(os.listdir(root))
    except OSError as ex:
        log_throttled(logger, logging.WARNING, ('web_map', 'icons'), f'Web map: APRS symbols not readable ({ex.__class__.__name__})')
        return icons
    for name in names:
        path = os.path.join(root, name)
        if not ICON_RE.match(name) or os.path.islink(path) or not os.path.isfile(path):
            continue
        try:
            if os.path.getsize(path) > ICON_MAX_BYTES:
                continue
            with open(path, 'rb') as f:
                icons[name] = f.read(ICON_MAX_BYTES + 1)
        except OSError:
            continue
    return icons


def tile_type(data: bytes) -> str:
    """ MIME type of tile bytes by their magic, '' if neither PNG nor JPEG (never sent then). """
    if data[:8] == b'\x89PNG\r\n\x1a\n':
        return 'image/png'
    if data[:3] == b'\xff\xd8\xff':
        return 'image/jpeg'
    return ''


def _default_cache():
    from core.map.tile_disk_cache import shared_cache
    return shared_cache()


def _default_folder():
    from core.map.tile_folder import TileFolder
    return TileFolder(max_bytes=TILE_MAX_BYTES)


def _default_mbtiles():
    from core.map.tile_mbtiles import TileMBTiles
    return TileMBTiles(max_bytes=TILE_MAX_BYTES)


class MapApi:
    def __init__(self, listener, get_snapshot, max_age_min: int = 120, icons=None, clock=time.monotonic,
                 tiles: str = 'off', get_cache=_default_cache, get_folder=_default_folder, get_track=None,
                 get_mbtiles=_default_mbtiles):
        """ get_snapshot: callable(bbox, max_age_s, limit) -> dict (DEV-APRS contract) or None when APRS
        is not there (yet). tiles: TILE_MODES (web.bbs.map_tiles); get_cache: -> TileDiskCache; get_folder: ->
        TileFolder ('folder': tiles the sysop put into data/map_tiles_web, never a request to any host); get_mbtiles:
        -> TileMBTiles ('mbtiles', O1: data/map_tiles_web.mbtiles, read only, never a request to any host).
        get_track: callable(id, max_age_s, max_points) -> dict (DEV-APRS map_track, WEB>APRS-6) or None = no tracks. """
        self.listener = listener
        self._get_snapshot = get_snapshot
        self._get_track = get_track
        self.max_age_min = int(max_age_min)
        self.tiles = tiles if tiles in TILE_MODES else 'off'
        self._get_cache = get_cache
        self._fetch_slots = threading.BoundedSemaphore(FETCH_PARALLEL)
        self._fetch_bucket = [float(FETCH_BURST), clock()]
        self._fetch_day = [None, 0]                     # [day number, tiles fetched that day]
        self._folder = None                             # offline source of 'folder' or 'mbtiles'
        self.attribution = TILE_ATTRIBUTION if self.tiles in ('cache', 'fetch') else ''
        self.zoom = None                                # O3: (min, max) zoom of the offline source, None = unknown
        if self.tiles == 'fetch':
            logger.info('Web map: missing tiles are fetched from the tile server of the GUI map on demand')
        elif self.tiles in OFFLINE_MODES:
            what, where = (('tile folder', 'data/map_tiles_web') if self.tiles == 'folder'
                           else ('tile file', 'data/map_tiles_web.mbtiles'))
            try:
                self._folder = get_folder() if self.tiles == 'folder' else get_mbtiles()
                self.attribution = self._folder.attribution()
                if not self._folder.exists():
                    logger.info(f'Web map: {what} {where} missing - grid only until it is there')
            except Exception as ex:     # noqa: BLE001 - no offline source: the grid shows
                self._folder, self.zoom = None, None
                log_throttled(logger, logging.WARNING, ('web_map', self.tiles, ex.__class__.__name__),
                              f'Web map: {what} not usable ({ex.__class__.__name__}) - grid only')
            self.zoom = self._zoom_of(self._folder)
        self.icons = load_icons() if icons is None else dict(icons)
        self._clock = clock
        self._lock = threading.Lock()
        self._cache = None          # (time, answer without box cut)
        app = listener.app
        app.route('GET', '/api/map/items', self.items, role=ROLE_BBS_USER)
        app.route('GET', '/api/map/icon', self.icon, role=ROLE_BBS_USER)
        if self.tiles != 'off':
            app.route('GET', '/api/map/tile', self.tile, role=ROLE_BBS_USER)
        if get_track is not None:
            app.route('GET', '/api/map/track', self.track, role=ROLE_BBS_USER)

    # ------------------------------------------------------------------ data
    def _snapshot(self) -> dict:
        """ Shared, cleaned snapshot of the whole map; raises on errors of the APRS side. """
        now = self._clock()
        with self._lock:
            if self._cache is not None and now - self._cache[0] < SNAPSHOT_TTL:
                return self._cache[1]
            raw = self._get_snapshot(None, self.max_age_min * 60, SNAPSHOT_MAX)
            if raw is None:
                data = {'enabled': False, 'own': None, 'items': [], 'truncated': False}
            elif not isinstance(raw, dict):
                raise TypeError('map snapshot is no dict')
            else:
                items = [i for i in (clean_item(r, self.icons) for r in (raw.get('items') or ())[:SNAPSHOT_MAX]) if i]
                data = {'enabled': raw.get('enabled', True) is not False, 'own': clean_own(raw.get('own'), self.icons),
                        'items': items, 'truncated': raw.get('truncated') is True}
            self._cache = (now, data)
            return data

    def items(self, req):
        try:
            data = self._snapshot()
        except Exception as ex:     # noqa: BLE001 - fail closed: no partial or foreign data
            log_throttled(logger, logging.ERROR, ('web_map', 'snapshot', ex.__class__.__name__),
                          f'Web map: APRS data not available ({ex.__class__.__name__})')
            return error_response(503, 'map_unavailable')
        bbox = parse_bbox(_query(req).get('bbox'))
        items = [i for i in data['items'] if in_bbox(i['lat'], i['lon'], bbox)]
        sess = req.session
        if not sess.data.get('map_seen'):
            sess.data['map_seen'] = True
            self.listener.security.audit('web_map_open', sess.user, req.ip)
        return json_response({'enabled': data['enabled'], 'own': data['own'], 'items': items[:ITEMS_MAX],
                              'truncated': data['truncated'] or len(items) > ITEMS_MAX,
                              'max_age_min': self.max_age_min, 'tiles': self.tiles, 'tile_zmax': self.tile_zmax(),
                              'attribution': self.attribution, 'tracks': self._get_track is not None})

    @staticmethod
    def _zoom_of(source):
        """ O3: (min, max) zoom of the offline source, None if unknown; an error only lifts the limit. """
        if source is None or getattr(source, 'zoom_range', None) is None:
            return None
        try:
            zoom = source.zoom_range()
        except Exception as ex:     # noqa: BLE001 - no limit then, the tiles stay
            log_throttled(logger, logging.WARNING, ('web_map', 'zoom', ex.__class__.__name__),
                          f'Web map: zoom levels of the tile source unknown ({ex.__class__.__name__})')
            return None
        if (isinstance(zoom, tuple) and len(zoom) == 2
                and all(isinstance(v, int) and not isinstance(v, bool) and 0 <= v <= 30 for v in zoom)
                and zoom[0] <= zoom[1]):
            return zoom
        return None

    def tile_zmax(self) -> int:
        """ O3: the page zooms no further than the offline source has tiles (TILE_ZMAX if unknown or online). """
        if self.zoom is None:
            return TILE_ZMAX
        return max(0, min(TILE_ZMAX, self.zoom[1]))

    def icon(self, req):
        name = _query(req).get('f', '')
        body = self.icons.get(name) if ICON_RE.match(name or '') else None
        if body is None:
            return error_response(404)
        return Response(200, body, 'image/png', cache=ICON_CACHE)


    # ------------------------------------------------------------------ tiles (K2)
    def track(self, req):
        """ Track of one station/object that is on the map now (only ids of the current snapshot: no probing of
        other calls), points cleaned and limited, oldest first. Not available -> 503, like the items. """
        ident = clean_text(_query(req).get('id'), ID_MAX)
        if not ident:
            return error_response(400, 'id')
        if not self._bucket(req.session, 'map_track', TRACK_RATE, TRACK_BURST):
            return error_response(429)
        try:
            known = any(i['id'] == ident for i in self._snapshot()['items'])
            raw = self._get_track(ident, self.max_age_min * 60, TRACK_POINTS) if known else None
        except Exception as ex:     # noqa: BLE001 - fail closed: no partial or foreign data
            log_throttled(logger, logging.ERROR, ('web_map', 'track', ex.__class__.__name__),
                          f'Web map: APRS track not available ({ex.__class__.__name__})')
            return error_response(503, 'map_unavailable')
        if not known:
            return error_response(404)
        raw = raw if isinstance(raw, dict) else {}
        points = []
        for p in list(raw.get('points') or ())[-TRACK_POINTS:]:
            if not isinstance(p, (list, tuple)) or len(p) != 3:
                continue
            ts, lat, lon = _num(p[0], 0), _num(p[1], -90, 90), _num(p[2], -180, 180)
            if ts is not None and lat is not None and lon is not None and not (lat == 0 and lon == 0):
                points.append([int(ts), lat, lon])
        return json_response({'id': ident, 'points': points, 'truncated': raw.get('truncated') is True})

    def _bucket(self, sess, key: str, rate: float, burst: int) -> bool:
        """ Token bucket per session: burst at once, rate per second. """
        now = self._clock()
        with self._lock:
            tokens, last = sess.data.get(key, (float(burst), now))
            tokens = min(float(burst), tokens + (now - last) * rate)
            if tokens < 1:
                sess.data[key] = (tokens, now)
                return False
            sess.data[key] = (tokens - 1, now)
            return True

    def _tile_allowed(self, sess) -> bool:
        """ Token bucket per session: TILE_BURST at once, TILE_RATE per second. """
        return self._bucket(sess, 'map_tiles', TILE_RATE, TILE_BURST)

    def tile(self, req):
        query = _query(req)
        z, x, y = (_int_or_none(query.get(k)) for k in ('z', 'x', 'y'))
        if z is None or x is None or y is None or z > TILE_ZMAX or x >= 1 << z or y >= 1 << z:
            return error_response(400)
        if not self._tile_allowed(req.session):
            return Response(429, b'{"error":429}', cache='no-store')
        try:
            if self.tiles in OFFLINE_MODES:
                data = self._folder.get(z, x, y) if self._folder is not None else None
                return self._tile_answer(data)
            cache = self._get_cache()
            data = cache.peek(TILE_TEMPLATE, z, x, y)
            if data is None and self.tiles == 'fetch' and z <= FETCH_ZMAX:
                data = self._fetch(cache, z, x, y)
        except Exception as ex:     # noqa: BLE001 - fail closed: no tile, the grid shows
            log_throttled(logger, logging.ERROR, ('web_map', 'tile', ex.__class__.__name__),
                          f'Web map: tile cache not readable ({ex.__class__.__name__})')
            return error_response(404)
        return self._tile_answer(data)

    @staticmethod
    def _tile_answer(data):
        ctype = tile_type(data) if isinstance(data, bytes) and len(data) <= TILE_MAX_BYTES else ''
        if not ctype:
            return error_response(404)
        return Response(200, data, ctype, cache=TILE_CACHE)


    def _fetch_allowed(self) -> bool:
        """ Token bucket for the whole server: FETCH_BURST at once, FETCH_RATE per second; FETCH_DAY_MAX a day. """
        now = self._clock()
        day = int(time.time() // 86400)
        with self._lock:
            if self._fetch_day[0] != day:
                self._fetch_day[:] = [day, 0]
            if self._fetch_day[1] >= FETCH_DAY_MAX:
                log_throttled(logger, logging.INFO, ('web_map', 'fetch_day'),
                              f'Web map: {FETCH_DAY_MAX} tiles fetched today - no more until tomorrow (cache only)')
                return False
            tokens = min(float(FETCH_BURST), self._fetch_bucket[0] + (now - self._fetch_bucket[1]) * FETCH_RATE)
            self._fetch_bucket[1] = now
            if tokens < 1:
                self._fetch_bucket[0] = tokens
                return False
            self._fetch_bucket[0] = tokens - 1
            self._fetch_day[1] += 1
            return True

    def _fetch(self, cache, z, x, y):
        """ K3: a missing tile from the tile server of the GUI map (TileDiskCache.get: OSM user agent, stored,
        7 days fresh). Over the rate or with both slots busy: None at once - the page asks again later. """
        from core.map.tile_disk_cache import USER_AGENT
        if not self._fetch_allowed():
            return None
        if not self._fetch_slots.acquire(blocking=False):
            return None
        try:
            return cache.get(TILE_TEMPLATE, z, x, y, USER_AGENT)
        finally:
            self._fetch_slots.release()


def _int_or_none(value):
    """ Plain decimal digits (no sign, no spaces, at most 6) -> int, else None. """
    value = value if isinstance(value, str) else ''
    return int(value) if value.isascii() and value.isdigit() and len(value) <= 6 else None


def install_map_api(listener, get_snapshot, max_age_min: int = 120, icons=None, tiles: str = 'off',
                    get_track=None) -> MapApi:
    return MapApi(listener, get_snapshot, max_age_min, icons, tiles=tiles, get_track=get_track)
