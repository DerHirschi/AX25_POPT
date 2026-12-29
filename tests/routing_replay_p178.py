"""
routing_replay_p178 - PRIO 178 (KOORDINATION>PRP-105): replay the NET/ROM part of a decoded capture (axudp.jsonl of
the replay corpus, one JSON line per frame, see its LIESMICH.txt) into a routing engine: NODES broadcasts, INP3
RIFs and L3RTT frames to the station, on a simulated clock with the engine's second tick. No Tk, no ports, nothing
leaves the engine (tests/l3_replay.Replay). The corpus itself stays outside the repository; the tests run it only
where replay.corpus.corpus_dir finds it, else on a small synthetic excerpt (MD<n>xxx).

    rr = RoutingReplay(node='MD5AAA')
    stats = rr.run(iter_lines(path), limit=100_000)
    stats -> dict(frames, fed, nodes_ui, inp3, l3rtt, errors{type: n}, peers, nodes, aliases, routes,
                  best_changes, best_changes_max, seconds_sim, wall_s, peak_kb)
"""
import collections
import logging
import time
import tracemalloc
from unittest import mock

from ax25.ax25_netrom import codec
from core.routing.constants import INP, NETROM
from core.routing.routing_db import Peer
from l3_replay import Replay
from replay.corpus import call_str, iter_lines  # noqa: F401  (iter_lines: re-exported for the tests)
from replay.netrom import payload_of

BASE_T = 1_800_000_000.0        # simulated epoch of the capture's t = 0


class _LevelCount(logging.Handler):
    """ counts the log records of the run by level (ERROR and above: a finding of the replay) """
    def __init__(self):
        super().__init__(logging.WARNING)
        self.levels = collections.Counter()
        self.first = {}

    def emit(self, record):
        self.levels[record.levelname] += 1
        if record.levelno >= logging.ERROR:
            self.first.setdefault(record.getMessage()[:120], 0)
            self.first[record.getMessage()[:120]] += 1


class SimClock:
    def __init__(self):
        self.t = 0.0

    def time(self):
        return BASE_T + self.t

    def monotonic(self):
        return 10_000.0 + self.t


class RoutingReplay:
    def __init__(self, node: str = 'MD5AAA', tick: bool = True):
        self.rp = Replay(node=node, alias='AL9999', peers=())
        self.e = self.rp.e
        self.node = node
        self.tick = tick
        self.clock = SimClock()
        self.errors = collections.Counter()
        self.counts = collections.Counter()
        self._second = 0
        self._best = {}
        self.best_changes = collections.Counter()

    def _peer(self, call: str, inp: bool):
        peer = self.e.db.find_peer(call)
        if peer is None:
            typ = INP if inp else NETROM
            peer = Peer(dict(call=call, port_id=0, typ=typ))
            peer._apply_type(typ)
            peer.link_state = 'up'
            peer.quality = peer.my_quality = peer.his_quality = 100
            self.e.db.set_peers(list(self.e.db.peers) + [peer])
        elif inp and peer.typ != INP:
            peer._apply_type(INP)
        return peer

    def _advance(self, t: float):
        self.clock.t = max(self.clock.t, t)
        while self.tick and self._second < int(self.clock.t):
            self._second += 1
            try:
                with self.e.db.lock:
                    self.e._second_tick(self._second)
            except Exception as ex:     # noqa: BLE001  counted: the replay looks for exactly these
                self.errors[f'tick:{type(ex).__name__}'] += 1
            if self._second % 60 == 0:
                self._note_best()

    def _note_best(self):
        with self.e.db.lock:
            for dest in list(self.e.db.nodes):
                best = self.e._best_peer(dest)
                if dest in self._best and self._best[dest] != best:
                    self.best_changes[dest] += 1
                self._best[dest] = best

    def feed(self, line: dict):
        self.counts['frames'] += 1
        if line.get('dir') != 'in':
            return
        ax25 = (line.get('frame') or {}).get('ax25') or {}
        dst = call_str(ax25.get('dst'))
        if dst not in (self.node, codec.NODES_CALL):
            return              # not for this station (a UI to another node on the same AXUDP link)
        got = payload_of(ax25)
        if got is None:
            return
        kind, payload, ui = got
        self._advance(float(line.get('t', 0.0)))
        peer = self._peer(call_str(ax25.get('src')), kind == 'inp3')
        self.counts[kind] += 1
        try:
            with self.e.db.lock:
                if ui:
                    self.e.l3.rx_ui_broadcast(peer, payload)
                else:
                    self.e.l3.rx_frame(peer, payload)
        except Exception as ex:         # noqa: BLE001  counted: the replay looks for exactly these
            self.errors[f'{kind}:{type(ex).__name__}'] += 1

    def run(self, lines, limit: int = None) -> dict:
        start = time.perf_counter()
        self.log = _LevelCount()
        root = logging.getLogger()
        root.addHandler(self.log)
        tracemalloc.start()
        try:
            with mock.patch('time.time', self.clock.time), mock.patch('time.monotonic', self.clock.monotonic):
                for n, line in enumerate(lines):
                    if limit is not None and n >= limit:
                        break
                    self.feed(line)
                self._note_best()
            _cur, peak = tracemalloc.get_traced_memory()
        finally:
            tracemalloc.stop()
            root.removeHandler(self.log)
        return self.stats(time.perf_counter() - start, peak)

    def stats(self, wall_s: float = 0.0, peak: int = 0) -> dict:
        db = self.e.db
        with db.lock:
            aliases = {n.alias for n in db.nodes.values() if getattr(n, 'alias', '')}
            routes = sum(len(p.routes) for p in db.peers)
            per_peer = max((len(p.routes) for p in db.peers), default=0)
            nodes = len(db.nodes)
        return dict(frames=self.counts['frames'], nodes_ui=self.counts['nodes'], inp3=self.counts['inp3'],
                    l3rtt=self.counts['l3rtt'], errors=dict(self.errors), peers=len(db.peers), nodes=nodes,
                    aliases=len(aliases), routes=routes, routes_per_peer_max=per_peer,
                    best_changes=sum(self.best_changes.values()),
                    best_changes_max=max(self.best_changes.values(), default=0),
                    seconds_sim=round(self.clock.t), wall_s=round(wall_s, 2), peak_kb=peak // 1024,
                    log=dict(getattr(self, 'log', _LevelCount()).levels))
