"""
Access log of the PoPT Telnet ports (decision 7: no MH entries, but an access log the sysop can
read in the GUI and per CLI).

Entries (one JSON object per line, data/telnet/access-YYYY-MM.jsonl, never committed):
    {"t": time, "k": kind, "p": port_id, "ip": ip, "c": call, "d": {...details}}
kinds:
    connect      TCP connection accepted
    rejected     closed before the login (d.reason: banned, limit, limit_ip, probe:<proto>, shutdown)
    login_ok     login done (d.mode: password | call | guest)
    login_fail   d.reason: bad_pw, unknown, off, blocked, bad_call, busy, timeout
    logout       session ended (d.dur seconds, d.rx/d.tx bytes, d.by: client | popt | idle | shutdown)

Thread model: log() only appends to a deque and a queue (any thread, never blocks). One writer
thread does all file I/O (buffered, at most FLUSH_SEC old) and deletes files older than the
retention time. recent() reads the in-memory list (CLI/GUI, no file I/O). load() reads files
(blocking – GUI helper thread only).
"""
import json
import logging
import os
import queue
import threading
import time
from collections import deque

from cfg.log_helpers import log_throttled
from cfg.logger_config import logger

FLUSH_SEC = 5
LIVE_MAX = 1000
FILE_PREFIX = 'access-'
FILE_SUFFIX = '.jsonl'
KINDS = ('connect', 'rejected', 'login_ok', 'login_fail', 'logout')


NOISY_KINDS = ('connect', 'rejected', 'login_fail')    # what scanners / brute force produce (T5)
NOISY_PER_IP_DAY = 50       # per IP and day: the rest is counted, not written
NOISY_PER_DAY = 5000        # all IPs together per day
MAX_CALL_LEN = 16       # longer login input is cut (T11)
MAX_TEXT_LEN = 80


def safe_text(value, max_len: int = MAX_TEXT_LEN) -> str:
    """ Text from the network for logs, GUI and TNLOG: no control/escape characters, limited length (T11). """
    text = ''.join(char if char.isprintable() else '?' for char in str(value or ''))
    return text if len(text) <= max_len else text[:max_len - 1] + '…'


def month_key(ts: float) -> str:
    return time.strftime('%Y-%m', time.localtime(ts))


def entry_matches(entry: dict, match: str = '', kinds=None, port_id=None) -> bool:
    if kinds and entry.get('k') not in kinds:
        return False
    if port_id is not None and entry.get('p') != port_id:
        return False
    if match:
        match = str(match).upper()
        call = str(entry.get('c') or '').upper()
        if not (call == match or call.split('-')[0] == match or str(entry.get('ip') or '') == match
                or str(entry.get('ip') or '').startswith(match)):
            return False
    return True


class TelnetAccessLog:
    def __init__(self, data_dir: str, retention_days: int = 180, clock=time.time, live_max: int = LIVE_MAX):
        self._dir = str(data_dir)
        self._retention_days = max(1, int(retention_days))
        self._clock = clock
        self._live = deque(maxlen=int(live_max))
        self._live_lock = threading.Lock()
        self._q = queue.SimpleQueue()
        self._thread = None
        self._stop = threading.Event()
        self._start_lock = threading.Lock()
        self._last_prune = 0.0
        self._noise_day = ''
        self._noise = {}            # ip -> entries of NOISY_KINDS today
        self._noise_total = 0
        self._noise_lock = threading.Lock()

    # ------------------------------------------------------------------ any thread
    def _over_limit(self, kind: str, ip: str, now: float):
        """ T5: None = write; 'drop' = over the daily limit; 'note' = write one 'limit_log' entry instead. """
        if kind not in NOISY_KINDS:
            return None
        day = time.strftime('%Y-%m-%d', time.localtime(now))
        with self._noise_lock:
            if day != self._noise_day:
                self._noise_day, self._noise, self._noise_total = day, {}, 0
            per_ip = self._noise[ip] = self._noise.get(ip, 0) + 1
            if per_ip > NOISY_PER_IP_DAY + 1 or self._noise_total > NOISY_PER_DAY:
                return 'drop'
            self._noise_total += 1          # counts written entries (notes included)
            if per_ip == NOISY_PER_IP_DAY + 1 or self._noise_total == NOISY_PER_DAY + 1:
                return 'note'
        return None

    def log(self, kind: str, port_id: int = -1, ip: str = '', call: str = '', **detail):
        now = float(self._clock())
        ip, call = safe_text(ip, 64), safe_text(call, MAX_CALL_LEN)
        limit = self._over_limit(str(kind), ip, now)
        if limit == 'drop':
            return None
        if limit == 'note':
            kind, call, detail = 'rejected', '', dict(reason='limit_log')
        entry = {'t': round(now, 3), 'k': str(kind), 'p': int(port_id), 'ip': ip, 'c': call}
        if detail:
            entry['d'] = {key: safe_text(value) if isinstance(value, str) else value
                          for key, value in detail.items()}
        with self._live_lock:
            self._live.append(entry)
        self._q.put(entry)
        self._ensure_writer()
        return entry

    def recent(self, n: int = 20, match: str = '', kinds=None, port_id=None) -> list:
        """ Newest last; only the in-memory list (fast, for CLI/GUI). """
        with self._live_lock:
            entries = list(self._live)
        hits = [entry for entry in entries if entry_matches(entry, match, kinds, port_id)]
        return hits[-max(0, int(n)):] if n else hits

    def set_retention(self, days: int):
        self._retention_days = max(1, int(days))

    # ------------------------------------------------------------------ writer
    def _ensure_writer(self):
        if self._thread is not None and self._thread.is_alive():
            return
        with self._start_lock:
            if self._thread is not None and self._thread.is_alive():
                return
            self._stop.clear()
            self._thread = threading.Thread(target=self._writer, name='telnet_access_log', daemon=True)
            self._thread.start()

    def stop(self, timeout: float = 3.0):
        self._stop.set()
        thread = self._thread
        if thread is not None and thread.is_alive():
            thread.join(timeout)
            if thread.is_alive():
                logger.warning(f'Telnet access log: writer still busy after {timeout} s')
        self._flush(self._drain())      # anything logged after the writer ended
        self._prune()                   # deterministic: also when the writer did not finish in time

    def _drain(self) -> list:
        lines = []
        while True:
            try:
                lines.append(self._q.get_nowait())
            except queue.Empty:
                return lines

    def _writer(self):
        pending = []
        last = time.monotonic()
        while not self._stop.is_set():
            try:
                pending.append(self._q.get(timeout=0.5))
            except queue.Empty:
                pass
            if pending and time.monotonic() - last >= FLUSH_SEC:
                self._flush(pending + self._drain())
                pending = []
                last = time.monotonic()
        self._flush(pending + self._drain())

    def _flush(self, entries: list):
        if not entries:
            return
        by_month = {}
        for entry in entries:
            by_month.setdefault(month_key(entry['t']), []).append(entry)
        try:
            os.makedirs(self._dir, exist_ok=True)
            for month, month_entries in by_month.items():
                lines = []
                for entry in month_entries:
                    try:
                        # default=str: an odd detail value never costs the entry (CLEANUP>TELNET-1 L2)
                        lines.append(json.dumps(entry, ensure_ascii=False, separators=(',', ':'), default=str))
                    except (TypeError, ValueError) as ex:
                        log_throttled(logger, logging.ERROR, ('telnet_alog_entry', type(ex).__name__),
                                      f'Telnet access log: entry dropped: {ex!r}')
                path = os.path.join(self._dir, f'{FILE_PREFIX}{month}{FILE_SUFFIX}')
                with open(path, 'a', encoding='utf-8') as file:
                    file.write(''.join(line + '\n' for line in lines))
        except OSError as ex:
            logger.error(f'Telnet access log: write error {ex}')
        except Exception as ex:
            # never end the writer thread (it would lose the queue until the next entry restarts it)
            log_throttled(logger, logging.ERROR, ('telnet_alog_write', type(ex).__name__),
                          f'Telnet access log: write failed: {ex!r}', exc_info=True)
        try:
            self._prune()
        except Exception as ex:
            log_throttled(logger, logging.ERROR, ('telnet_alog_prune', type(ex).__name__),
                          f'Telnet access log: prune failed: {ex!r}')

    def _prune(self):
        now = float(self._clock())
        if now - self._last_prune < 3600:
            return
        self._last_prune = now
        # a monthly file is deleted when its whole month is older than the retention time
        limit = month_key(now - self._retention_days * 86400)
        try:
            names = os.listdir(self._dir)
        except OSError:
            return
        for name in names:
            if not (name.startswith(FILE_PREFIX) and name.endswith(FILE_SUFFIX)):
                continue
            month = name[len(FILE_PREFIX):-len(FILE_SUFFIX)]
            if len(month) == 7 and month < limit:
                try:
                    os.remove(os.path.join(self._dir, name))
                except FileNotFoundError:
                    pass                # the writer thread was faster
                except OSError as ex:
                    logger.warning(f'Telnet access log: cannot delete {name}: {ex}')

    # ------------------------------------------------------------------ reading files (blocking)
    def load(self, since: float, until: float = None, match: str = '', kinds=None, port_id=None,
             limit: int = 100000) -> list:
        until = float(self._clock()) if until is None else float(until)
        months = set()
        ts = float(since)
        while ts <= until + 31 * 86400:
            months.add(month_key(ts))
            ts += 28 * 86400
        result = []
        for month in sorted(months):
            path = os.path.join(self._dir, f'{FILE_PREFIX}{month}{FILE_SUFFIX}')
            try:
                with open(path, encoding='utf-8') as file:
                    for line in file:
                        try:
                            entry = json.loads(line)
                        except ValueError:
                            continue
                        if since <= entry.get('t', 0) <= until and entry_matches(entry, match, kinds, port_id):
                            result.append(entry)
                            if len(result) >= limit:
                                return result
            except OSError:
                continue
        return result


def format_entry(entry: dict, show_ip: bool = True) -> str:
    """ One CLI/GUI line (English, like the other CLI answers). """
    ts = time.strftime('%d.%m.%y %H:%M:%S', time.localtime(entry.get('t', 0)))
    kind = str(entry.get('k', ''))
    call = str(entry.get('c') or '-')
    ip = str(entry.get('ip') or '-') if show_ip else '*'
    detail = entry.get('d') or {}
    extra = ''
    if kind == 'logout':
        extra = f"{int(detail.get('dur', 0))}s rx {detail.get('rx', 0)} tx {detail.get('tx', 0)} {detail.get('by', '')}"
    elif kind in ('login_fail', 'rejected'):
        extra = str(detail.get('reason', ''))
    elif kind == 'login_ok':
        extra = str(detail.get('mode', ''))
    return f"{ts} P{entry.get('p', -1):<2} {kind:<10} {call:<9} {ip:<15} {extra}".rstrip()
