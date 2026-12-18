"""
Routing history in data/routing/ (PoPT, Phase 7; BERICHT_PHASE7.md 13): how does the NET/ROM
network change, at which hours do errors come back?

Files (JSON lines, one object per line, never committed):
    events_YYYY-MM.jsonl   {"t": time, "k": kind, "x": text, "l": link}
                           kinds of the routing change log (link, rtt, type, clear, node+,
                           node-, nrr, check, cfg, ip); route+/route-/l4 are only counted
    hours_YYYY-MM.jsonl    one record per hour (see HourStats.record())

Thread model: HourStats and RoutingHistory.event()/hour() are called by the routing worker
(db.lock held) and only put lines into a queue. The writer thread does all file I/O
(buffered, at most FLUSH_SEC old). load_history() reads the files in a GUI helper thread.
"""
from __future__ import annotations
import json
import os
import queue
import threading
import time

from cfg.logger_config import logger

FLUSH_SEC = 60
COUNT_ONLY = frozenset(('route+', 'route-', 'l4'))
LINK_KINDS = frozenset(('link', 'rtt', 'type', 'clear'))   # text starts with the link call


def month_key(ts: float) -> str:
    return time.strftime('%Y-%m', time.localtime(ts))


def hour_start(ts: float) -> float:
    lt = time.localtime(ts)
    return time.mktime((lt.tm_year, lt.tm_mon, lt.tm_mday, lt.tm_hour, 0, 0, 0, 0, -1))


def link_of(kind: str, text: str) -> str:
    """Link call of a change log entry (formats of engine/link_manager/routing_db)."""
    if kind in ('route+', 'route-'):
        return text.split(' via ', 1)[1].strip() if ' via ' in text else ''
    if kind in LINK_KINDS:
        return text.split(' ', 1)[0].rstrip(':')
    return ''


class HourStats:
    """Counters of the running hour (worker)."""

    def __init__(self, start: float):
        self.start = start
        self.counts = {}               # kind -> n
        self.links = {}                # link -> {kind: n}
        self.nodes_min = None
        self.nodes_max = None

    def count(self, kind: str, link: str = '', num: int = 1):
        self.counts[kind] = self.counts.get(kind, 0) + num
        if link:
            entry = self.links.setdefault(link, {})
            entry[kind] = entry.get(kind, 0) + num

    def nodes(self, num: int):
        self.nodes_min = num if self.nodes_min is None else min(self.nodes_min, num)
        self.nodes_max = num if self.nodes_max is None else max(self.nodes_max, num)

    def record(self, end: float, nodes: int, links_up: int, check: dict, traffic: dict,
               partial: bool = False) -> dict:
        self.nodes(nodes)
        return dict(t=self.start, end=end, hour=time.strftime('%Y-%m-%d %H', time.localtime(self.start)),
                    partial=partial, nodes=nodes, nodes_min=self.nodes_min, nodes_max=self.nodes_max,
                    links_up=links_up, counts=dict(self.counts), links={k: dict(v) for k, v in self.links.items()},
                    check=dict(check), traffic=traffic.get('traffic', {}), ports=traffic.get('ports', {}))


class RoutingHistory:
    def __init__(self, path: str, keep_days: int = 180, enabled: bool = True):
        self.path = path
        self.keep_days = int(keep_days)
        self.enabled = bool(enabled)
        self._q = queue.Queue()
        self._thread = None
        self.hour = HourStats(hour_start(time.time()))
        self.errors = 0

    # ------------------------------------------------------------------ worker side
    def on_change(self, kind: str, text: str):
        """RoutingDB.change_hook: every change log entry."""
        link = link_of(kind, text)
        self.hour.count(kind, link)
        if self.enabled and kind not in COUNT_ONLY:
            self._put('events', dict(t=int(time.time() * 10) / 10, k=kind, x=text, l=link))

    def count(self, kind: str, link: str = ''):
        self.hour.count(kind, link)

    def hour_due(self, now: float) -> bool:
        return now - self.hour.start >= 3600

    def close_hour(self, now: float, nodes: int, links_up: int, check: dict, traffic: dict,
                   partial: bool = False):
        record = self.hour.record(now, nodes, links_up, check, traffic, partial=partial)
        if self.enabled:
            self._put('hours', record)
        self.hour = HourStats(hour_start(now))
        self.hour.nodes(nodes)

    def _put(self, name: str, obj: dict):
        self._q.put((name, obj.get('t', time.time()), obj))

    # ------------------------------------------------------------------ writer thread
    def start(self):
        if self._thread is not None:
            return
        self._thread = threading.Thread(target=self._writer, name='RoutingHistory', daemon=True)
        self._thread.start()

    def stop(self, timeout: float = 2.0):
        if self._thread is None:
            return
        self._q.put(None)
        self._thread.join(timeout=timeout)
        self._thread = None

    def _writer(self):
        buffer = {}                 # file name -> [lines]
        first = None
        last_cleanup = 0.0
        while True:
            try:
                item = self._q.get(timeout=5)
            except queue.Empty:
                item = False
            if item:
                name, ts, obj = item
                fname = f'{name}_{month_key(ts)}.jsonl'
                buffer.setdefault(fname, []).append(json.dumps(obj, separators=(',', ':'), ensure_ascii=False))
                first = first or time.monotonic()
            stop = item is None
            if buffer and (stop or time.monotonic() - first >= FLUSH_SEC or sum(map(len, buffer.values())) > 500):
                self._flush(buffer)
                buffer, first = {}, None
            if time.time() - last_cleanup > 86400:
                last_cleanup = time.time()
                self.cleanup()
            if stop:
                return

    def _flush(self, buffer: dict):
        try:
            os.makedirs(self.path, exist_ok=True)
            for fname, lines in buffer.items():
                with open(os.path.join(self.path, fname), 'a', encoding='utf-8') as file:
                    file.write('\n'.join(lines) + '\n')
        except OSError as ex:
            self.errors += 1
            logger.error(f'Routing history: write to {self.path} failed: {ex}', exc_info=True)

    def cleanup(self, now: float | None = None):
        """Delete month files whose month ended more than keep_days ago."""
        now = time.time() if now is None else now
        limit = month_key(now - self.keep_days * 86400)
        try:
            names = os.listdir(self.path)
        except OSError:
            return
        for name in names:
            if not name.endswith('.jsonl') or '_' not in name:
                continue
            month = name.rsplit('_', 1)[1][:-6]
            if len(month) == 7 and month < limit:
                try:
                    os.remove(os.path.join(self.path, name))
                    logger.info(f'Routing history: {name} removed (older than {self.keep_days} days)')
                except OSError as ex:
                    logger.error(f'Routing history: {name} not removed: {ex}', exc_info=True)


# ---------------------------------------------------------------------- reading (GUI thread helper)
def _months(since: float, until: float) -> list[str]:
    result = []
    ts = since
    while True:
        key = month_key(ts)
        if key not in result:
            result.append(key)
        if key == month_key(until):
            return result
        ts += 86400 * 27


def load_history(path: str, since: float, until: float | None = None, events: bool = True) -> dict:
    """Hour records and events between since and until (blocking file I/O: not in the Tk thread)."""
    until = time.time() if until is None else until
    hours, items, bad = [], [], 0
    for month in _months(since, until):
        for name, target in (('hours', hours), ('events', items if events else None)):
            if target is None:
                continue
            try:
                with open(os.path.join(path, f'{name}_{month}.jsonl'), encoding='utf-8') as file:
                    for line in file:
                        try:
                            obj = json.loads(line)
                        except ValueError:
                            bad += 1
                            continue
                        if since <= obj.get('t', 0) <= until:
                            target.append(obj)
            except FileNotFoundError:
                continue
            except OSError as ex:
                logger.error(f'Routing history: read {name}_{month}: {ex}', exc_info=True)
    hours.sort(key=lambda r: r['t'])
    items.sort(key=lambda r: r['t'])
    return dict(hours=hours, events=items, bad_lines=bad, since=since, until=until)
