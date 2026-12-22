"""
Sensor history for the statistics provider 'sensors' (DEV-Automation S3b). Tk-free, stdlib only.

Per sensor gauge buckets in local time (core/statistics/periods.py, DST safe):

    minute buckets  48 h        [min, max, sum, count]
    hour buckets    400 days    [min, max, sum, count, minutes with data]
    day             computed from the hour buckets

Spec rule 3: gauges as min/max/sum+count, never stored means. Values are metric (store units).
Saved as JSON when PoPT ends and loaded at the start (data/automation/sensor_history.json); a
broken or missing file just starts empty. Nothing confidential in it: sensor names and numbers.
"""
import json
import math
import os
import tempfile
import threading
import time
from datetime import datetime

from cfg.logger_config import logger
from core.statistics.periods import bucket_of

MINUTE_KEEP = 48 * 3600
HOUR_KEEP = 400 * 86400
PRUNE_EVERY = 60.0
FILE_VERSION = 1


def _num(value):
    if isinstance(value, bool):
        return float(value)
    try:
        val = float(value)
    except (TypeError, ValueError):
        return None
    return val if math.isfinite(val) else None


class SensorHistory:
    def __init__(self, minute_keep=MINUTE_KEEP, hour_keep=HOUR_KEEP, clock=time.time):
        self._lock = threading.Lock()
        self._minute = {}           # name: {bucket: [min, max, sum, n]}
        self._hour = {}             # name: {bucket: [min, max, sum, n, minutes]}
        self._kind = {}             # name: kind
        self._minute_keep = minute_keep
        self._hour_keep = hour_keep
        self._clock = clock
        self._next_prune = 0.0

    # ---------------------------------------------------------------- write
    def add(self, name: str, kind: str, value, ts: float = None):
        val = _num(value)
        if val is None:
            return
        ts = self._clock() if ts is None else float(ts)
        dt = datetime.fromtimestamp(ts)
        b_min, b_hour = bucket_of(dt, 'minute'), bucket_of(dt, 'hour')
        with self._lock:
            self._kind[name] = kind
            mins = self._minute.setdefault(name, {})
            new_minute = b_min not in mins
            acc = mins.setdefault(b_min, [val, val, 0.0, 0])
            acc[0] = min(acc[0], val)
            acc[1] = max(acc[1], val)
            acc[2] += val
            acc[3] += 1
            acc = self._hour.setdefault(name, {}).setdefault(b_hour, [val, val, 0.0, 0, 0])
            acc[0] = min(acc[0], val)
            acc[1] = max(acc[1], val)
            acc[2] += val
            acc[3] += 1
            if new_minute:
                acc[4] += 1
        if ts >= self._next_prune:
            self._next_prune = ts + PRUNE_EVERY
            self.prune(ts)

    def prune(self, now: float = None):
        now = self._clock() if now is None else now
        with self._lock:
            for data, keep in ((self._minute, self._minute_keep), (self._hour, self._hour_keep)):
                for name in list(data):
                    buckets = data[name]
                    for b in [b for b in buckets if b < now - keep]:
                        del buckets[b]
                    if not buckets:
                        del data[name]
            for name in [n for n in self._kind if n not in self._hour and n not in self._minute]:
                del self._kind[name]

    # ---------------------------------------------------------------- read
    def names(self, kind: str = None) -> list:
        with self._lock:
            return sorted(n for n, k in self._kind.items() if kind is None or k == kind)

    def kind(self, name: str):
        with self._lock:
            return self._kind.get(name)

    def buckets(self, name: str, start: float, end: float, resolution: str) -> dict:
        """ {bucket start: [min, max, sum, n, minutes]} overlapping [start, end) """
        with self._lock:
            if resolution == 'minute':
                src = self._minute.get(name, {})
                return {b: list(acc) + [1] for b, acc in src.items() if start - 60 < b < end}
            hours = {b: list(acc) for b, acc in self._hour.get(name, {}).items()
                     if start - 86400 * 2 < b < end}
        if resolution == 'hour':
            return {b: acc for b, acc in hours.items() if start - 3600 < b < end}
        days = {}
        for b, acc in hours.items():
            day = bucket_of(datetime.fromtimestamp(b), 'day')
            if not start - 90000 < day < end:
                continue
            cur = days.get(day)
            if cur is None:
                days[day] = list(acc)
                continue
            cur[0] = min(cur[0], acc[0])
            cur[1] = max(cur[1], acc[1])
            cur[2] += acc[2]
            cur[3] += acc[3]
            cur[4] += acc[4]
        return days

    def oldest(self) -> dict:
        """ {resolution: oldest bucket start} for coverage() """
        with self._lock:
            mins = [min(b) for b in self._minute.values() if b]
            hours = [min(b) for b in self._hour.values() if b]
        out = {}
        if mins:
            out['minute'] = min(mins)
        if hours:
            out['hour'] = min(hours)
            out['day'] = bucket_of(datetime.fromtimestamp(min(hours)), 'day')
        return out

    # ---------------------------------------------------------------- file
    def to_dict(self) -> dict:
        with self._lock:
            return {
                'version': FILE_VERSION,
                'kind': dict(self._kind),
                'minute': {n: {str(int(b)): acc for b, acc in d.items()} for n, d in self._minute.items()},
                'hour': {n: {str(int(b)): acc for b, acc in d.items()} for n, d in self._hour.items()},
            }

    def from_dict(self, data: dict):
        if not isinstance(data, dict) or data.get('version') != FILE_VERSION:
            raise ValueError('unknown sensor history format')

        def _load(section, width):
            out = {}
            for name, buckets in (data.get(section) or {}).items():
                rows = {}
                for b, acc in (buckets or {}).items():
                    if isinstance(acc, list) and len(acc) == width and all(_num(x) is not None for x in acc):
                        rows[float(b)] = [float(acc[0]), float(acc[1]), float(acc[2]), int(acc[3])] + \
                                         [int(x) for x in acc[4:]]
                if rows:
                    out[str(name)] = rows
            return out
        minute, hour = _load('minute', 4), _load('hour', 5)
        kinds = {str(n): str(k) for n, k in (data.get('kind') or {}).items()}
        with self._lock:
            self._minute, self._hour = minute, hour
            self._kind = {n: k for n, k in kinds.items() if n in minute or n in hour}
        self.prune()

    def save(self, path: str) -> bool:
        """ atomic: own temp file (mkstemp, so the autosave and the save at stop never share one) +
        os.replace. On a full disk the old file stays as it was and no half temp file is left behind
        (bug hunt R42). The folder of path is made only below an existing one, never the data folder itself.
        """
        tmp = None
        try:
            folder = os.path.dirname(path) or '.'
            if not subfolder_ready(folder):
                logger.error(f"Sensors: history not saved: {os.path.dirname(folder) or '.'} is gone")
                return False
            fd, tmp = tempfile.mkstemp(dir=folder, prefix='.sensor_history_')
            with os.fdopen(fd, 'w', encoding='utf-8') as f:
                json.dump(self.to_dict(), f, separators=(',', ':'))
            os.replace(tmp, path)
            tmp = None
            return True
        except (OSError, TypeError, ValueError) as ex:
            logger.error(f"Sensors: history not saved: {ex}")
            return False
        finally:
            if tmp is not None:
                try:
                    os.remove(tmp)
                except OSError as ex:
                    logger.warning(f"Sensors: temp file {tmp} not removed: {ex}")

    def load(self, path: str) -> bool:
        if not os.path.isfile(path):
            return False
        try:
            with open(path, 'r', encoding='utf-8') as f:
                self.from_dict(json.load(f))
            return True
        except (OSError, ValueError, TypeError, AttributeError) as ex:
            logger.warning(f"Sensors: history file ignored ({ex})")
            return False


def subfolder_ready(folder: str) -> bool:
    """ folder exists, or is made when its parent (the data folder) exists. Never makes the parent: when the data
    folder was removed or renamed while PoPT ran, a new half one would be left behind (bug hunt R42, DEV-Core
    CORE>PLAN-AUTOMATION-17, diag F). """
    if os.path.isdir(folder):
        return True
    if not os.path.isdir(os.path.dirname(os.path.abspath(folder))):
        return False
    try:
        os.mkdir(folder)
    except FileExistsError:
        pass                # made by another thread meanwhile: fine, checked below
    return os.path.isdir(folder)


HISTORY = SensorHistory()
