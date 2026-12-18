"""
Route check and stabilisation (PoPT, Phase 7; BERICHT_PHASE7.md 3-5, 11).

Per (destination, neighbour) pair a state  ok -> suspect -> dead -> ok  is kept from
  - passive signals that occur anyway: L4 circuit set-up / data timeout ('failure'), L4
    circuit connected, NRR results (manual or automatic);
  - active NRR checks of the planner (on demand after a suspicion, cyclic), both off by
    default and limited: one check at a time, minimum gap, once per destination and
    interval, byte budget per hour, pause while circuits run or the first hop is busy.

'dead' needs fail_count failures within fail_window, at least one of them from an NRR
check (a single timeout or L4 failure never locks). An NRR answer that came back with
'no route' or 'loop' is a definite failure of that way: it makes the pair 'dead' at once and
always counts, also a manual one with the passive signals off. ok_count successes (spaced by
min_gap) or a new announcement after a withdrawal reactivate it; max_block ends every lock.

On demand a suspect pair is checked again over the same neighbour every
max(min_gap, fail_window / fail_count) while it is suspect and inside fail_window, so that
fail_count checks fit into the window; alternatives and cyclic checks keep per_dest.

Effect (config check.effect, default off -> display only, 'dead, ignored'): the route gets
local quality 0 and further reports of that neighbour for that destination are ignored
(RoutingDB.route_blocks). Manual blocks (config check.blocked) always act.

Thread model: everything runs in the routing worker under db.lock.
"""
import time
from collections import OrderedDict, deque

from core.routing.constants import DG, LEARN, is_netrom_class

OK, SUSPECT, DEAD = 'ok', 'suspect', 'dead'
MAX_PAIRS = 2000
MAX_EVENTS = 20
NRR_BASE = 20                    # L3 + L4 header of an NRR frame
NRR_ENTRY = 8                    # call + quality byte per hop entry
HARD_FAIL = ('no_route', 'loop')  # NRR answers that prove the way is broken (nrr.answer_status)


def nrr_cost(hops: int) -> int:
    """Estimated bytes of one NRR check on all hops (out and back, the frame grows per hop)."""
    hops = max(1, int(hops))
    return sum(NRR_BASE + NRR_ENTRY * i for i in range(1, 2 * hops + 1))


class PairState:
    __slots__ = ('dest', 'nbr', 'state', 'fails', 'oks', 'last_ok_count', 'since', 'last', 'events',
                 'blocked', 'last_check', 'reported')

    def __init__(self, dest: str, nbr: str):
        self.dest, self.nbr = dest, nbr
        self.state = OK
        self.fails = deque()          # (time, active) of failures inside the window
        self.oks = 0
        self.last_ok_count = 0.0
        self.since = time.time()
        self.last = 0.0
        self.events = deque(maxlen=MAX_EVENTS)      # (time, ok, source, detail)
        self.blocked = False          # effect applied (RoutingDB.route_blocks)
        self.last_check = 0.0         # last NRR check of this pair (own planner or manual)
        self.reported = None          # last quality the neighbour reported while blocked

    def snapshot(self) -> dict:
        return dict(dest=self.dest, nbr=self.nbr, state=self.state, fails=len(self.fails), oks=self.oks,
                    since=self.since, last=self.last, blocked=self.blocked, last_check=self.last_check,
                    events=[dict(time=t, ok=ok, source=src, detail=det) for t, ok, src, det in self.events])


class RouteCheck:
    def __init__(self, engine):
        self.e = engine
        self.db = engine.db
        self.cfg = {}
        self.pairs: OrderedDict[tuple[str, str], PairState] = OrderedDict()
        self.paths: dict[str, list[str]] = {}       # dest -> calls of the last good NRR path
        self.pending: dict[int, dict] = {}          # NRR uid -> dict(dest, via, auto, cost)
        self.budget = deque()                       # (time, bytes) of the last hour
        self.next_auto = 0.0
        self.pause = ''                             # reason the planner waits (GUI/CLI)
        self.sent = dict(auto=0, manual=0)
        self._cycle = deque()                       # cyclic: destinations still to check
        self._demand = deque()                      # on demand: (dest, nbr) to check
        self._manual: set[tuple[str, str]] = set()

    # ------------------------------------------------------------------ config
    def configure(self, cfg: dict):
        self.cfg = dict(cfg)
        self.e.nrr.timeout = int(cfg.get('timeout', 120))
        manual = {tuple(pair) for pair in cfg.get('blocked', [])}
        for dest, nbr in self._manual - manual:
            state = self.pairs.get((dest, nbr))
            if state is None or not state.blocked or state.state != DEAD:
                self.db.unblock_route(dest, nbr)
        self._manual = manual
        for dest, nbr in manual:
            self._apply_block(dest, nbr)
        if not cfg.get('effect'):
            # effect switched off: auto locks only stay visible
            for state in self.pairs.values():
                if state.blocked and (state.dest, state.nbr) not in manual:
                    self.db.unblock_route(state.dest, state.nbr)
                    state.blocked = False
        else:
            for state in self.pairs.values():
                if state.state == DEAD and not state.blocked:
                    self._apply_block(state.dest, state.nbr)
                    state.blocked = True
        if not cfg.get('cyclic'):
            self._cycle.clear()
        if not cfg.get('on_demand'):
            self._demand.clear()

    def _apply_block(self, dest: str, nbr: str):
        peer = next((p for p in self.db.peers if p.call == nbr), None)
        if peer is not None:
            self.db.block_route(peer, dest)
        else:
            self.db.route_blocks.setdefault((dest, nbr), 0)

    # ------------------------------------------------------------------ passive signals
    def _pair(self, dest: str, nbr: str) -> PairState:
        key = (dest, nbr)
        state = self.pairs.get(key)
        if state is None:
            if len(self.pairs) >= MAX_PAIRS:
                for old_key, old in list(self.pairs.items()):
                    if old.state == OK:
                        del self.pairs[old_key]
                        break
                else:
                    self.pairs.popitem(last=False)
            state = self.pairs[key] = PairState(dest, nbr)
        else:
            self.pairs.move_to_end(key)
        return state

    def l4_result(self, cir, kind: str):
        """engine.l4_event(): 'connected' = success, 'failure' = set-up or data timeout."""
        if not self.cfg.get('passive', True) or kind not in ('connected', 'failure'):
            return
        if getattr(cir, 'end_cause', '') == 'node_lost':
            return                    # the route is already gone (TNN behaviour), no new signal
        dest = cir.l3node
        if not dest:
            return
        _node, peer, quality = self.db.iscall(dest, DG)     # L4 frames use the DG route (send_l4)
        if peer is None:
            return
        self.observe(dest, peer.call, kind == 'connected', 'l4', kind)

    def nrr_result(self, result: dict):
        """nrr._store(): every finished NRR request (manual, CLI, automatic)."""
        dest, via = result.get('dest', ''), result.get('via', '')
        info = self.pending.pop(result.get('uid'), None)
        if not dest or not via or result.get('flex'):
            return
        status = result.get('status')
        ok = status == 'ok'
        hard = status if status in HARD_FAIL else ''
        if ok:
            path = [h['call'] for h in result.get('hops', [])]
            if path:
                self.paths[dest] = path
        detail = result.get('text', '')[:80]
        if not ok and not hard and not self.cfg.get('passive', True) and not (info or {}).get('auto'):
            return
        self.observe(dest, via, ok, 'nrr' if (info or {}).get('auto') else 'nrr-manual', detail, active=True,
                     hard=hard)

    def on_request(self, uid: int, dest: str, via: str, hops: int, auto: bool):
        """A NRR request was sent (planner or manual): count it against the byte budget."""
        cost = nrr_cost(hops)
        self.pending[uid] = dict(dest=dest, via=via, auto=auto, cost=cost)
        self.budget.append((time.time(), cost))
        self.sent['auto' if auto else 'manual'] += 1
        state = self.pairs.get((dest, via))
        if state is not None:
            state.last_check = time.time()
        if auto:
            self.next_auto = time.time() + self.cfg.get('min_gap', 60)

    def observe(self, dest: str, nbr: str, ok: bool, source: str, detail: str = '', active: bool = False,
                hard: str = ''):
        """hard: reason of a definite failure ('no_route' / 'loop' NRR answer) -> 'dead' at once."""
        now = time.time()
        self.e.history.count(f"{source.split('-')[0]}_{'ok' if ok else 'fail'}", nbr)
        state = self._pair(dest, nbr)
        state.last = now
        state.events.append((now, ok, source, detail))
        if active:
            state.last_check = now
        window = self.cfg.get('fail_window', 30) * 60
        while state.fails and now - state.fails[0][0] > window:
            state.fails.popleft()
        if ok:
            if state.state == OK:
                state.fails.clear()
                return
            gap = self.cfg.get('min_gap', 60)
            if not state.oks or now - state.last_ok_count >= gap:
                state.oks += 1
                state.last_ok_count = now
            if state.oks >= self.cfg.get('ok_count', 2):
                self._set(state, OK, f'{state.oks} ok')
            return
        state.oks = 0
        state.fails.append((now, active))
        if state.state == DEAD:
            return
        if hard:
            self._set(state, DEAD, f"{source}: {hard.replace('_', ' ')}")
            return
        if state.state == OK:
            self._set(state, SUSPECT, source)
            if self.cfg.get('on_demand') and (dest, nbr) not in self._demand:
                self._demand.append((dest, nbr))
        if state.state == SUSPECT and len(state.fails) >= self.cfg.get('fail_count', 3) \
                and any(act for _t, act in state.fails):
            self._set(state, DEAD, f'{len(state.fails)} fails')

    def _set(self, state: PairState, new: str, reason: str):
        old, state.state = state.state, new
        state.since = time.time()
        if new == OK:
            state.fails.clear()
            state.oks = 0
            if state.blocked and (state.dest, state.nbr) not in self._manual:
                self.db.unblock_route(state.dest, state.nbr)
            state.blocked = False
        elif new == DEAD and self.cfg.get('effect'):
            self._apply_block(state.dest, state.nbr)
            state.blocked = True
        self.db.log_change('check', f'{state.dest} via {state.nbr}: {old} -> {new} ({reason})')

    # ------------------------------------------------------------------ timers (worker, 1 s)
    def tick(self):
        now = time.time()
        while self.budget and now - self.budget[0][0] > 3600:
            self.budget.popleft()
        max_block = self.cfg.get('max_block', 120) * 60
        for state in list(self.pairs.values()):
            if state.state != DEAD:
                continue
            if now - state.since > max_block:
                self._set(state, OK, 'max block time')
                continue
            if state.blocked:
                reported = self.db.route_blocks.get((state.dest, state.nbr))
                if state.reported == 0 and reported:
                    self._set(state, OK, 'announced again')    # withdrawn, then announced again
                    continue
                state.reported = reported
        self._planner(now)

    def used_bytes(self) -> int:
        return sum(cost for _t, cost in self.budget)

    def _planner(self, now: float):
        cfg = self.cfg
        if not (cfg.get('on_demand') or cfg.get('cyclic')):
            self.pause = 'off'
            return
        if self.pending or self.e.nrr.pending:
            self.pause = 'running'
            return
        if now < self.next_auto:
            self.pause = 'gap'
            return
        candidate = self._next_candidate(now)
        if candidate is None:
            self.pause = 'idle'
            return
        dest, peer, hops = candidate
        if self.used_bytes() + nrr_cost(hops) > cfg.get('bytes_hour', 4000):
            self.pause = 'budget'
            return
        reason = self._busy(peer)
        if reason:
            self.pause = reason
            return
        uid, err = self.e.nrr.request(dest, 'AUTO', via=peer.call)     # -> on_request()
        if uid:
            self.pause = ''
        else:
            self.pause = 'error'
            self.next_auto = now + cfg.get('min_gap', 60)

    def _busy(self, peer) -> str:
        """Pause reasons for an automatic check over this first hop."""
        if not peer.is_up:
            return 'link_down'      # a check never sets up a link (N- on demand)
        if self.e.l3.congested(peer, 0):
            return 'tx_queue'
        for cir in self.e.l4.active():
            _n, best, _q = self.db.iscall(cir.l3node, DG)
            if best is peer:
                return 'circuits' if not (cir.busy or cir.peer_busy) else 'choke'
        return ''

    def _allowed_peer(self, peer) -> bool:
        links = self.cfg.get('links') or []
        return not links or peer.call in links

    def _due(self, dest: str, nbr: str, now: float, interval: float = 0.0) -> bool:
        state = self.pairs.get((dest, nbr))
        interval = interval or self.cfg.get('per_dest', 6) * 3600
        return state is None or now - state.last_check >= interval

    def recheck_gap(self) -> float:
        """s between on-demand checks of a suspect pair: fail_count checks fit into fail_window."""
        window = self.cfg.get('fail_window', 30) * 60
        return max(float(self.cfg.get('min_gap', 60)), window / max(1, int(self.cfg.get('fail_count', 3))))

    def _next_candidate(self, now: float):
        # 1. on demand: suspect pairs, the suspect way again (recheck_gap), then the alternatives
        window = self.cfg.get('fail_window', 30) * 60
        recheck = self.recheck_gap()
        for key in list(self._demand):
            state = self.pairs.get(key)
            if state is None or state.state != SUSPECT or now - state.since > window:
                self._demand.remove(key)
                continue
            dest, nbr = key
            ways = self._ways(dest, with_alternatives=self.cfg.get('alternatives', True), first=nbr)
            for peer, hops in ways:
                gap = recheck if peer.call == nbr else 0.0
                if self._due(dest, peer.call, now, gap) and self._allowed_peer(peer):
                    return dest, peer, hops
        # 2. cyclic: every destination once per interval over its best way
        if not self.cfg.get('cyclic'):
            return None
        if not self._cycle:
            self._cycle.extend(sorted(self.db.nodes))
        for _ in range(len(self._cycle)):
            dest = self._cycle.popleft()
            ways = self._ways(dest, with_alternatives=False)
            if ways:
                peer, hops = ways[0]
                if self._due(dest, peer.call, now) and self._allowed_peer(peer):
                    return dest, peer, hops
        return None

    def _ways(self, dest: str, with_alternatives: bool, first: str = '') -> list:
        """NET/ROM neighbours that report dest themselves (NRR first hop rule), best first."""
        if self.e.is_own_call(dest):
            return []
        ways = []
        for peer in self.db.peers:
            if not is_netrom_class(peer.typ) or not (peer.options & DG) or peer.internal:
                continue
            entry = peer.routes.get(dest)
            if entry is None or not entry.quality or entry.quality == LEARN:
                continue
            ways.append((self.db.getquality(entry.quality, peer), peer, entry.lt or 1))
        ways.sort(key=lambda w: (w[1].call != first, w[0]))
        result = [(peer, hops) for _q, peer, hops in ways]
        return result if with_alternatives else result[:1]

    # ------------------------------------------------------------------ hints / snapshot
    def segments(self) -> list[dict]:
        """Probably failed segments X-Y: in the last good paths of >= 2 failing destinations,
        and in no path of a destination that is ok."""
        failing, good = {}, set()
        for state in self.pairs.values():
            path = self.paths.get(state.dest)
            if not path:
                continue
            half = path[:len(path) // 2 + 1]
            pairs = {(half[i], half[i + 1]) for i in range(len(half) - 1)}
            if state.state == OK:
                good |= pairs
            else:
                for pair in pairs:
                    failing.setdefault(pair, set()).add(state.dest)
        return [dict(a=a, b=b, dests=sorted(d)) for (a, b), d in sorted(failing.items())
                if len(d) >= 2 and (a, b) not in good]

    def hints(self) -> dict:
        learn_only = []
        for call in self.db.nodes:
            routes = [p.routes[call].quality for p in self.db.peers if call in p.routes and p.routes[call].quality]
            if routes and all(q == LEARN for q in routes):
                learn_only.append(call)
        return dict(learn_only=sorted(learn_only), unstable=self._unstable())

    def _unstable(self) -> list:
        """Destinations with more than 4 route changes in the last 30 min (change log)."""
        now = time.time()
        count = {}
        for ts, kind, text in self.db.changes:
            if kind in ('route+', 'route-') and now - ts <= 1800:
                dest = text.split(' via ')[0]
                count[dest] = count.get(dest, 0) + 1
        return sorted(dest for dest, num in count.items() if num > 4)

    def snapshot(self) -> dict:
        now = time.time()
        return dict(
            cfg=dict(self.cfg), pause=self.pause, used=self.used_bytes(), budget=self.cfg.get('bytes_hour', 0),
            next_auto=self.next_auto if self.next_auto > now else 0.0, sent=dict(self.sent),
            pending=len(self.pending), manual=sorted(list(p) for p in self._manual),
            pairs=[s.snapshot() for s in self.pairs.values() if s.state != OK or s.events],
            segments=self.segments(), hints=self.hints(),
        )

    def counts(self) -> dict:
        result = {OK: 0, SUSPECT: 0, DEAD: 0}
        for state in self.pairs.values():
            result[state.state] += 1
        result['manual'] = len(self._manual)
        return result
