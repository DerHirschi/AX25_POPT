"""
    PoPT - APRS position history (tracks) for the web map (APRS>WEB-3). Tk-free, in memory only.

    Per station (or object) the last positions, newest last, bounded three ways:
        aprs_track_points    points per station (default 20, 0 = off)
        aprs_track_age_min   age of a point (default 120 min)
        aprs_track_max       stations with a track (default 5000); the longest unheard go first
    A point is only added when the position changed (a fixed station that beacons every 10 min keeps one
    point). Received data only; nothing here sends anything.

        store = TrackStore(points=20, age_s=7200, max_ids=5000)
        store.add('MD1ABC', ts, lat, lon)
        store.track('MD1ABC') -> [(ts, lat, lon), ...] oldest first
"""
import threading
import time
from collections import OrderedDict, deque

TRACK_POINTS_DEFAULT = 20
TRACK_AGE_MIN_DEFAULT = 120
TRACK_MAX_DEFAULT = 5000
POINTS_RANGE = (0, 500)
AGE_MIN_RANGE = (5, 1440)
TRACK_MAX_RANGE = (100, 50000)
TRACK_KEYS = ('aprs_track_points', 'aprs_track_age_min', 'aprs_track_max')
_DEFAULTS = {'aprs_track_points': TRACK_POINTS_DEFAULT, 'aprs_track_age_min': TRACK_AGE_MIN_DEFAULT,
             'aprs_track_max': TRACK_MAX_DEFAULT}
_RANGES = {'aprs_track_points': POINTS_RANGE, 'aprs_track_age_min': AGE_MIN_RANGE,
           'aprs_track_max': TRACK_MAX_RANGE}
SAME_POS = 1e-5     # degrees (about 1 m): the same position, no new point


def track_limits(cfg) -> tuple:
    """ aprs_ais config -> (points, age_s, max_ids), clamped """
    cfg = cfg if isinstance(cfg, dict) else {}
    values = []
    for key in TRACK_KEYS:
        low, high = _RANGES[key]
        try:
            value = int(cfg.get(key, _DEFAULTS[key]))
        except (TypeError, ValueError):
            value = _DEFAULTS[key]
        values.append(min(max(value, low), high))
    return values[0], values[1] * 60, values[2]


def track_limits_from_text(points_text, age_text, max_text):
    """ settings tab -> ({key: value}, bad keys); clamped """
    values, bad = {}, []
    for key, text in zip(TRACK_KEYS, (points_text, age_text, max_text)):
        low, high = _RANGES[key]
        try:
            value = int(str(text).strip())
        except (TypeError, ValueError):
            value = _DEFAULTS[key]
            bad.append(key)
        values[key] = min(max(value, low), high)
    return values, bad


def _valid(lat, lon) -> bool:
    try:
        lat, lon = float(lat), float(lon)
    except (TypeError, ValueError):
        return False
    return -90.0 <= lat <= 90.0 and -180.0 <= lon <= 180.0 and (lat, lon) != (0.0, 0.0)


class TrackStore:
    def __init__(self, points=TRACK_POINTS_DEFAULT, age_s=TRACK_AGE_MIN_DEFAULT * 60, max_ids=TRACK_MAX_DEFAULT,
                 clock=time.time):
        self._lock = threading.Lock()
        self._tracks = OrderedDict()        # id -> deque[(ts, lat, lon)], newest heard station last
        self._clock = clock
        self._points = self._age_s = self._max_ids = 0
        self.set_limits((points, age_s, max_ids))

    def set_limits(self, limits):
        points, age_s, max_ids = limits
        with self._lock:
            self._points, self._age_s, self._max_ids = int(points), float(age_s), int(max_ids)
            if self._points <= 0:
                self._tracks.clear()
                return
            for key in list(self._tracks):
                old = self._tracks[key]
                if old.maxlen != self._points:
                    self._tracks[key] = deque(old, maxlen=self._points)
            self._trim()

    @property
    def enabled(self) -> bool:
        return self._points > 0

    def add(self, ident: str, ts, lat, lon):
        if self._points <= 0 or not ident or not _valid(lat, lon):
            return
        try:
            ts = float(ts)
        except (TypeError, ValueError):
            ts = self._clock()
        point = (ts, round(float(lat), 6), round(float(lon), 6))
        with self._lock:
            track = self._tracks.get(ident)
            if track is None:
                track = self._tracks[ident] = deque(maxlen=self._points)
            else:
                self._tracks.move_to_end(ident)
                if track and abs(track[-1][1] - point[1]) < SAME_POS and abs(track[-1][2] - point[2]) < SAME_POS:
                    track[-1] = point           # same place: only the time moves on
                    return
            track.append(point)
            self._trim()

    def _trim(self):
        """ under the lock: stations beyond max_ids, longest unheard first """
        while len(self._tracks) > self._max_ids:
            self._tracks.popitem(last=False)

    def purge(self, now=None):
        """ drop points older than age_s (and empty tracks); returns the number of dropped points """
        now = self._clock() if now is None else now
        cutoff = now - self._age_s
        dropped = 0
        with self._lock:
            for key in list(self._tracks):
                track = self._tracks[key]
                while track and track[0][0] < cutoff:
                    track.popleft()
                    dropped += 1
                if not track:
                    del self._tracks[key]
        return dropped

    def track(self, ident: str, max_age_s=None, now=None) -> list:
        """ copy, oldest first; only points younger than max_age_s (and age_s) """
        now = self._clock() if now is None else now
        age = self._age_s if max_age_s is None else min(float(max_age_s), self._age_s)
        with self._lock:
            points = list(self._tracks.get(ident, ()))
        return [p for p in points if p[0] >= now - age]

    def __len__(self):
        with self._lock:
            return len(self._tracks)
