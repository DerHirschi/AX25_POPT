"""
    PoPT - log ring for the statistics events area (PRIO 71 A2, sketch berichte/SKIZZE_PRIO71_AUDIT.md).

    A logging.Handler (level WARNING) at the root logger keeps the newest log entries in memory for the
    events area and counts them per hour. Core module: no Tk, Python >= 3.8.

    Clean before storing: every text goes through scrub() inside emit(), so the ring never holds the
    plain text - passwords, keys, tokens, URL user:password, call:password, IPv4/IPv6 addresses (masked
    like everywhere else with cfg.log_helpers.mask_host), e-mail addresses. Loggers whose lines carry
    content (log book, command log, file transfer, NET/ROM traffic, PRP admin) keep only level and
    source, never the text.

    Fixed memory for days of operation: at most RING_MAX entries of at most TEXT_MAX characters, the
    hourly counters keep HOURS hours with at most SOURCES_MAX sources. The same line again within
    REPEAT_S seconds raises the repeat count of the entry instead of adding one (a flood does not push
    everything else out).

    The handler never logs itself and never raises (handleError is silent): a failing log line must not
    break the code that logged it. Installed by cfg/logger_config.py (DEV-Logs) with install().
"""
import logging
import threading
import time
from collections import deque

from core.statistics.hourly import HourlyCounters
from core.statistics.scrub import (MASK, RAW_MAX, TEXT_MAX, _default_mask, _is_ipv6, _safe_mask,  # noqa: F401
                                   scrub)                  # the pure cleaning part (R58), names kept here

RING_MAX = 2000             # entries
REPEAT_S = 60.0             # same line again within this time: repeat count
SOURCES_MAX = 40            # distinct sources counted per hour; more go to 'other'
HOURS = 48
NO_TEXT = ('Logbook', 'CmdLog', 'FileTransfer', 'NetRomTraffic', 'PRP-Admin')


def source_of(name: str) -> str:
    """ logger name -> source: first part ('PoPT.x' -> 'PoPT') """
    return (name or 'root').split('.', 1)[0] or 'root'


class LogRing(logging.Handler):
    def __init__(self, ring_max: int = RING_MAX, clock=time.time, mask_host=_default_mask):
        super().__init__(level=logging.WARNING)
        self._clock = clock
        self._mask = mask_host
        self._ring = deque(maxlen=max(1, int(ring_max)))    # [ts, levelno, source, text, repeat]
        self._ring_lock = threading.Lock()
        self._busy = threading.local()
        self._sources = set()
        self.hourly = HourlyCounters(hours=HOURS, clock=clock)
        self.started = clock()
        self.dropped = 0                # lines that could not be taken (never raised)

    # ---------------------------------------------------------------- logging side (any thread)
    def emit(self, record):
        if getattr(self._busy, 'on', False):
            return                      # a log line from inside emit (e.g. the host key file): ignore
        self._busy.on = True
        try:
            self._take(record)
        except Exception:   # a log handler must never raise or log (recursion): count the record as dropped
            self.dropped += 1
        finally:
            self._busy.on = False

    def handleError(self, record):      # never print tracebacks to stderr, never raise
        self.dropped += 1

    def _take(self, record):
        src = source_of(record.name)
        if src in NO_TEXT:
            text = ''
        else:
            try:
                msg = record.getMessage()
            except Exception:   # bad format args: logging reports that itself, keep the raw text
                msg = str(record.msg)
            if record.exc_info and record.exc_info[0] is not None:
                msg = f'{msg} [{record.exc_info[0].__name__}]'      # the type only, no traceback
            text = scrub(msg, self._mask)
        ts = float(getattr(record, 'created', 0.0) or self._clock())
        level = int(record.levelno)
        with self._ring_lock:
            last = self._ring[-1] if self._ring else None
            if last is not None and last[1:4] == [level, src, text] and ts - last[0] <= REPEAT_S:
                last[0] = ts
                last[4] += 1
            else:
                self._ring.append([ts, level, src, text, 1])
            if src not in self._sources:
                if len(self._sources) < SOURCES_MAX:
                    self._sources.add(src)
                else:
                    src = 'other'
        self.hourly.add('alarm' if level >= logging.ERROR else 'warn')
        self.hourly.add('src:' + src)

    # ---------------------------------------------------------------- reading side (hub thread)
    def entries(self, start: float = 0.0, end: float = None) -> list:
        """ [(ts, levelno, source, text, repeat)] oldest first, copies """
        end = self._clock() if end is None else end
        with self._ring_lock:
            items = [tuple(e) for e in self._ring]
        return [e for e in items if start <= e[0] <= end]

    def oldest(self):
        """ epoch second from which the ring is complete: start, or the oldest entry once it is full """
        with self._ring_lock:
            full = len(self._ring) == self._ring.maxlen
            first = self._ring[0][0] if self._ring else None
        return first if full and first is not None else self.started

    def __len__(self):
        with self._ring_lock:
            return len(self._ring)


_RING = None
_RING_LOCK = threading.Lock()


def get_ring():
    """ the installed ring, None before install() """
    return _RING


def install(logger=None, ring_max: int = RING_MAX) -> LogRing:
    """ add the ring to logger (default: the root logger) once; returns it. For cfg/logger_config.py. """
    global _RING
    target = logger if logger is not None else logging.getLogger()
    with _RING_LOCK:
        if _RING is None:
            _RING = LogRing(ring_max=ring_max)
        if _RING not in target.handlers:
            target.addHandler(_RING)
        return _RING
