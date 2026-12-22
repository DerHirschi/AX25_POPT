"""
    PoPT - station debug (PRIO 65 D3a, sketch DEV-Logs/berichte/SKIZZE_PRIO65_D3_STATIONSDEBUG.md).

    Records the internal L2 decisions of PoPT for at most MAX_CALLS stations at a time: state changes, T1 set
    and expired, N2, resends, REJ/SREJ, sequence errors, full window, learned T2, I frames with their length.
    Off by default and after every restart; switched on per call for at most MAX_MINUTES (default 60), then
    it switches itself off.

        STATION_DEBUG.on('MD1XYZ', popt_handler)       -> (True, text) / (False, reason)
        STATION_DEBUG.off('MD1XYZ', popt_handler)
        STATION_DEBUG.tick(popt_handler)               # core tasker, 1 s: starts the helper (expiry, attach, write)
        conn.diag.event('t1_exp', n2=3, unack=2)       # in the L2 code (DEV-AX25, D3b); conn.diag is None when off

    Hook rule (radio path): `if self.diag is not None: self.diag.event(...)`. event() only checks the rate,
    keeps numbers and short names and appends to a capped deque: no logging, no formatting, no port calls,
    never raises. Values that are not int/float/bool or a short plain name (A-Z a-z 0-9 _ -, at most
    VALUE_MAX characters) are dropped, and so is every value under a key like pass/pw/secret/token/key/
    auth/data/text/payload/msg/host/addr/ip: payload, passwords or hosts can not get into the file even by
    a wrong hook. Rate: at most RATE_MAX events per second and station, the rest is counted ('dropped').

    The lines go to the own logger 'PoPT.StationDebug' (propagate=False: neither the main log nor the log
    ring) and its file data/logs/station_debug.log (rotated, DEBUG_MAX_MB x DEBUG_FILES, 0600), written by
    the helper thread 'PoPT-StationDebug'. Core module: no Tk, Python >= 3.8.
"""
import logging
import os
import re
import threading
import time
from collections import deque

from cfg.constant import CFG_logging_path
from cfg.log_files import PrivateRotatingFileHandler
from cfg.log_helpers import log_throttled

logger = logging.getLogger('PoPT')

MAX_CALLS = 4
MAX_MINUTES = 60
RATE_MAX = 50               # events per second and station
BUF_MAX = 2000              # events per station waiting for the writer
VALUE_MAX = 24              # characters of a text value
FIELDS_MAX = 12             # values per event
DEBUG_FILE = 'station_debug.log'
DEBUG_MAX_MB = 5
DEBUG_FILES = 3
LOGGER_NAME = 'PoPT.StationDebug'
EDGE_EVENTS = ('win_full',)    # kept once until another event of the link comes (D3b: called per send try)
_NAME = re.compile(r'^[A-Za-z0-9_\-]{1,%d}$' % VALUE_MAX)     # no '.', ':', '/', '@': no hosts, no paths
# keys never kept, whatever the value (a wrong hook must not bring a password or payload into the file)
_BAD_KEY = re.compile(r'(?i)pass|pw|secret|token|key|auth|data|text|payload|msg|host|addr|ip')
_CALL_CLEAN = re.compile(r'[^A-Z0-9-]')


def clean_call(call) -> str:
    return _CALL_CLEAN.sub('', str(call or '').upper())[:12]


def call_matches(conn_call: str, call: str) -> bool:
    """ call without SSID: every SSID; with SSID: only that one """
    conn_call = str(conn_call or '').upper()
    return conn_call == call or ('-' not in call and conn_call.split('-', 1)[0] == call)


def _safe_value(value):
    """ value kept in the file, or None (dropped) """
    if isinstance(value, bool) or value is None:
        return value
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        return round(value, 3)
    if isinstance(value, str) and _NAME.match(value):
        return value
    return None


class _Station:
    """ state of one switched-on call (shared by the ConnDiag objects of its links) """
    def __init__(self, call: str, until: float):
        self.call = call
        self.until = until
        self.buf = deque(maxlen=BUF_MAX)
        self.lock = threading.Lock()
        self.sec = 0
        self.in_sec = 0
        self.dropped = 0
        self.lost = 0           # events pushed out of the full buffer (writer too slow)


class ConnDiag:
    """ conn.diag of one link while its station is switched on """
    def __init__(self, station: _Station, conn, clock=time.time):
        self._st = station
        self._clock = clock
        self._tag = (f"P{getattr(conn, 'port_id', '?')} "
                     f"{clean_call(getattr(conn, 'my_call_str', ''))}>{clean_call(getattr(conn, 'to_call_str', ''))}")
        self._win_full = False      # edge of EDGE_EVENTS: the L2 code calls win_full on every blocked send try

    def event(self, name: str, **values):
        try:
            if name in EDGE_EVENTS:
                if self._win_full:
                    return          # still full: only the first one is kept, until any other event of the link
                self._win_full = True
            else:
                self._win_full = False
            now = self._clock()
            st = self._st
            sec = int(now)
            with st.lock:
                if sec != st.sec:
                    st.sec, st.in_sec = sec, 0
                if st.in_sec >= RATE_MAX:
                    st.dropped += 1
                    return
                st.in_sec += 1
                if len(st.buf) == st.buf.maxlen:
                    st.lost += 1
                kept = {}
                for key, value in list(values.items())[:FIELDS_MAX]:
                    value = _safe_value(value)
                    if value is not None and _NAME.match(str(key)) and not _BAD_KEY.search(str(key)):
                        kept[key] = value
                st.buf.append((now, self._tag, str(name)[:VALUE_MAX] if _NAME.match(str(name)) else '?', kept))
        except Exception:           # the L2 code must never see an error from the debug
            pass


def format_line(event) -> str:
    ts, tag, name, values = event
    stamp = time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(ts)) + f'.{int((ts % 1) * 1000):03d}'
    rest = ' '.join(f'{k}={v}' for k, v in values.items())
    return f'{stamp} {tag} {name}' + (f' {rest}' if rest else '')


class StationDebug:
    def __init__(self, clock=time.time, path: str = ''):
        self._clock = clock
        self._path = path or os.path.join(CFG_logging_path, DEBUG_FILE)
        self._stations = {}             # call -> _Station
        self._lock = threading.Lock()   # on/off/tick only (never in the L2 path)
        self._writer = None
        self._logger = None
        self._handler = None

    # ---------------------------------------------------------------- control (CLI / GUI / tasker)
    def active(self) -> dict:
        """ {call: seconds left}. Without the lock: the station monitor reads it every second in the Tk thread
        (dict() of the register is one step, entries are only added/removed under the lock) """
        now = self._clock()
        return {c: max(0, int(st.until - now)) for c, st in dict(self._stations).items()}

    def on(self, call: str, popt_handler=None, minutes: int = MAX_MINUTES):
        call = clean_call(call)
        if not call:
            return False, 'no call'
        minutes = max(1, min(MAX_MINUTES, int(minutes)))
        with self._lock:
            st = self._stations.get(call)
            if st is None and len(self._stations) >= MAX_CALLS:
                return False, f'at most {MAX_CALLS} stations ({", ".join(sorted(self._stations))})'
            if st is None:
                st = self._stations[call] = _Station(call, 0.0)
            st.until = self._clock() + minutes * 60
        attached = self._attach_all(popt_handler)
        logger.info(f'Station debug {call}: on for {minutes} min ({DEBUG_FILE})')
        return True, f'{call} on for {minutes} min, {attached} link(s)'

    def off(self, call: str, popt_handler=None, reason: str = 'off') -> bool:
        call = clean_call(call)
        with self._lock:
            st = self._stations.pop(call, None)
        if st is None:
            return False
        self._detach(popt_handler, st)
        self._write([st])           # what is still in the buffer
        logger.info(f'Station debug {call}: {reason} (dropped {st.dropped}, lost {st.lost})')
        return True

    def attach(self, conn):
        """ give a new link its diag if its station is on (D3b: called by the L2 code when a link is made) """
        try:
            st = self._station_of(conn)
            if st is not None and getattr(conn, 'diag', None) is None:
                conn.diag = ConnDiag(st, conn, self._clock)
        except Exception:           # never disturb link setup
            pass

    def tick(self, popt_handler=None) -> bool:
        """ core tasker, 1 s (may be the Tk thread): no lock, no work here - starts the helper thread
        'PoPT-StationDebug' (expiry, attach links made since, write) unless the last one still runs """
        if not self._stations:
            return False
        writer = self._writer
        if writer is not None and writer.is_alive():
            return False
        self._writer = threading.Thread(target=self.maintain, args=(popt_handler,),
                                        name='PoPT-StationDebug', daemon=True)
        self._writer.start()
        return True

    def maintain(self, popt_handler=None):
        """ helper thread: switch expired calls off, attach new links, write the buffers """
        try:
            now = self._clock()
            with self._lock:
                expired = [c for c, st in self._stations.items() if st.until <= now]
            for call in expired:
                self.off(call, popt_handler, reason='off (time up)')
            self._attach_all(popt_handler)
            with self._lock:
                stations = list(self._stations.values())
            self._write(stations)
        except Exception as ex:
            log_throttled(logger, logging.WARNING, 'station_debug_maintain', f'Station debug: {ex!r}')

    # ---------------------------------------------------------------- inside
    def _station_of(self, conn):
        with self._lock:
            stations = list(self._stations.items())
        for call, st in stations:
            if call_matches(getattr(conn, 'to_call_str', ''), call) or \
                    call_matches(getattr(conn, 'my_call_str', ''), call):
                return st
        return None

    @staticmethod
    def _conns(popt_handler):
        try:
            ports = list(popt_handler.port_manager.ax25_ports.values())
        except Exception:           # no ports (tests, early start)
            return []
        out = []
        for port in ports:
            try:
                out.extend(c for c in list(port.connections.values()) if c is not None)
            except Exception:       # a port without connections dict
                continue
        return out

    def _attach_all(self, popt_handler) -> int:
        n = 0
        for conn in self._conns(popt_handler):
            if self._station_of(conn) is not None:
                self.attach(conn)
                n += 1
        return n

    def _detach(self, popt_handler, st):
        for conn in self._conns(popt_handler):
            diag = getattr(conn, 'diag', None)
            if isinstance(diag, ConnDiag) and diag._st is st:
                conn.diag = None

    def _file_logger(self):
        if self._logger is None:
            lg = logging.getLogger(LOGGER_NAME)
            lg.propagate = False
            lg.setLevel(logging.DEBUG)
            handler = PrivateRotatingFileHandler(
                self._path, maxBytes=DEBUG_MAX_MB * 1024 * 1024, backupCount=DEBUG_FILES - 1, encoding='utf-8')
            handler.setFormatter(logging.Formatter('%(message)s'))
            lg.addHandler(handler)
            try:
                os.chmod(self._path, 0o600)
            except OSError:         # a file system without modes: the file holds no secrets anyway
                pass
            self._logger, self._handler = lg, handler
        return self._logger

    def _write(self, stations):
        try:
            lines = []
            for st in stations:
                while st.buf:
                    lines.append(st.buf.popleft())
            if not lines:
                return
            lg = self._file_logger()
            for event in sorted(lines, key=lambda e: e[0]):
                lg.debug(format_line(event))
        except Exception as ex:
            log_throttled(logger, logging.WARNING, 'station_debug_write', f'Station debug: {DEBUG_FILE} not written: {ex!r}')

    def close(self):
        if self._writer is not None:
            self._writer.join(5)
        if self._logger is not None:
            self._logger.removeHandler(self._handler)
            self._handler.close()
            self._logger = self._handler = None


STATION_DEBUG = StationDebug()
