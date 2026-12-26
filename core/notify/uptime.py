"""
Uptime journal for the monthly status report (PRIO 54, SKIZZE.md §2.4a). The statistics know no runtime of
the station, so this small journal keeps one entry per PoPT run: [start, last heartbeat]. The heartbeat is
written every BEAT_S seconds and at a clean stop, so a crash is known to within BEAT_S.
Version 2 (R42 H1) adds a third field per run: 1 = ended cleanly (close()), 0 = running or crashed. Runs of
version 1 files have None (unknown) and never count as a crash.

The report reads only sums from it (uptime in % and downtime as a total for a month), never the times.
The file holds nothing else (no calls, no addresses). Ticked by the notify hub like the report job.
Tk-free, standard library only.
"""
import json
import os
import threading
import time
from datetime import datetime

from cfg.logger_config import logger

FILE_NAME = 'notify_uptime.json'
BEAT_S = 600.0                  # heartbeat; also the uncertainty of the end of a run after a crash
KEEP_S = 400 * 86400            # runs older than this are dropped (13 months and a bit)
RUNS_MAX = 5000


def default_path() -> str:
    from cfg.constant import CFG_data_path
    return os.path.join(CFG_data_path, FILE_NAME)


class UptimeJournal:
    def __init__(self, path=None, clock=time.time, beat_s: float = BEAT_S):
        self._path = path if path is not None else default_path()
        self._clock = clock
        self._beat = beat_s
        self._lock = threading.Lock()
        self._runs = None               # loaded on first use
        self._current = None            # [start, last, clean] of this run
        self._prev = None               # [start, last, clean] of the run before, set by _ensure()
        self._next_beat = 0.0
        self._warned = False

    # ------------------------------------------------------------ file
    def _load(self) -> list:
        try:
            with open(self._path, 'r', encoding='ascii') as fh:
                data = json.load(fh)
        except FileNotFoundError:
            return []
        except (OSError, ValueError) as ex:
            logger.warning(f"Uptime journal: not readable, starting a new one ({type(ex).__name__})")
            return []
        runs = data.get('runs') if isinstance(data, dict) else None
        out = []
        for run in runs if isinstance(runs, list) else ():
            if (isinstance(run, list) and len(run) == 2 and all(isinstance(v, (int, float)) for v in run)
                    and run[0] <= run[1]):
                out.append([float(run[0]), float(run[1]), None])          # version 1: end unknown
            elif (isinstance(run, list) and len(run) == 3 and all(isinstance(v, (int, float)) for v in run[:2])
                    and run[0] <= run[1] and run[2] in (0, 1, None) and not isinstance(run[2], float)):
                out.append([float(run[0]), float(run[1]), None if run[2] is None else int(run[2])])
        return out

    def _save(self):
        tmp = self._path + '.tmp'
        folder = os.path.dirname(self._path)
        if folder and not os.path.isdir(folder):
            # the data folder went away while running (renamed, unmounted): never create a new, half one
            # (CORE>PLAN-HEADLESS-20 case F); the sums of this run are lost, the old journal stays intact
            if not self._warned:
                self._warned = True
                logger.warning(f"Uptime journal: not written, folder {folder} is missing")
            return
        try:
            with open(tmp, 'w', encoding='ascii') as fh:
                json.dump({'version': 2, 'runs': self._runs}, fh)
            os.replace(tmp, self._path)
            self._warned = False
        except OSError as ex:
            if not self._warned:            # once until it works again
                self._warned = True
                logger.warning(f"Uptime journal: not written ({type(ex).__name__})")

    def _ensure(self):
        if self._runs is None:
            self._runs = self._load()
            # the run before this one, read once before this run is added (H1: restart after an outage)
            self._prev = list(max(self._runs, key=lambda r: (r[1], r[0]))) if self._runs else None

    # ------------------------------------------------------------ hub job
    def tick(self, now: float = None):
        now = self._clock() if now is None else now
        if now < self._next_beat:
            return
        self._next_beat = now + self._beat
        with self._lock:
            self._ensure()
            if self._current is None:
                self._current = [now, now, 0]
                self._runs.append(self._current)
            else:
                self._current[1] = max(self._current[1], now)
            cut = now - KEEP_S
            self._runs = [r for r in self._runs if r[1] >= cut][-RUNS_MAX:]
            if self._current not in self._runs:
                self._runs.append(self._current)
            self._save()

    def close(self):
        """ Clean stop: the end of this run is exact """
        with self._lock:
            if self._current is None:
                return
            self._current[1] = max(self._current[1], self._clock())
            self._current[2] = 1
            self._save()

    def unclean_outage(self, now: float = None):
        """ Seconds since the last heartbeat of the previous run if that run did not end cleanly (crash, power cut,
            kill), else None. The real outage is up to BEAT_S shorter. Version 1 runs (unknown end): None. """
        now = self._clock() if now is None else now
        with self._lock:
            self._ensure()
            prev = self._prev
        if prev is None or prev[2] != 0:
            return None
        return max(0.0, now - prev[1])

    # ------------------------------------------------------------ report
    def since(self) -> str:
        """ the day the journal begins ('YYYY-MM-DD'), '' without any run: the report says why a month has no data """
        with self._lock:
            self._ensure()
            first = min((r[0] for r in self._runs), default=None)
        return '' if first is None else datetime.fromtimestamp(first).strftime('%Y-%m-%d')

    def uptime(self, start: float, end: float, now: float = None):
        """ {'pct', 'down_s', 'complete', 'since' (day only)} for [start, end) up to now, or None without any data.
            complete is False when the journal began after start (first month with the journal). """
        now = self._clock() if now is None else now
        end = min(end, now)
        if end <= start:
            return None
        with self._lock:
            self._ensure()
            runs = [list(r) for r in self._runs]
        if not runs:
            return None
        first = min(r[0] for r in runs)
        if first >= end:
            return None
        base = max(start, first)
        covered, last_end = 0.0, base
        for run_start, run_end in sorted((r[0], r[1]) for r in runs):
            lo, hi = max(run_start, last_end), min(run_end, end)
            if hi > lo:
                covered += hi - lo
                last_end = hi
        span = end - base
        return {'pct': round(min(100.0, covered / span * 100.0), 1), 'down_s': max(0, int(span - covered)),
                'complete': first <= start, 'since': datetime.fromtimestamp(base).strftime('%Y-%m-%d')}
