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
from replay.netrom import classify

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
    def __init__(self, node: str = 'MD5AAA', tick: bool = True, rtt: bool = False, auto: dict = None):
        self.rp = Replay(node=node, alias='AL9999', peers=())
        self.e = self.rp.e
        # the replay has no NODE station in the config: without this the engine would reload the routing config
        # every 30 s (and drop the AutoRoute setting and its links) - the replay's own state, not the capture's
        self.e._check_node_call = lambda: None
        self.node = node
        self.tick = tick
        # rtt (KOORDINATION, PRIO 178): the link times of the capture - the station's own L3RTT probe out and its
        # return in give the real round trip (the text is not in the corpus, the times are), measured like
        # netrom_l3 (10 ms ticks + 2, update_peer_quality(measured // 2)); without it every link stays at 100
        self.rtt = rtt
        self._probe = {}
        # auto (PRIO 178 part 3): AutoRoute on with this cfg (routing['auto'], port 0) - no neighbour is set up by
        # the replay, the engine adds them (auto.decide / auto.add); a link counts as up while I frames come
        # (L2_IDLE_S without one: down, so auto.tick may remove it after idle_min)
        self.auto = auto
        self.refused = collections.Counter()
        self._last_i = {}
        self._nodes_senders = set()
        if auto is not None:
            self.e.auto.configure(dict(auto, ports={0: 4}))
            self.e.auto.locate = lambda _call: (None, None)     # no UserDB / locator in the replay
        self.clock = SimClock()
        self.errors = collections.Counter()
        self.counts = collections.Counter()
        self._second = 0
        self._best = {}
        self.best_changes = collections.Counter()

    L2_IDLE_S = 300

    def _auto_peer(self, call: str, inp: bool, ui: bool):
        peer = self.e.db.find_peer(call)
        if peer is None:
            typ, reason, km = self.e.auto.decide(call, 0, 0xCF)
            if typ is None:
                self.refused[reason] += 1
                return None
            peer = self.e.auto.add(call, 0, typ, km, 'nodes' if ui else 'link')
            peer.quality = peer.my_quality = peer.his_quality = 100
        if not ui:
            peer.link_state = 'up'
            self._last_i[peer.call] = self.clock.t
        if inp and peer.typ != INP:
            peer._apply_type(INP)
        return peer

    def _links_idle(self):
        for peer in self.e.db.peers:
            last = self._last_i.get(peer.call)
            if peer.link_state == 'up' and last is not None and self.clock.t - last > self.L2_IDLE_S:
                peer.link_state = 'down'

    def _peer(self, call: str, inp: bool, ui: bool = False):
        if self.auto is not None:
            return self._auto_peer(call, inp, ui)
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
            if self.auto is not None:
                self._links_idle()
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
        ax25 = (line.get('frame') or {}).get('ax25') or {}
        if self.rtt and self._own_probe(line, ax25):
            return
        if line.get('dir') != 'in':
            return
        dst = call_str(ax25.get('dst'))
        if dst not in (self.node, codec.NODES_CALL):
            return              # not for this station (a UI to another node on the same AXUDP link)
        got = classify(ax25)
        if got is None:
            return
        kind, payload, ui = got
        self._advance(float(line.get('t', 0.0)))
        peer = self._peer(call_str(ax25.get('src')), kind == 'inp3', ui)
        if peer is None:
            self.counts['dropped'] += 1
            return
        self.counts[kind] += 1
        if kind == 'nodes':
            self._nodes_senders.add(peer.call)
        try:
            with self.e.db.lock:
                if ui:
                    self.e.l3.rx_ui_broadcast(peer, payload)
                else:
                    self.e.l3.rx_frame(peer, payload)
        except Exception as ex:         # noqa: BLE001  counted: the replay looks for exactly these
            self.errors[f'{kind}:{type(ex).__name__}'] += 1
            return
        if kind == 'nodes':
            self._check_nodes(ax25, payload)

    def _check_nodes(self, ax25: dict, payload: bytes):
        """ Testwache P178 R1/R2: in this corpus the NODES ways are nearly all known from INP3 too, so a broken
        NODES decoder hardly shows in the table - the broadcast is decoded again (codec) and compared with its JSON:
        every entry, each with its quality """
        want = [(call_str(d.get('call')), int(d.get('q', 0))) for d in (ax25.get('netrom') or {}).get('dest') or ()]
        try:
            got = [(str(e['dest_call']), int(e['qual'])) for e in codec.decode_nodes_entries(payload[7:])]
        except Exception as ex:         # noqa: BLE001  counted: the replay looks for exactly these
            self.errors[f'nodes_decode:{type(ex).__name__}'] += 1
            return
        self.counts['nodes_entries'] += len(want)
        self.counts['nodes_decoded'] += len(got)
        self.counts['nodes_same'] += int(got == want)

    def _own_probe(self, line: dict, ax25: dict) -> bool:
        """ the station's own L3RTT: out notes the time per neighbour, the return sets the link time """
        nr = ax25.get('netrom') or {}
        if nr.get('kind') != 'l3' or call_str(nr.get('dest')) != codec.L3RTT_CALL \
                or call_str(nr.get('origin')) != self.node:
            return False
        t = float(line.get('t', 0.0))
        if line.get('dir') == 'out':
            self._probe[call_str(ax25.get('dst'))] = t
            return True
        sent = self._probe.pop(call_str(ax25.get('src')), None)
        if sent is None:
            return True
        self._advance(t)
        peer = self._peer(call_str(ax25.get('src')), False)
        if peer is None:
            return True
        measured = int((t - sent) * 100) + 2
        with self.e.db.lock:
            self.e.db.update_peer_quality(peer, measured // 2)
        self.counts['rtt'] += 1
        return True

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
            # Testwache P178 (R2): the ways over the neighbours that sent NODES - many different values, not one
            senders = [p for p in db.peers if p.call in self._nodes_senders]
            nr_quals = {e.quality for p in senders for e in p.routes.values()}
            nr_routes = sum(len(p.routes) for p in senders)
        return dict(frames=self.counts['frames'], nodes_ui=self.counts['nodes'], inp3=self.counts['inp3'],
                    l3rtt=self.counts['l3rtt'], rtt=self.counts['rtt'], dropped=self.counts['dropped'],
                    refused=dict(self.refused), auto_added=self.e.auto.added, errors=dict(self.errors),
                    peers=len(db.peers), nodes=nodes,
                    aliases=len(aliases), routes=routes, routes_per_peer_max=per_peer,
                    nodes_routes=nr_routes, nodes_quals=len(nr_quals),
                    nodes_entries=self.counts['nodes_entries'], nodes_decoded=self.counts['nodes_decoded'],
                    nodes_same=self.counts['nodes_same'],
                    best_changes=sum(self.best_changes.values()),
                    best_changes_max=max(self.best_changes.values(), default=0),
                    seconds_sim=round(self.clock.t), wall_s=round(wall_s, 2), peak_kb=peak // 1024,
                    log=dict(getattr(self, 'log', _LevelCount()).levels))
