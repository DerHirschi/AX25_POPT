"""
    PoPT - read-only APRS map snapshot for the web map (PRIO 66, Tk-free).

    aprs_map_snapshot(aprs_main, bbox=None, max_age_s=7200, limit=2000) -> dict
      {'enabled': bool,
       'own':   {'call', 'lat', 'lon', 'sym', 'icon', 'overlay'} | None,
       'items': [{'id', 'kind': 'station'|'wx'|'object'|'item', 'lat', 'lon',
                  'sym': (table, code), 'icon': '0-NN.png'|'1-NN.png'|None, 'overlay': char|None,
                  'last': epoch, 'via': 'rf'|'is', 'reporter': call|None,
                  'course', 'speed', 'alt',               # degrees, km/h, m (None if unknown)
                  'wx': {'temp', 'wind', 'gust', 'dir', 'rain_1h', 'press', 'hum'} | None,
                  'comment': str}],                        # control chars removed, max COMMENT_MAX
       'truncated': bool}

    Units as aprslib: temp degC, wind/gust m/s, dir degrees, rain_1h mm, press hPa, hum %.
    bbox = (south, west, north, east) in degrees; west > east means the box crosses the date line.
    Newest first; truncated = more than limit entries matched. Entries without position are left out,
    as are killed objects. No paths, ports, messages, telemetry or tracks.
    The node tables are copied under the runtime store's lock (APRSnodeTab.map_rows), everything else
    runs outside of it. APRS off / not started -> empty result with enabled False, never an exception;
    a real error raises (the web answers 503).
"""
import time
from datetime import datetime

from ax25aprs.aprs_constant import APRS_INET_PORT_ID

COMMENT_MAX = 120
MAX_AGE_RANGE = (60, 86400)         # web: 15 min .. 24 h (web.bbs.map_max_age_min)
LIMIT_RANGE = (1, 5000)
WX_KEYS = (('temp', 'temperature'), ('wind', 'wind_speed'), ('gust', 'wind_gust'), ('dir', 'wind_direction'),
           ('rain_1h', 'rain_1h'), ('press', 'pressure'), ('hum', 'humidity'))
KMH_PER_KNOT = 1.852                # aprslib: speed (km/h) = course/speed field (knots) * 1.852
MS_PER_MPH = 0.44704


def empty_snapshot(enabled: bool = False) -> dict:
    return {'enabled': enabled, 'own': None, 'items': [], 'truncated': False}


def clean_comment(text) -> str:
    """ foreign text: str only, control characters removed, at most COMMENT_MAX characters """
    if not isinstance(text, str):
        return ''
    out = ''.join(ch for ch in text if ch >= ' ' and ch != '\x7f' and not 0x80 <= ord(ch) < 0xA0)
    return out.strip()[:COMMENT_MAX]


def symbol_icon(sym):
    """ (table, code) -> (icon file name or None, overlay char or None). Same mapping as the GUI icons
    (fnc/aprs_icon_draw): '/' -> 0-NN, '\\' -> 1-NN, overlay 0-9/A-Z -> alternate base 1-NN + char. """
    from fnc.aprs_icon_draw import icon_file_name, normalize_key   # Pillow only, no Tk
    key = normalize_key(sym)
    if key is None:
        return None, None
    table, code = key
    if table in ('/', '\\'):
        return icon_file_name(table, code), None
    return icon_file_name('\\', code), table


def _number(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    if value != value or value in (float('inf'), float('-inf')):
        return None
    return float(value)


def _epoch(value):
    if isinstance(value, datetime):
        return value.timestamp()
    return _number(value)


def _position(ent):
    pos = ent.get('position')
    if not isinstance(pos, (tuple, list)) or len(pos) != 2:
        return None
    lat, lon = _number(pos[0]), _number(pos[1])
    if lat is None or lon is None or (lat == 0.0 and lon == 0.0):
        return None
    if not (-90.0 <= lat <= 90.0 and -180.0 <= lon <= 180.0):
        return None
    return lat, lon


def in_bbox(lat: float, lon: float, bbox) -> bool:
    if bbox is None:
        return True
    south, west, north, east = (float(v) for v in bbox)
    if not south <= lat <= north:
        return False
    if west <= east:
        return west <= lon <= east
    return lon >= west or lon <= east        # crosses the date line


def _wx(ent):
    weather = ent.get('weather')
    if not isinstance(weather, dict) or not weather:
        return None
    return {key: _number(weather.get(src)) for key, src in WX_KEYS}


def _wind_from_course(wx: dict, course, speed):
    """ Weather report with position (APRS101 ch. 12, symbol '_'): the course/speed field holds wind
    direction and speed in mph. aprslib reads it as course and speed (knots -> km/h), so the map showed
    a course and a speed for a weather station and no wind. Moved into wx; returns (course, speed) = None. """
    if wx.get('dir') is None and course is not None:
        wx['dir'] = course
    if wx.get('wind') is None and speed is not None:
        wx['wind'] = round(speed / KMH_PER_KNOT * MS_PER_MPH, 2)
    return None, None


def make_item(ent: dict, kind: str):
    """ one copied node / object entry -> map item, or None (no position, killed object, no time) """
    pos = _position(ent)
    last = _epoch(ent.get('rx_time'))
    if pos is None or last is None:
        return None
    if kind == 'object' and ent.get('alive') is False:
        return None
    sym = ent.get('symbol') or ('', '')
    sym = (str(sym[0]), str(sym[1])) if isinstance(sym, (tuple, list)) and len(sym) == 2 else ('', '')
    icon, overlay = symbol_icon(sym)
    wx = _wx(ent)
    if kind == 'station' and wx is not None:
        kind = 'wx'
    course, speed = _number(ent.get('course')), _number(ent.get('speed'))
    if wx is not None and sym[1] == '_':
        course, speed = _wind_from_course(wx, course, speed)
    return {
        'id':       str(ent.get('node_id', '')),
        'kind':     kind,
        'lat':      pos[0],
        'lon':      pos[1],
        'sym':      sym,
        'icon':     icon,
        'overlay':  overlay,
        'last':     last,
        'via':      'is' if ent.get('port_id') == APRS_INET_PORT_ID else 'rf',
        'reporter': str(ent['reporter']) if kind in ('object', 'item') and ent.get('reporter') else None,
        'course':   course,
        'speed':    speed,
        'alt':      _number(ent.get('altitude')),
        'wx':       wx,
        'comment':  clean_comment(ent.get('comment')),
    }


def _clamp(value, lo_hi, default):
    try:
        value = int(value)
    except (TypeError, ValueError):
        return default
    return max(lo_hi[0], min(lo_hi[1], value))


def own_station(aprs_main):
    """ own position from the APRS locator (ais_loc, as in the own beacon), call and symbol from the first
    enabled beacon; None without locator """
    from cfg.popt_config import POPT_CFG
    from fnc.loc_fnc import locator_to_coordinates
    loc = getattr(aprs_main, 'ais_loc', '') or ''
    if not loc:
        return None
    lat, lon = locator_to_coordinates(loc)
    if not lat and not lon:
        return None
    call, sym = '', ('', '')
    for cfg in POPT_CFG.get_APRS_beacon_cfg().values():
        if cfg.get('be_enabled', False) and cfg.get('be_from', 'NOCALL') != 'NOCALL':
            call = str(cfg.get('be_from', ''))
            symbol = cfg.get('be_symbol', '')
            if isinstance(symbol, str) and len(symbol) == 2:
                sym = (symbol[0], symbol[1])
            break
    if not call:
        call = str(POPT_CFG.get_CFG_aprs_ais().get('ais_call', '') or '')
    icon, overlay = symbol_icon(sym)
    return {'call': call, 'lat': float(lat), 'lon': float(lon), 'sym': sym, 'icon': icon, 'overlay': overlay}


def build_snapshot(nodes, objects, own=None, bbox=None, max_age_s=7200, limit=2000, now=None) -> dict:
    """ pure core: copied node / object entries -> snapshot dict (outside of any lock) """
    now = time.time() if now is None else now
    max_age_s = _clamp(max_age_s, MAX_AGE_RANGE, 7200)
    limit = _clamp(limit, LIMIT_RANGE, 2000)
    if bbox is not None and len(bbox) != 4:
        raise ValueError('bbox needs (south, west, north, east)')
    cutoff = now - max_age_s
    items = []
    for kind, entries in (('station', nodes), ('object', objects)):
        for ent in entries:
            item = make_item(ent, kind)
            if item is None or item['last'] < cutoff:
                continue
            if not in_bbox(item['lat'], item['lon'], bbox):
                continue
            items.append(item)
    items.sort(key=lambda i: i['last'], reverse=True)
    return {'enabled': True, 'own': own, 'items': items[:limit], 'truncated': len(items) > limit}


def aprs_map_snapshot(aprs_main, bbox=None, max_age_s=7200, limit=2000, now=None) -> dict:
    """ read-only snapshot for the web map; aprs_main None (APRS off) -> enabled False """
    if aprs_main is None or not hasattr(aprs_main, 'map_rows'):
        return empty_snapshot()
    nodes, objects = aprs_main.map_rows()
    return build_snapshot(nodes, objects, own=own_station(aprs_main), bbox=bbox,
                          max_age_s=max_age_s, limit=limit, now=now)


TRACK_IDS_MAX = 500


def aprs_map_tracks(aprs_main, ids, max_age_s=None, now=None) -> dict:
    """ APRS>WEB-3: tracks of the given stations/objects for the web map; read only.
        -> {'enabled': bool, 'tracks': {id: [[ts, lat, lon], ...] oldest first}}
        At most TRACK_IDS_MAX ids per call; unknown ids and ids without points are left out. Positions only:
        no paths, comments or messages. max_age_s is capped by the configured age (aprs_track_age_min). """
    store = getattr(aprs_main, 'tracks', None)
    if store is None or not getattr(store, 'enabled', False):
        return {'enabled': False, 'tracks': {}}
    if isinstance(ids, str):
        ids = [ids]
    if max_age_s is not None:
        max_age_s = _clamp(max_age_s, MAX_AGE_RANGE, MAX_AGE_RANGE[1])
    tracks = {}
    for ident in list(ids or ())[:TRACK_IDS_MAX]:
        ident = str(ident)[:16]
        points = store.track(ident, max_age_s=max_age_s, now=now)
        if points:
            tracks[ident] = [[int(ts), lat, lon] for ts, lat, lon in points]
    return {'enabled': True, 'tracks': tracks}


TRACK_POINTS_MAX = 200


def aprs_map_track(aprs_main, call, max_age_s=None, max_points=TRACK_POINTS_MAX, now=None) -> dict:
    """ WEB>APRS-6: the track of one selected station/object for the web map; read only.
        -> {'call': str, 'points': [(ts, lat, lon), ...] oldest first, 'truncated': bool}
        Unknown call, no track or tracks off: empty list. max_points 1..200, the newest are kept. """
    call = str(call or '').strip()[:16]
    max_points = _clamp(max_points, (1, TRACK_POINTS_MAX), TRACK_POINTS_MAX)
    store = getattr(aprs_main, 'tracks', None)
    if not call or store is None or not getattr(store, 'enabled', False):
        return {'call': call, 'points': [], 'truncated': False}
    if max_age_s is not None:
        max_age_s = _clamp(max_age_s, MAX_AGE_RANGE, MAX_AGE_RANGE[1])
    points = store.track(call, max_age_s=max_age_s, now=now)
    return {'call': call, 'points': [(int(ts), lat, lon) for ts, lat, lon in points[-max_points:]],
            'truncated': len(points) > max_points}

