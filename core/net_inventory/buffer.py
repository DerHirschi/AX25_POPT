"""Network inventory: buffer between the suppliers and the DB writer (DATENMODELL_NETZINVENTAR.md sections 4, 5, 16.3).

Per tick the same station, source and port become ONE entry (DB>USERDB-2: summing up before the DB is a must).
Windows of 10 minutes are counted once per (station, source, port) and once per station, also across ticks
(U1: a station seen every minute counts 1 per window, not 10). Thread-safe, never blocks for long, bounded.
"""
import threading
import time
from collections import Counter

from core.net_inventory import catalog as cat

_REMEMBER_FACTOR = 2        # remembered window keys: buffer_max * this


def utc_day(ts) -> str:
    return time.strftime('%Y-%m-%d', time.gmtime(ts))


class StationEntry:
    """ What one tick knows about one station from one source on one port. """
    __slots__ = ('call', 'src', 'port', 'first', 'last', 'first_seen', 'fields', 'days', 'new_windows')

    def __init__(self, call, src, port):
        self.call, self.src, self.port = call, src, port
        self.first = self.last = None
        self.first_seen = None
        self.fields = {}            # newest value of typ/how/alias/hidden/software/lat/lon/loc/mobile
        self.days = {}              # day -> [n new windows, first ts, last ts, frames, bytes]
        self.new_windows = 0


class LinkEntry:
    __slots__ = ('a', 'b', 'kind', 'port', 'src', 'first', 'last', 'n', 'quality', 'days')

    def __init__(self, a, b, kind, port, src):
        self.a, self.b, self.kind, self.port, self.src = a, b, kind, port, src
        self.first = self.last = None
        self.n = 0
        self.quality = None
        self.days = {}              # day -> [n, q_min, q_max, q_last, first ts, last ts]


class Drained:
    """ Content of one tick: stations[(call, src, port)], links[(a, b, kind, port)], station_windows[call]. """

    def __init__(self, stations, links, station_windows):
        self.stations = stations
        self.links = links
        self.station_windows = station_windows

    def calls(self) -> list:
        return sorted({key[0] for key in self.stations})


class InventoryBuffer:
    def __init__(self, buffer_max: int = cat.DEFAULTS['buffer_max']):
        self.buffer_max = buffer_max
        self._lock = threading.Lock()
        self._stations = {}
        self._links = {}
        self._station_windows = Counter()   # call -> new windows in this tick (all sources)
        self._last_win = {}                 # (call, src, port) -> last counted window
        self._last_win_call = {}            # call -> last counted window
        self.dropped = Counter()

    def __len__(self):
        return len(self._stations)

    @staticmethod
    def _remember(mapping: dict, key, win, limit: int) -> bool:
        """ True if win is a new window for key. Forgets the oldest half when the map is full. """
        if mapping.get(key, -1) >= win:
            return False
        mapping[key] = win
        if len(mapping) > limit:
            for old in sorted(mapping, key=mapping.get)[:len(mapping) // 2]:
                del mapping[old]
        return True

    def add(self, sights=(), links=()):
        """ Checked entries (validate.check_batch). Over buffer_max new stations are dropped and counted. """
        limit = self.buffer_max * _REMEMBER_FACTOR
        with self._lock:
            for s in sights:
                key = (s['call'], s['src'], s['port'])
                ent = self._stations.get(key)
                if ent is None:
                    if len(self._stations) >= self.buffer_max:
                        self.dropped['buffer_full'] += 1
                        continue
                    ent = self._stations[key] = StationEntry(*key)
                ts = s['ts']
                ent.first = ts if ent.first is None else min(ent.first, ts)
                if ent.last is None or ts >= ent.last:
                    ent.last = ts
                    ent.fields.update((k, s[k]) for k in ('typ', 'how', 'alias', 'hidden', 'software', 'lat', 'lon',
                                                          'loc', 'mobile') if k in s)
                if 'first_seen' in s:
                    ent.first_seen = s['first_seen'] if ent.first_seen is None else min(ent.first_seen,
                                                                                         s['first_seen'])
                day = ent.days.setdefault(utc_day(ts), [0, ts, ts, None, None])
                day[1], day[2] = min(day[1], ts), max(day[2], ts)
                for i, k in ((3, 'frames'), (4, 'bytes')):
                    if k in s:
                        day[i] = (day[i] or 0) + s[k]
                win = ts // cat.WINDOW_S
                if self._remember(self._last_win, key, win, limit):
                    day[0] += 1
                    ent.new_windows += 1
                if self._remember(self._last_win_call, s['call'], win, limit):
                    self._station_windows[s['call']] += 1
            for x in links:
                key = (x['a'], x['b'], x['kind'], x['port'])
                ent = self._links.get(key)
                if ent is None:
                    if len(self._links) >= self.buffer_max:
                        self.dropped['buffer_full'] += 1
                        continue
                    ent = self._links[key] = LinkEntry(*key, x['src'])
                ts = x['ts']
                ent.first = ts if ent.first is None else min(ent.first, ts)
                ent.n += 1
                q = x.get('quality')
                if ent.last is None or ts >= ent.last:
                    ent.last, ent.src = ts, x['src']
                    if q is not None:
                        ent.quality = q
                day = ent.days.setdefault(utc_day(ts), [0, None, None, None, ts, ts])
                day[0] += 1
                day[4], day[5] = min(day[4], ts), max(day[5], ts)
                if q is not None:
                    day[1] = q if day[1] is None else min(day[1], q)
                    day[2] = q if day[2] is None else max(day[2], q)
                    day[3] = q

    def drain(self) -> Drained:
        """ Everything collected since the last drain; the buffer is empty afterwards. """
        with self._lock:
            out = Drained(self._stations, self._links, self._station_windows)
            self._stations, self._links, self._station_windows = {}, {}, Counter()
        return out

    def put_back(self, drained: Drained):
        """ A tick that could not be written comes back once (counted windows stay counted). """
        with self._lock:
            for key, old in drained.stations.items():
                cur = self._stations.get(key)
                if cur is None:
                    if len(self._stations) >= self.buffer_max:
                        self.dropped['buffer_full'] += 1
                        continue
                    self._stations[key] = old
                    continue
                cur.first = min(cur.first, old.first)
                for k, v in old.fields.items():
                    cur.fields.setdefault(k, v)         # the newer tick wins
                if old.first_seen is not None:
                    cur.first_seen = old.first_seen if cur.first_seen is None else min(cur.first_seen,
                                                                                       old.first_seen)
                cur.new_windows += old.new_windows
                for day, o in old.days.items():
                    c = cur.days.setdefault(day, [0, o[1], o[2], None, None])
                    c[0] += o[0]
                    c[1], c[2] = min(c[1], o[1]), max(c[2], o[2])
                    for i in (3, 4):
                        if o[i] is not None:
                            c[i] = (c[i] or 0) + o[i]
            for key, old in drained.links.items():
                cur = self._links.get(key)
                if cur is None:
                    if len(self._links) >= self.buffer_max:
                        self.dropped['buffer_full'] += 1
                        continue
                    self._links[key] = old
                    continue
                cur.first, cur.n = min(cur.first, old.first), cur.n + old.n
                if cur.quality is None:
                    cur.quality = old.quality
                for day, o in old.days.items():
                    c = cur.days.setdefault(day, [0, None, None, o[3], o[4], o[5]])
                    c[0] += o[0]
                    c[4], c[5] = min(c[4], o[4]), max(c[5], o[5])
                    for i, fn in ((1, min), (2, max)):
                        if o[i] is not None:
                            c[i] = o[i] if c[i] is None else fn(c[i], o[i])
                    if c[3] is None:
                        c[3] = o[3]
            self._station_windows.update(drained.station_windows)
