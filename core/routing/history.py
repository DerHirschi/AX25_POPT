"""
Routing history in data/routing/ (PoPT, Phase 7; BERICHT_PHASE7.md 13): how does the NET/ROM
network change, at which hours do errors come back?

Files (JSON lines, one object per line, never committed):
    events_YYYY-MM.jsonl   {"t": time, "k": kind, "x": text, "l": link}
                           kinds of the routing change log (link, rtt, type, clear, node+,
                           node-, nrr, check, cfg, ip); route+/route-/l4 are only counted
    hours_YYYY-MM.jsonl    one record per hour (see HourStats.record())

Hour record fields of R2 (2026-12-19, read by DEV-Statistik via load_history/history_stats; sums,
counts and maxima only, no stored means, so hours add up to days):
    counts['flap']         nodes lost (node-) and learned again (node+) within FLAP_WINDOW s
    flaps                  {node: n} the FLAP_TOP nodes that flapped most in this hour
    flaps_rest             sum of the flaps of all other nodes
    flaps_via              {node: link} best link of a flapping node at the end of the hour ('' = gone)
    links[link]['flap']    flaps of the nodes that are reached over this link at the end of the hour
    link_min               {link: [minutes up, minutes seen]} availability per link (minute tick)
    rtt                    {link: [sum, count, max]} measured L3RTT / L+ round trip, unit 10 ms

Hour record fields of the neighbour audit (B14, 2026-12-22, table 'suspect_neighbours' of the route audit):
    links[link]['l_try']   link attempts PoPT started (connect, also N- on demand)
    links[link]['l_up']    link ups (in and out), 'l_up_out' the ones after our own attempt
    links[link]['l_down']  link downs
    links[link]['l_flap']  ups within FLAP_WINDOW s after a down of the same link
    echo                   {link: n} targets the neighbour reported in this hour although its NODES entry
                           names us as its best neighbour (no split horizon; INP RIFs carry no such field)

Hour record fields of R3 (2026-12-20, link round trip graph of DEV-Statistik):
    rtt                    {link: [sum, count, max, min]} - 4th element new; R2 records have 3
    rtt_h                  {link: [n0 .. n7]} round trips per class RTT_CLASSES (10 ms):
                           <10, <20, <50, <100, <200, <500, <1000, >=1000 (0.1 s .. 10 s)
    his_q                  {link: [min, max]} quality the neighbour reported in its L3RTT
                           (TNN srtt: half round trip, 10 ms), not the broadcast qualities

Thread model: HourStats and RoutingHistory.event()/hour() are called by the routing worker
(db.lock held) and only put lines into a queue. The writer thread does all file I/O
(buffered, at most FLUSH_SEC old). load_history() reads the files in a GUI helper thread.
"""
from __future__ import annotations
import json
import os
import queue
import bisect
import threading
import time
from collections import deque

from cfg.logger_config import logger
from core.routing.constants import RTT_CLASSES     # 10 ms: upper bounds of rtt_h classes 0..6

FLUSH_SEC = 60
LOCK_MONTH_MAX = 5000       # lock log entries per month file (NETROM-119, lock_log.MONTH_MAX)
QUEUE_MAX = 20000           # items for the writer; beyond this new items are dropped and counted
FLAP_WINDOW = 600           # s: node lost and learned again within this time = one flap
FLAP_TOP = 20               # nodes per hour with their own flap count (the rest as one sum)
RECENT_RTT = 40            # last round trips per link in memory (statistics, span 1 h)
RECENT_HOURS = 24           # closed hours kept in memory (CLI ROUTING FLAP, no file I/O in the worker)
COUNT_ONLY = frozenset(('route+', 'route-', 'l4'))
NEIGHBOUR_KINDS = ('l_try', 'l_up', 'l_up_out', 'l_down', 'l_flap')    # per link in the hour record (B14)
LINK_KINDS = frozenset(('link', 'rtt', 'type', 'clear'))   # text names the link call (link_of)


BEST_MIN_GAP = 600.0        # s: at most one 'best' event per destination in this time (route audit E2)


class BestTracker:
    """Worker: the best neighbour of every destination; a change is logged as change log entry 'best'
    (route audit E2, events_*.jsonl) with the text '<dest> <old>><new>[ +n]': old/new neighbour call,
    '-' = not reachable, +n = changes in between that were not logged (at most one event per
    destination and BEST_MIN_GAP). The first sight of a destination logs nothing."""

    RECENT_MAX = 64             # changes kept per destination (memory, for the route audit rules); with
                                # params max_nodes destinations at most this many in all

    def __init__(self, clock=time.time):
        self._clock = clock
        self.on_change = None       # PRIO 96 stage A: callback(dest) for every change of the best way (flips)
        self._best = {}             # dest -> [neighbour logged, time logged, changes not logged, current]
        self.recent = {}            # dest -> deque((time, old neighbour, new neighbour) of every change; '' = not
                                    #   reachable), worker writes; read only diagnosis (R42 R6 N4/N5), routing
                                    #   does not use it

    def update(self, db, best_of, log):
        """Caller holds db.lock. best_of(dest) -> neighbour call or ''; log(kind, text)."""
        now = self._clock()
        seen = set()
        for dest in list(db.nodes):
            seen.add(dest)
            peer = best_of(dest)
            entry = self._best.get(dest)
            if entry is None:
                self._best[dest] = [peer, 0.0, 0, peer]
                continue
            if peer != entry[3]:
                old = entry[3]
                entry[3] = peer
                entry[2] += 1               # changes since the last event
                ring = self.recent.get(dest)
                if ring is None:
                    ring = self.recent[dest] = deque(maxlen=self.RECENT_MAX)
                ring.append((now, old or '', peer or ''))
                if self.on_change is not None:
                    try:
                        self.on_change(dest)
                    except Exception:       # noqa: BLE001  counting never acts (stability, principle 4)
                        pass
            if entry[3] == entry[0] or now - entry[1] < BEST_MIN_GAP:
                continue                    # no change against the event, or too soon: later
            more = f' +{entry[2] - 1}' if entry[2] > 1 else ''
            log('best', f"{dest} {entry[0] or '-'}>{entry[3] or '-'}{more}")
            entry[:] = [entry[3], now, 0, entry[3]]
        for dest in [d for d in self._best if d not in seen]:
            del self._best[dest]
            self.recent.pop(dest, None)

    def counts(self, since: float) -> dict:
        """Any thread, no lock: {dest: changes of the best neighbour since `since`} (memory, since start)."""
        return {dest: len(items) for dest, items in self.changes(since).items()}

    def changes(self, since: float) -> dict:
        """Any thread, no lock: {dest: [(time, old neighbour, new neighbour), ...]} of the changes since `since`
        (oldest first; '' = not reachable)."""
        for _ in range(3):
            try:
                out = {dest: [c for c in list(ring) if c[0] >= since] for dest, ring in list(self.recent.items())}
                return {dest: items for dest, items in out.items() if items}
            except RuntimeError:            # changed by the worker meanwhile: try again
                continue
        return {}


def parse_best(text: str) -> tuple:
    """'best' event text -> (dest, old neighbour, new neighbour, changes not logged); '' = not reachable"""
    try:
        dest, rest = str(text).split(' ', 1)
        pair, _, more = rest.partition(' +')
        old, new = pair.split('>', 1)
        return dest, ('' if old == '-' else old), ('' if new == '-' else new), int(more or 0)
    except ValueError:
        return '', '', '', 0


def month_key(ts: float) -> str:
    return time.strftime('%Y-%m', time.localtime(ts))


def hour_start(ts: float) -> float:
    lt = time.localtime(ts)
    return time.mktime((lt.tm_year, lt.tm_mon, lt.tm_mday, lt.tm_hour, 0, 0, 0, 0, -1))


def is_link_key(key) -> bool:
    """A link call as the hour records count it: no lower case, no ',' ':' or blank. Not one: the first word of a
    text that does not start with a call ('routes' of a 'clear' before R83, a lock of several calls 'MD1AAA,', an
    AXIP address 'ip:port') - such keys of older files are left out when they are read (history_stats)."""
    return isinstance(key, str) and bool(key) and key == key.upper() and not any(c in key for c in ',: ')


def link_of(kind: str, text: str) -> str:
    """Link call of a change log entry (formats of engine/link_manager/routing_db); '' = no single link."""
    if kind in ('route+', 'route-'):
        return text.split(' via ', 1)[1].strip() if ' via ' in text else ''
    if kind == 'clear':
        # 'routes via <call> dropped' (routing_db): before, the first word 'routes' was counted as a link
        rest = text.split(' via ', 1)[1].split() if ' via ' in text else []
        link = rest[0] if rest else ''
    elif kind in LINK_KINDS:
        link = text.split(' ', 1)[0].rstrip(':')
    else:
        return ''
    return link if is_link_key(link) else ''


def rtt_class(rtt: int) -> int:
    """Index of the rtt_h class of a round trip time (10 ms)."""
    return bisect.bisect_right(RTT_CLASSES, int(rtt))


class HourStats:
    """Counters of the running hour (worker)."""

    def __init__(self, start: float):
        self.start = start
        self.counts = {}               # kind -> n
        self.links = {}                # link -> {kind: n}
        self.nodes_min = None
        self.nodes_max = None
        self.flaps = {}                # node -> n
        self.link_min = {}             # link -> [minutes up, minutes seen]
        self.rtt = {}                  # link -> [sum, count, max, min] (10 ms)
        self.rtt_h = {}                # link -> [n0 .. n7] (RTT_CLASSES)
        self.his_q = {}                # link -> [min, max] reported by the neighbour (10 ms)
        self.echo = {}                 # link -> {target} reported back (B14)

    def count(self, kind: str, link: str = '', num: int = 1):
        self.counts[kind] = self.counts.get(kind, 0) + num
        if link:
            entry = self.links.setdefault(link, {})
            entry[kind] = entry.get(kind, 0) + num

    def nodes(self, num: int):
        self.nodes_min = num if self.nodes_min is None else min(self.nodes_min, num)
        self.nodes_max = num if self.nodes_max is None else max(self.nodes_max, num)

    def flap(self, node: str):
        self.flaps[node] = self.flaps.get(node, 0) + 1
        self.count('flap')

    def link_minute(self, link: str, up: bool):
        entry = self.link_min.setdefault(link, [0, 0])
        entry[0] += 1 if up else 0
        entry[1] += 1

    def add_rtt(self, link: str, rtt: int):
        rtt = int(rtt)
        entry = self.rtt.get(link)
        if entry is None:
            self.rtt[link] = [rtt, 1, rtt, rtt]
        else:
            entry[0] += rtt
            entry[1] += 1
            entry[2] = max(entry[2], rtt)
            entry[3] = min(entry[3], rtt)
        self.rtt_h.setdefault(link, [0] * (len(RTT_CLASSES) + 1))[rtt_class(rtt)] += 1

    def add_his_q(self, link: str, quality: int):
        quality = int(quality)
        entry = self.his_q.get(link)
        if entry is None:
            self.his_q[link] = [quality, quality]
        else:
            entry[0] = min(entry[0], quality)
            entry[1] = max(entry[1], quality)

    def add_echo(self, link: str, target: str):
        targets = self.echo.get(link)
        if targets is None:
            targets = self.echo[link] = set()
        targets.add(target)

    def top_flaps(self, num: int = FLAP_TOP) -> tuple:
        """({node: n} of the num nodes that flapped most, sum of the others)."""
        ranked = sorted(self.flaps.items(), key=lambda item: (-item[1], item[0]))
        return dict(ranked[:num]), sum(n for _node, n in ranked[num:])

    def record(self, end: float, nodes: int, links_up: int, check: dict, traffic: dict,
               partial: bool = False, via=None) -> dict:
        """via(node) -> link call of its best route ('' = none), only for the flapping nodes."""
        self.nodes(nodes)
        flaps, rest = self.top_flaps()
        flaps_via = {}
        for node, num in self.flaps.items():
            link = via(node) if via is not None else ''
            if node in flaps:
                flaps_via[node] = link
            if link:
                entry = self.links.setdefault(link, {})
                entry['flap'] = entry.get('flap', 0) + num
        return dict(t=self.start, end=end, hour=time.strftime('%Y-%m-%d %H', time.localtime(self.start)),
                    partial=partial, nodes=nodes, nodes_min=self.nodes_min, nodes_max=self.nodes_max,
                    links_up=links_up, counts=dict(self.counts), links={k: dict(v) for k, v in self.links.items()},
                    check=dict(check), traffic=traffic.get('traffic', {}), ports=traffic.get('ports', {}),
                    flaps=flaps, flaps_rest=rest, flaps_via=flaps_via,
                    link_min={k: list(v) for k, v in self.link_min.items()},
                    rtt={k: list(v) for k, v in self.rtt.items()},
                    rtt_h={k: list(v) for k, v in self.rtt_h.items()},
                    his_q={k: list(v) for k, v in self.his_q.items()},
                    echo={k: len(v) for k, v in self.echo.items()})

    def neighbour_counts(self) -> dict:
        """Any thread, no lock: {link: {l_try, l_up, l_up_out, l_down, l_flap, echo}} of the running hour
        (the worker may change the dicts meanwhile: tried again; {} when it does not settle)."""
        for _ in range(3):
            try:
                out = {link: {k: v for k, v in kinds.items() if k in NEIGHBOUR_KINDS}
                       for link, kinds in list(self.links.items())}
                for link, targets in list(self.echo.items()):
                    out.setdefault(link, {})['echo'] = len(targets)
                return {link: kinds for link, kinds in out.items() if kinds}
            except RuntimeError:
                continue
        return {}


class RoutingHistory:
    def __init__(self, path: str, keep_days: int = 180, enabled: bool = True):
        self.path = path
        self._parent_missing_logged = False
        self.keep_days = int(keep_days)
        self.enabled = bool(enabled)
        self._q = queue.Queue(maxsize=QUEUE_MAX)
        self._thread = None
        self.hour = HourStats(hour_start(time.time()))
        self.errors = 0
        self.dropped = 0            # items not queued: writer too slow or dead (queue full)
        self.recent_rtt = {}                        # link -> deque((time, rtt)) worker writes
        self.recent = deque(maxlen=RECENT_HOURS)    # closed hour records (also with history off)
        self._lost = {}                             # node -> time of node- (flap detection)
        self._link_down_at = {}                     # link -> time of its last down (link flap, B14)
        self._locks_month = {}                      # month -> lock log entries written (NETROM-119, MONTH_MAX)
        self.locks_over = 0                         # lock log entries not written: month full
        self.locks_bad = 0                          # lock log lines skipped at load (broken, R50-LL-4)

    # ------------------------------------------------------------------ worker side
    def on_change(self, kind: str, text: str):
        """RoutingDB.change_hook: every change log entry."""
        link = link_of(kind, text)
        self.hour.count(kind, link)
        if kind in ('node-', 'node+'):
            self._node_change(kind, text.split(' ', 1)[0].strip())
        if self.enabled and kind not in COUNT_ONLY:
            self._put('events', dict(t=int(time.time() * 10) / 10, k=kind, x=text, l=link))

    def count(self, kind: str, link: str = ''):
        self.hour.count(kind, link)

    # ------------------------------------------------------------------ lock log (NETROM-119)
    def on_lock(self, entry: dict):
        """RoutingDB.lock_hook: one lock log entry to locks_YYYY-MM.jsonl, at most MONTH_MAX per month."""
        if not self.enabled:
            return
        month = month_key(entry.get('t', time.time()))
        written = self._locks_month.get(month, 0)
        if written >= LOCK_MONTH_MAX:
            self.locks_over += 1
            if self.locks_over == 1:
                logger.warning(f'Routing history: lock log of {month} is full ({LOCK_MONTH_MAX} entries), '
                               f'further entries are only kept in memory')
            return
        self._locks_month[month] = written + 1
        self._put('locks', entry)

    def load_locks(self, num: int, now: float | None = None) -> list:
        """At start: the last num lock log entries of this and the last month (oldest first); also counts the
        entries of this month for the MONTH_MAX limit."""
        now = time.time() if now is None else now
        this = month_key(now)
        day = time.localtime(now).tm_mday
        months = [month_key(now - day * 86400), this]          # a day of the last month, this month
        found = []
        for month in dict.fromkeys(months):
            name = os.path.join(self.path, f'locks_{month}.jsonl')
            try:
                with open(name, encoding='utf-8') as file:
                    lines = file.read().splitlines()
            except OSError:
                continue
            if month == this:
                self._locks_month[month] = max(self._locks_month.get(month, 0), len(lines))
            for line in lines:
                try:
                    entry = json.loads(line)
                except ValueError:
                    self.locks_bad += 1
                    continue
                t = entry.get('t') if isinstance(entry, dict) else None
                if isinstance(t, (int, float)) and not isinstance(t, bool):
                    found.append(entry)
                else:
                    self.locks_bad += 1                 # R50-LL-4: one bad line costs only itself
        found.sort(key=lambda e: e.get('t', 0))
        return found[-max(0, int(num)):] if num else []

    # neighbour audit (B14): worker side, counted in the hour record per link
    def link_try(self, link: str):
        """PoPT starts a link attempt to this neighbour."""
        self.hour.count('l_try', link)

    def link_try_undo(self, link: str):
        """NETROM-105: the attempt did not go out (port restarting); taken back if still in this hour."""
        if self.hour.links.get(link, {}).get('l_try', 0) > 0:
            self.hour.count('l_try', link, -1)

    def link_up(self, link: str, outgoing: bool, now: float | None = None):
        now = time.time() if now is None else now
        self.hour.count('l_up', link)
        if outgoing:
            self.hour.count('l_up_out', link)
        down_at = self._link_down_at.pop(link, None)
        if down_at is not None and now - down_at <= FLAP_WINDOW:
            self.hour.count('l_flap', link)

    def link_down(self, link: str, now: float | None = None):
        now = time.time() if now is None else now
        self.hour.count('l_down', link)
        if len(self._link_down_at) > 5000:              # bounded: forget the oldest
            for old in sorted(self._link_down_at, key=self._link_down_at.get)[:1000]:
                del self._link_down_at[old]
        self._link_down_at[link] = now

    def echo(self, link: str, target: str):
        """The neighbour reported a target although its NODES entry names us as its best neighbour."""
        self.hour.add_echo(link, target)

    def rtt(self, link: str, value: int):
        """Worker: a measured round trip time of a link (10 ms)."""
        self.hour.add_rtt(link, value)
        ring = self.recent_rtt.get(link)
        if ring is None:
            ring = self.recent_rtt[link] = deque(maxlen=RECENT_RTT)
        ring.append((time.time(), int(value)))

    def recent_rtts(self) -> dict:
        """Any thread, no lock: {link: [(time, rtt 10 ms), ...]} of the last RECENT_RTT
        measurements per link (memory only, empty after a restart)."""
        for _ in range(3):
            try:
                return {link: list(ring) for link, ring in list(self.recent_rtt.items())}
            except RuntimeError:            # changed by the worker meanwhile: try again
                continue
        return {}

    def his_quality(self, link: str, value: int):
        """Worker: quality the neighbour reported in its L3RTT (10 ms, half round trip)."""
        if value > 0:
            self.hour.add_his_q(link, value)

    def _node_change(self, kind: str, node: str, now: float | None = None):
        """node- remembers the time; node+ within FLAP_WINDOW counts one flap."""
        now = time.time() if now is None else now
        if kind == 'node-':
            if len(self._lost) > 5000:          # bounded: forget the oldest losses
                for old in sorted(self._lost, key=self._lost.get)[:1000]:
                    del self._lost[old]
            self._lost[node] = now
            return
        lost = self._lost.pop(node, None)
        if lost is not None and now - lost <= FLAP_WINDOW:
            self.hour.flap(node)

    def recent_flaps(self, hours: int = 1) -> tuple:
        """Worker (CLI ROUTING FLAP, status block): ({node: n}, {node: link}, rest) of the running
        hour and the last hours-1 closed hours; newest link wins; rest = flaps_rest of those hours."""
        flaps, via, rest = dict(self.hour.flaps), {}, 0
        closed = max(0, min(int(hours), RECENT_HOURS + 1) - 1)
        for record in (list(self.recent)[-closed:] if closed else []):
            for node, num in record.get('flaps', {}).items():
                flaps[node] = flaps.get(node, 0) + num
            via.update({k: v for k, v in record.get('flaps_via', {}).items() if v})
            rest += record.get('flaps_rest', 0)
        return flaps, via, rest

    def hour_due(self, now: float) -> bool:
        return now - self.hour.start >= 3600

    def close_hour(self, now: float, nodes: int, links_up: int, check: dict, traffic: dict,
                   partial: bool = False, via=None, stability=None):
        record = self.hour.record(now, nodes, links_up, check, traffic, partial=partial, via=via)
        if stability:
            record['stability'] = stability         # PRIO 96 stage A (ROUTING_STABILITAET.md 3.1)
        self.recent.append(record)
        if self.enabled:
            self._put('hours', record)
        for node in [n for n, t in self._lost.items() if now - t > FLAP_WINDOW]:
            del self._lost[node]
        self.hour = HourStats(hour_start(now))
        self.hour.nodes(nodes)

    def _put(self, name: str, obj: dict):
        try:
            self._q.put_nowait((name, obj.get('t', time.time()), obj))
        except queue.Full:
            self.dropped += 1
            if self.dropped == 1 or self.dropped % 10000 == 0:
                logger.warning(f'Routing history: writer queue full, {self.dropped} entries dropped')

    # ------------------------------------------------------------------ writer thread
    def start(self):
        if self._thread is not None:
            return
        self._thread = threading.Thread(target=self._writer, name='RoutingHistory', daemon=True)
        self._thread.start()

    def stop(self, timeout: float = 2.0):
        if self._thread is None:
            return
        try:
            self._q.put(None, timeout=timeout)
        except queue.Full:
            logger.warning('Routing history: writer queue full at stop, last entries not written')
        self._thread.join(timeout=timeout)
        self._thread = None

    def _writer(self):
        buffer = {}                 # file name -> [lines]
        first = None
        last_cleanup = 0.0
        failed = set()              # errors already logged (each kind once)
        while True:
            try:
                item = self._q.get(timeout=5)
            except queue.Empty:
                item = False
            stop = item is None
            try:
                if item:
                    name, ts, obj = item
                    fname = f'{name}_{month_key(ts)}.jsonl'
                    buffer.setdefault(fname, []).append(
                        json.dumps(obj, separators=(',', ':'), ensure_ascii=False, default=str))
                    first = first or time.monotonic()
                if buffer and (stop or time.monotonic() - first >= FLUSH_SEC or sum(map(len, buffer.values())) > 500):
                    self._flush(buffer)
                    buffer, first = {}, None
                if time.time() - last_cleanup > 86400:
                    last_cleanup = time.time()
                    self.cleanup()
            except Exception as ex:     # the writer must not die: the queue would grow, the history stop
                self.errors += 1
                buffer, first = {}, None
                if repr(ex) not in failed and len(failed) < 20:
                    failed.add(repr(ex))
                    logger.error(f'Routing history: writer error: {ex!r}', exc_info=True)
            if stop:
                return

    def _flush(self, buffer: dict):
        parent = os.path.dirname(os.path.abspath(self.path))
        if not os.path.isdir(parent):
            # the data folder itself is gone (renamed or removed while running): do not build a half new
            # data/ tree, drop these records (CORE>NETROM-12)
            self.errors += 1
            if not self._parent_missing_logged:
                self._parent_missing_logged = True
                logger.warning(f'Routing history: data folder {parent} is missing, records are dropped')
            return
        self._parent_missing_logged = False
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
