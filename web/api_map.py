"""
APRS map on the BBS page (PRIO 66, sketch DEV-Web/berichte/SKIZZE_APRS_KARTE_WEB.md, released by DEV-Koordination).

K1: stations, weather stations and objects this PoPT heard, over a grid background (no tiles, no request
to any other host - the browser only talks to PoPT).

* GET /api/map/items?bbox=s,w,n,e  -> {'enabled', 'own', 'items', 'truncated', 'max_age_min'}
  Data from DEV-APRS: aprs_main.map_snapshot(bbox=None, max_age_s, limit) (ax25aprs/aprs_map.py). The
  snapshot is shared by all users for SNAPSHOT_TTL seconds, the box is cut here (date line: west > east).
* GET /api/map/icon?f=0-12.png     -> APRS symbol from data/image/APRS_icons, names from a whitelist read
  once (never a path from the request).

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
ICON_RE = re.compile(r'^[0-9]-\d{2}\.png$')
KINDS = ('station', 'wx', 'object', 'item')
WX_KEYS = ('temp', 'wind', 'gust', 'dir', 'rain_1h', 'press', 'hum')
NUM_KEYS = ('course', 'speed', 'alt')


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


class MapApi:
    def __init__(self, listener, get_snapshot, max_age_min: int = 120, icons=None, clock=time.monotonic):
        """ get_snapshot: callable(bbox, max_age_s, limit) -> dict (DEV-APRS contract) or None when APRS
        is not there (yet). """
        self.listener = listener
        self._get_snapshot = get_snapshot
        self.max_age_min = int(max_age_min)
        self.icons = load_icons() if icons is None else dict(icons)
        self._clock = clock
        self._lock = threading.Lock()
        self._cache = None          # (time, answer without box cut)
        app = listener.app
        app.route('GET', '/api/map/items', self.items, role=ROLE_BBS_USER)
        app.route('GET', '/api/map/icon', self.icon, role=ROLE_BBS_USER)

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
                              'max_age_min': self.max_age_min})

    def icon(self, req):
        name = _query(req).get('f', '')
        body = self.icons.get(name) if ICON_RE.match(name or '') else None
        if body is None:
            return error_response(404)
        return Response(200, body, 'image/png', cache=ICON_CACHE)


def install_map_api(listener, get_snapshot, max_age_min: int = 120, icons=None) -> MapApi:
    return MapApi(listener, get_snapshot, max_age_min, icons)
