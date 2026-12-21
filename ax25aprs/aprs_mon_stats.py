"""
    PoPT - APRS monitor analysis counters (PRIO 23 G5, SKIZZE_APRS_GUI §3.5, M4). Tk-free.

    Counts every received APRS packet per minute (last 60 minutes) and since start: RF / APRS-IS, packet
    type, loudest stations and digis on RF, duplicates (same sender and info field within 30 s), the
    decisions of the own IGate and digi (codes from aprs_decisions) and keeps the last 100 packets the
    parser could not read (RAW + error text; before they vanished silently).

    Written from the port RX threads and the APRS-IS thread, read by the GUI (copy once per second) and the
    statistics provider: one lock, bounded memory, add_*() never raise into the RX path.

    hourly: the same figures per clock hour for the last 48 hours (core/statistics/hourly.HourlyCounters), read
    by the statistics provider 'aprs_traffic' (core/statistics/aprs_provider.py). Names: rx_rf, rx_is, dupes,
    type:<pack_type>, st:<sender> and dg:<digi> (RF only), dec:<decision code>.
"""
import logging
import threading
import time
from collections import Counter, deque

from ax25aprs.aprs_mon_filter import pack_source, pack_type
from cfg.log_helpers import log_throttled
from cfg.logger_config import logger
from core.statistics.hourly import HourlyCounters

MINUTES_KEPT = 60
DUPE_WINDOW_S = 30
PARSE_ERRORS_KEPT = 100
MAX_KEYS = 5000             # stations / digis per counter; beyond that the rarest are dropped
TOP_N = 10
WINDOWS = {'10m': 600, '1h': 3600, 'start': None}
# APRS data type identifiers (APRS 1.0.1 ch. 5): a UI frame that starts otherwise is no APRS packet
# (text beacons, NET/ROM, IP ...) and is not counted as a parser error
APRS_DTI = set('!"#$%&\')*+,./:;<=>?@T[_`{}\x1c\x1d')


def _info_of(raw: str) -> str:
    raw = str(raw or '')
    return raw.split(':', 1)[1] if ':' in raw else raw


def _used_digis(path) -> list:
    """ RF path: the digis that repeated the packet (up to the last '*'), aliases excluded """
    path = [str(p) for p in (path or [])]
    last = max((i for i, p in enumerate(path) if p.endswith('*')), default=-1)
    out = []
    for hop in path[:last + 1]:
        call = hop.rstrip('*')
        upper = call.upper()
        if upper.startswith(('WIDE', 'TRACE', 'RELAY', 'TEMP', 'QA', 'TCPIP', 'TCPXX')):
            continue
        out.append(call)
    return out


def is_aprs_candidate(raw, pid_hex=None) -> bool:
    """ pid 0xF0 (or unknown) and the info field starts with an APRS data type identifier """
    if pid_hex not in (None, '', '0xf0', '0xF0'):
        return False
    info = _info_of(raw)
    return bool(info) and info[0] in APRS_DTI


def _bounded(counter: Counter):
    if len(counter) > MAX_KEYS:
        keep = counter.most_common(MAX_KEYS // 2)
        counter.clear()
        counter.update(dict(keep))


class _Bucket:
    __slots__ = ('rf', 'is_', 'dupes', 'types', 'stations', 'digis', 'igate', 'digi', 'parse_errors')

    def __init__(self):
        self.rf = self.is_ = self.dupes = self.parse_errors = 0
        self.types = Counter()
        self.stations = Counter()
        self.digis = Counter()
        self.igate = Counter()
        self.digi = Counter()


class APRSmonStats:
    def __init__(self, clock=time.time):
        self._clock = clock
        self._lock = threading.Lock()
        self._minutes = deque()             # [(minute_start, _Bucket)], oldest first
        self._total = _Bucket()
        self._dupe_seen = {}                # (from, info) -> last time
        self._dupe_purge = 0.0
        self._parse_errors = deque(maxlen=PARSE_ERRORS_KEPT)
        self.started = clock()
        self.hourly = HourlyCounters(clock=clock)

    # ---------------------------------------------------------------- writers (any thread)
    def _bucket(self, now):
        start = int(now) // 60 * 60
        if not self._minutes or self._minutes[-1][0] != start:
            self._minutes.append((start, _Bucket()))
            while self._minutes and self._minutes[0][0] <= start - MINUTES_KEPT * 60:
                self._minutes.popleft()
        return self._minutes[-1][1]

    def add_packet(self, pack: dict):
        try:
            if not isinstance(pack, dict):
                return
            now = self._clock()
            is_is = pack_source(pack) == 'is'
            typ = pack_type(pack)
            frm = str(pack.get('from', '') or '')
            digis = [] if is_is else _used_digis(pack.get('path'))
            key = (frm, _info_of(pack.get('raw', '')))
            with self._lock:
                dupe = self._is_dupe(key, now)
                for bucket in (self._bucket(now), self._total):
                    if is_is:
                        bucket.is_ += 1
                    else:
                        bucket.rf += 1
                        if frm:
                            bucket.stations[frm] += 1
                        for call in digis:
                            bucket.digis[call] += 1
                    bucket.types[typ] += 1
                    if dupe:
                        bucket.dupes += 1
                _bounded(self._total.stations)
                _bounded(self._total.digis)
            hourly = self.hourly
            hourly.add('rx_is' if is_is else 'rx_rf')
            hourly.add('type:' + typ)
            if dupe:
                hourly.add('dupes')
            if not is_is:
                if frm:
                    hourly.add('st:' + frm)
                for call in digis:
                    hourly.add('dg:' + call)
        except Exception as ex:     # noqa: BLE001 - a counter must not disturb the RX thread
            self._counter_failed('add_packet', ex)

    @staticmethod
    def _counter_failed(name: str, ex: Exception):
        """ AP-10 B11: a programming error must not stay silent - one ERROR line per minute and method
        (with traceback), the statistics go on counting """
        log_throttled(logger, logging.ERROR, ('aprs_mon_stats', name),
                      f"APRS monitor statistics: {name} failed, value not counted: {ex!r}", exc_info=True)

    def _is_dupe(self, key, now) -> bool:
        if now >= self._dupe_purge:
            self._dupe_purge = now + DUPE_WINDOW_S
            self._dupe_seen = {k: t for k, t in self._dupe_seen.items() if now - t < DUPE_WINDOW_S}
        last = self._dupe_seen.get(key)
        self._dupe_seen[key] = now
        return last is not None and now - last < DUPE_WINDOW_S

    def add_decision(self, part: str, code: str):
        """ part 'igate' | 'digi'; code from aprs_decisions """
        try:
            now = self._clock()
            with self._lock:
                for bucket in (self._bucket(now), self._total):
                    (bucket.igate if part == 'igate' else bucket.digi)[str(code)] += 1
            self.hourly.add('dec:' + str(code))
        except Exception as ex:     # noqa: BLE001 - called from the digi/IGate decision path
            self._counter_failed('add_decision', ex)

    def add_parse_error(self, raw, error, port_id='', pid_hex=None):
        """ frames that are no APRS at all (see is_aprs_candidate) are ignored """
        try:
            if not is_aprs_candidate(raw, pid_hex):
                return
            now = self._clock()
            with self._lock:
                self._parse_errors.append({'time': now, 'port_id': str(port_id), 'raw': str(raw or '')[:500],
                                           'error': str(error or '')[:200]})
                for bucket in (self._bucket(now), self._total):
                    bucket.parse_errors += 1
        except Exception as ex:     # noqa: BLE001 - called from the RX path of the ports
            self._counter_failed('add_parse_error', ex)

    # ---------------------------------------------------------------- readers
    def parse_errors(self) -> list:
        """ newest last, copies """
        with self._lock:
            return [dict(e) for e in self._parse_errors]

    def snapshot(self, window: str = '10m') -> dict:
        """ plain values for the GUI / the provider; window '10m' | '1h' | 'start' """
        seconds = WINDOWS.get(window, 600)
        now = self._clock()
        with self._lock:
            minute_now = int(now) // 60 * 60
            if seconds is None:
                parts = [self._total]
                span_min = max(1.0, (now - self.started) / 60.0)
            else:
                oldest = minute_now - seconds + 60
                parts = [b for start, b in self._minutes if start >= oldest]
                span_min = seconds / 60.0
            sums = _Bucket()
            for b in parts:
                sums.rf += b.rf
                sums.is_ += b.is_
                sums.dupes += b.dupes
                sums.parse_errors += b.parse_errors
                for name in ('types', 'stations', 'digis', 'igate', 'digi'):
                    getattr(sums, name).update(getattr(b, name))
            # per minute series for the sparkline (last 60 minutes at most)
            n_min = 60 if seconds is None else seconds // 60
            by_start = {start: b for start, b in self._minutes}
            series_rf, series_is = [], []
            for k in range(n_min):
                b = by_start.get(minute_now - (n_min - 1 - k) * 60)
                series_rf.append(b.rf if b else 0)
                series_is.append(b.is_ if b else 0)
        total = sums.rf + sums.is_
        return {
            'window': window if window in WINDOWS else '10m',
            'total': total, 'rf': sums.rf, 'is': sums.is_,
            'per_min': total / span_min if span_min else 0.0,
            'series_rf': series_rf, 'series_is': series_is,
            'types': dict(sums.types),
            'stations': sums.stations.most_common(TOP_N),
            'digis': sums.digis.most_common(TOP_N),
            'dupes': sums.dupes,
            'parse_errors': sums.parse_errors,
            'igate': dict(sums.igate),
            'digi': dict(sums.digi),
        }
