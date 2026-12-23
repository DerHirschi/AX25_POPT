"""
    PoPT - hourly counters in memory for the statistics hub (Tk-free, thread safe, cheap).

    For sources that only count since start (no database): the owner calls add()/seen() where it counts,
    the statistics provider reads hours() for its series. Kept HOURS hours, lost at restart (like the
    counters themselves).

        ring = HourlyCounters()
        ring.add('rx_text')               # one more text message in this hour
        ring.add('tx_ax25', 2)
        ring.seen('nodes', call)          # distinct ids per hour (e.g. mesh nodes heard)
        ring.hours(start, end)            # [(hour start epoch, {name: count})] oldest first, only hours with data

    Hour = local clock hour (as core/statistics/periods.bucket_of 'hour'). add() and seen() take one lock,
    no allocation in the common case.
"""
import threading
import time
from collections import OrderedDict
from datetime import datetime

HOURS = 48
MAX_IDS_PER_HOUR = 5000     # seen(): more distinct ids than this in one hour are counted, not stored


def hour_start(ts: float) -> float:
    """ start of the local clock hour of ts (epoch seconds) """
    # as periods.bucket_of(datetime.fromtimestamp(ts), 'hour'): fold-safe in the repeated October hour
    # (mktime with isdst=-1 picked either pass of that hour)
    return datetime.fromtimestamp(ts).replace(minute=0, second=0, microsecond=0).timestamp()


class HourlyCounters:
    def __init__(self, hours: int = HOURS, clock=time.time):
        self._hours = max(1, int(hours))
        self._clock = clock
        self._lock = threading.Lock()
        self._data = OrderedDict()          # hour start -> {name: count}
        self._ids = {}                      # {current hour start: {name: set of ids}}  (seen())
        self._cur = None                    # (hour start, counts dict, ids dict) of the current hour
        self._cur_until = 0.0

    def _bucket(self, now):
        if self._cur is None or not (self._cur[0] <= now < self._cur_until):
            start = hour_start(now)
            counts = self._data.get(start)
            if counts is None:
                counts = self._data[start] = {}
                while len(self._data) > self._hours:
                    self._data.popitem(last=False)
            # only the current hour needs its ids; past hours keep their counts (memory: a full APRS-IS feed
            # holds thousands of ids per hour, 48 hours of them grew without need, soak CORE>APRS-4)
            self._ids = {start: self._ids.get(start, {})}
            self._cur = (start, counts, self._ids[start])
            self._cur_until = start + 3600.0
        return self._cur

    def add(self, name: str, n: int = 1):
        with self._lock:
            _start, counts, _ids = self._bucket(self._clock())
            counts[name] = counts.get(name, 0) + n

    def seen(self, name: str, ident):
        """ count ident once per hour under name """
        with self._lock:
            _start, counts, ids = self._bucket(self._clock())
            known = ids.get(name)
            if known is None:
                known = ids[name] = set()
            if ident in known:
                return
            if len(known) < MAX_IDS_PER_HOUR:
                known.add(ident)
            counts[name] = counts.get(name, 0) + 1

    def hours(self, start: float = 0.0, end: float = None) -> list:
        """ [(hour start, {name: count})] with start <= hour < end, oldest first (copies) """
        end = float('inf') if end is None else end
        lo = hour_start(start) if start else 0.0
        with self._lock:
            return sorted((h, dict(c)) for h, c in self._data.items() if lo <= h < end)

    def total(self, name: str, start: float = 0.0, end: float = None) -> int:
        return sum(c.get(name, 0) for _h, c in self.hours(start, end))

    def clear(self):
        with self._lock:
            self._data.clear()
            self._ids.clear()
            self._cur = None
