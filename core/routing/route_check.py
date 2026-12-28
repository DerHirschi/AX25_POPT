"""
Route check and stabilisation (PoPT, Phase 7; BERICHT_PHASE7.md 3-5, 11).

Per (destination, neighbour) pair a state  ok -> suspect -> dead -> ok  is kept from
  - passive signals that occur anyway: L4 circuit set-up / data timeout ('failure'), L4
    circuit connected, NRR results (manual or automatic);
  - active NRR checks of the planner (on demand after a suspicion, cyclic), both off by
    default and limited: one check at a time, minimum gap, once per destination and
    interval, byte budget per hour (automatic checks only), pause while a circuit over the first hop has a
    backlog (choke / busy), its TX queue is congested or it is down; manual NRR never hold them back.

'dead' needs fail_count failures within fail_window, at least one of them from an NRR
check (a single timeout or L4 failure never locks), or fail_count automatic NRR checks failed in a row
without an ok in between, whatever their spacing (R50-RC-1: rechecks that do not fit into the window). Every NRR result counts, a manual one
too with the passive signals off ('passive' only switches the L4 signals); a timeout ('no
answer') is such a normal failure and makes the pair suspect. An NRR answer that came back with
'no route' is a definite failure of that way (HARD_FAIL): it makes the pair 'dead' at once and
always counts, also a manual one with the passive signals off. A loop ('not reached', TNN '*<loop>')
is no definite failure: it counts like a timeout (KOORDINATION 23.12.). ok_count successes (spaced by
min_gap) or a new announcement after a withdrawal reactivate it; max_block ends every lock.

Gaps (NETROM-113): min_gap spaces the on-demand checks, verifications and probes (after every automatic
check); cyclic checks have their own gap cyclic_gap after the last cyclic check, so they can run far less
often than the rechecks. cyclic_gap 0 (factory, old configs) keeps the former rule: a cyclic check waits
min_gap after every automatic check.

A suspect pair without a failure within fail_window (counted from its last failure) goes back to ok,
'suspicion expired' (NETROM-115), unless a verification or a check of it is still open.

On demand a suspect pair is checked again over the same neighbour every
max(min_gap, fail_window / fail_count) while it is suspect and inside fail_window, so that
fail_count checks fit into the window; alternatives and cyclic checks keep per_dest.

Effect (config check.effect, default off -> display only, 'dead, ignored'): the route gets
local quality 0 and further reports of that neighbour for that destination are ignored
(RoutingDB.route_blocks). Manual blocks (config check.blocked) always act.

Verification (config check.verify, default on, independent of on_demand / cyclic):
  - a MANUAL NRR answer 'no route' makes the pair only 'suspect'; one automatic NRR
    over the same neighbour after recheck_gap() decides: ok -> ok, 'no route' -> dead;
  - the same when fail_count is reached by a MANUAL NRR failure (timeout, not reached) or when no automatic
    NRR is among the failures (NETROM-113): no lock on manual checks alone, the automatic NRR decides
    (ok -> ok, a failure -> dead);
  - shortly before a lock ends one NRR goes over the locked neighbour (while it still reports
    the destination): ok -> released, 'no route' (or two failures such as timeouts or loops) -> locked again.
Probation (with effect): a released way comes back probation_factor times worse (transport
time, also in exports) and the factor halves every probation_step minutes down to 1 - only if
another way to the destination exists, else it is released in full at once. A failure during
probation locks it again. Backoff (check.backoff): every new lock of the same way after a
failed probation / verification lasts twice as long, up to backoff_max; a passed probation
resets it.

Thread model: everything runs in the routing worker under db.lock.
"""
from __future__ import annotations
import time
from collections import OrderedDict, deque

from core.routing import lock_log
from core.routing.constants import DG, LEARN, is_netrom_class

OK, SUSPECT, DEAD, PROBATION = 'ok', 'suspect', 'dead', 'probation'
MAX_PAIRS = 2000
MAX_EVENTS = 20
NRR_BASE = 20                    # L3 + L4 header of an NRR frame
NRR_ENTRY = 8                    # call + quality byte per hop entry
HARD_FAIL = ('no_route',)  # NRR answers that prove the way is broken (nrr.answer_status)
# Loops are NOT among them, neither 'not_reached' (own request back over a loop, NETROM-108) nor a TNN answer
# '*<loop>' (H48-NRR-3): decision KOORDINATION 23.12. - loops are often short-lived while routing settles after a
# link change; one rule for all, they count like a timeout (lock after fail_count)


def nrr_cost(hops: int) -> int:
    """Estimated bytes of one NRR check on all hops (out and back, the frame grows per hop)."""
    hops = max(1, int(hops))
    return sum(NRR_BASE + NRR_ENTRY * i for i in range(1, 2 * hops + 1))


class _Fail(tuple):
    """(time, active) of one failure; .manual: from a manual NRR check (NETROM-113). Stays a pair, so readers and
    tests that unpack (time, active) keep working."""
    __slots__ = ()
    manual = False

    def __new__(cls, when: float, active: bool, manual: bool = False):
        fail = tuple.__new__(_ManualFail if manual else cls, (when, active))
        return fail


class _ManualFail(_Fail):
    __slots__ = ()
    manual = True


class PairState:
    __slots__ = ('dest', 'nbr', 'state', 'fails', 'oks', 'last_ok_count', 'since', 'last', 'events',
                 'blocked', 'last_check', 'reported', 'level', 'factor', 'step_since', 'probes', 'lock',
                 'streak')

    def __init__(self, dest: str, nbr: str):
        self.dest, self.nbr = dest, nbr
        self.state = OK
        self.fails = deque()          # _Fail (time, active) of failures inside the window, .manual: nrr-manual
        self.oks = 0
        self.last_ok_count = 0.0
        self.since = time.time()
        self.last = 0.0
        self.events = deque(maxlen=MAX_EVENTS)      # (time, ok, source, detail)
        self.blocked = False          # effect applied (RoutingDB.route_blocks)
        self.last_check = 0.0         # last NRR check of this pair (own planner or manual)
        self.reported = None          # last quality the neighbour reported while blocked
        self.level = 0                # backoff: the lock lasts max_block * 2**level
        self.factor = 0               # probation: current penalty factor (0 = none)
        self.step_since = 0.0         # probation: start of the current step
        self.probes = 0               # verification NRRs sent in the current lock
        self.streak = 0               # automatic NRR failures in a row without an ok (R50-RC-1, no window)
        self.lock = 0.0               # s, length of the current lock (dead)

    def snapshot(self) -> dict:
        return dict(dest=self.dest, nbr=self.nbr, state=self.state, fails=len(self.fails), oks=self.oks,
                    since=self.since, last=self.last, blocked=self.blocked, last_check=self.last_check,
                    level=self.level, factor=self.factor, probes=self.probes,
                    until=self.since + self.lock if self.state == DEAD and self.lock else 0.0,
                    step_since=self.step_since if self.state == PROBATION else 0.0,
                    events=[dict(time=t, ok=ok, source=src, detail=det) for t, ok, src, det in self.events])


class RouteCheck:
    def __init__(self, engine):
        self.e = engine
        self.db = engine.db
        self.cfg = {}
        self.pairs: OrderedDict[tuple[str, str], PairState] = OrderedDict()
        self.paths: dict[str, list[str]] = {}       # dest -> calls of the last good NRR path
        self.pending: dict[int, dict] = {}          # NRR uid -> dict(dest, via, auto, cost)
        self.budget = deque()                       # (time, bytes) of the automatic checks in the last hour
        self.manual_budget = deque()                # (time, bytes) of manual NRR (NETROM-116: not in the budget)
        self.next_auto = 0.0                        # min_gap: next on-demand check / verification / probe
        self.next_cyclic = 0.0                      # cyclic_gap (NETROM-113): next cyclic check, 0 = next_auto
        self.pause = ''                             # reason the planner waits (GUI/CLI)
        self.sent = dict(auto=0, manual=0)
        self._cycle = deque()                       # cyclic: destinations still to check
        self._demand = deque()                      # on demand: (dest, nbr) to check
        self._manual: set[tuple[str, str]] = set()
        self._configured = False                    # NETROM-119: first configure() (start) logs no sysop locks
        self._verify: OrderedDict[tuple[str, str], float] = OrderedDict()   # suspicion -> due time
        self._next_kind = ''                        # kind of the next own request (on_request)

    # ------------------------------------------------------------------ config
    def configure(self, cfg: dict):
        self.cfg = dict(cfg)
        self.e.nrr.timeout = int(cfg.get('timeout', 120))
        manual = {tuple(pair) for pair in cfg.get('blocked', [])}
        for dest, nbr in sorted(self._manual - manual):            # sorted: a stable order in the lock log
            state = self.pairs.get((dest, nbr))
            auto = state is not None and state.blocked and state.state == DEAD
            if not auto:
                self.db.unblock_route(dest, nbr)
            # NETROM-119: an automatic lock of the route check stays: the log says so, not 'free'
            lock_log.record(self.db, lock_log.SRC_MANUAL, dest, nbr, 'locked', 'locked' if auto else 'free', 'sysop')
        if self._configured:                # not the locks of the config at start
            for dest, nbr in sorted(manual - self._manual):
                lock_log.record(self.db, lock_log.SRC_MANUAL, dest, nbr, 'free', 'locked', 'sysop')
        self._configured = True
        self._manual = manual
        for dest, nbr in manual:
            self._apply_block(dest, nbr)
        if not cfg.get('effect'):
            # effect switched off: auto locks only stay visible, probation ends
            for state in self.pairs.values():
                if state.blocked and (state.dest, state.nbr) not in manual:
                    self.db.unblock_route(state.dest, state.nbr)
                    state.blocked = False
                    if state.state == DEAD:     # R50-LL-1: the lock ends, the way stays dead (display only)
                        lock_log.record(self.db, lock_log.SRC_CHECK, state.dest, state.nbr, 'locked', DEAD,
                                        'effect_off', 'effect off')
                if state.state == PROBATION:
                    self._set(state, OK, 'effect off', 'effect_off')
        else:
            for state in self.pairs.values():
                if state.state == DEAD and not state.blocked:
                    self._apply_block(state.dest, state.nbr)
                    state.blocked = True
                    lock_log.record(self.db, lock_log.SRC_CHECK, state.dest, state.nbr, DEAD, 'locked',
                                    'effect_on', 'effect on')       # R50-LL-1
        if not cfg.get('cyclic'):
            self._cycle.clear()
        if not cfg.get('on_demand'):
            self._demand.clear()
        if not cfg.get('verify', True):
            self._verify.clear()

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
        kind = (info or {}).get('kind', '')
        if kind == 'probe':
            self._probe_result(dest, via, ok, hard, detail)
            return
        if kind == 'verify' and (dest, via) in self.pairs and self.pairs[(dest, via)].state == SUSPECT:
            state = self.pairs[(dest, via)]
            self.e.history.count(f"nrr_{'ok' if ok else 'fail'}", via)
            state.events.append((time.time(), ok, 'verify', detail))
            state.last_check = state.last = time.time()
            if ok:
                self._set(state, OK, 'verify: ok')
            elif hard:
                self._set_dead(state, f"verify: {hard.replace('_', ' ')}", why='verify')
            else:
                self.observe(dest, via, False, 'verify', detail, active=True)
            return
        # every NRR result counts, also a manual one with the passive signals off: a timeout
        # ('no answer') is a normal failure (suspect, locked after fail_count in fail_window)
        self.observe(dest, via, ok, 'nrr' if (info or {}).get('auto') else 'nrr-manual', detail, active=True,
                     hard=hard)

    def on_request(self, uid: int, dest: str, via: str, hops: int, auto: bool):
        """A NRR request was sent (planner or manual): count it against the byte budget."""
        cost = nrr_cost(hops)
        kind, self._next_kind = (self._next_kind if auto else ''), ''
        self.pending[uid] = dict(dest=dest, via=via, auto=auto, cost=cost, kind=kind)
        (self.budget if auto else self.manual_budget).append((time.time(), cost))   # NETROM-116
        self.sent['auto' if auto else 'manual'] += 1
        state = self.pairs.get((dest, via))
        if state is not None:
            state.last_check = time.time()
            if kind == 'probe':
                state.probes += 1
        if kind == 'verify':
            self._verify.pop((dest, via), None)
        if auto:
            self.next_auto = time.time() + self.cfg.get('min_gap', 60)
            if kind == 'cyclic':
                self.next_cyclic = time.time() + self.cyclic_gap()

    def cyclic_gap(self) -> float:
        """s between two cyclic checks (NETROM-113); 0: as before, min_gap after every automatic check"""
        return float(int(self.cfg.get('cyclic_gap', 0) or 0))

    def _cyclic_ready(self, now: float) -> bool:
        if not self.cyclic_gap():
            return now >= self.next_auto            # former rule (factory value)
        return now >= self.next_cyclic

    def observe(self, dest: str, nbr: str, ok: bool, source: str, detail: str = '', active: bool = False,
                hard: str = ''):
        """hard: reason of a definite failure (HARD_FAIL: 'no_route' NRR answer) -> 'dead' at once."""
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
            state.streak = 0
            if state.state in (OK, PROBATION):
                state.fails.clear()
                return
            if active:
                state.fails.clear()     # an answered check proves the way now: failures before it no longer count
            gap = self.cfg.get('min_gap', 60)
            if not state.oks or now - state.last_ok_count >= gap:
                state.oks += 1
                state.last_ok_count = now
            if state.oks >= self.cfg.get('ok_count', 2):
                if state.state == DEAD:
                    self._release(state, f'{state.oks} ok', 'ok_count', n=state.oks)
                else:
                    self._set(state, OK, f'{state.oks} ok')
            return
        state.oks = 0
        manual = source == 'nrr-manual'
        state.fails.append(_Fail(now, active, manual))
        if active and not manual:
            state.streak += 1
        if state.state == DEAD:
            return
        if state.state == PROBATION:
            self._set_dead(state, f'{source}: failed in probation', backoff=True, why='probation_failed')
            return
        if hard and source == 'nrr-manual' and self.cfg.get('verify', True):
            # a manual 'no route' is only a suspicion: one automatic NRR decides
            if state.state == OK:
                self._set(state, SUSPECT, f"{source}: {hard.replace('_', ' ')}, verification pending")
            self._verify[(dest, nbr)] = now + self.recheck_gap()
            return
        if hard:
            self._set_dead(state, f"{source}: {hard.replace('_', ' ')}", why='hard')
            return
        if state.state == OK:
            self._set(state, SUSPECT, source)
            if self.cfg.get('on_demand') and (dest, nbr) not in self._demand:
                self._demand.append((dest, nbr))
        if state.state == SUSPECT and state.streak >= self.cfg.get('fail_count', 3):
            # R50-RC-1 (KOORDINATION): automatic checks failed in a row count without the window
            self._set_dead(state, f'{state.streak} automatic checks failed in a row', why='fails_row',
                           n=state.streak)
            return
        if state.state == SUSPECT and len(state.fails) >= self.cfg.get('fail_count', 3) \
                and any(act for _t, act in state.fails):
            automatic = any(fail[1] and not getattr(fail, 'manual', False) for fail in state.fails)
            if self.cfg.get('verify', True) and (manual or not automatic):
                # NETROM-113 (KOORDINATION 24.12.): the deciding failure is manual, or no automatic NRR failed:
                # no lock on manual checks alone, one automatic NRR decides (like a manual no route)
                if (dest, nbr) not in self._verify:
                    self._verify[(dest, nbr)] = now + self.recheck_gap()
                    self.db.log_change('check', f'{dest} via {nbr}: {len(state.fails)} fails, '
                                                f'{"last one manual" if manual else "NRR only manual"}, '
                                                f'verification pending')
                return
            self._set_dead(state, f'{len(state.fails)} fails', why='fails_window', n=len(state.fails))

    def _set(self, state: PairState, new: str, reason: str, why: str = '', **args):
        old, state.state = state.state, new
        state.since = time.time()
        if new != SUSPECT:
            state.streak = 0
        key = (state.dest, state.nbr)
        if new != SUSPECT:
            self._verify.pop(key, None)
        if new == OK:
            state.fails.clear()
            state.oks = 0
            state.level = 0 if old == PROBATION else state.level
            if state.factor:
                self.db.penalize_route(state.dest, state.nbr, 1)        # penalty ends
            elif state.blocked and key not in self._manual:
                self.db.unblock_route(state.dest, state.nbr)
            state.blocked = False
            state.factor = 0
        elif new == PROBATION:
            state.fails.clear()
            state.oks = 0
            state.factor = int(self.cfg.get('probation_factor', 4))
            state.step_since = state.since
            self.db.penalize_route(state.dest, state.nbr, state.factor)   # lifts the lock
            state.blocked = False
            reason = f'{reason}, x{state.factor}'
        elif new == DEAD:
            state.probes = 0
            state.factor = 0
            state.lock = self.lock_time(state.level)
            if self.cfg.get('effect'):
                self._apply_block(state.dest, state.nbr)                 # ends a penalty too
                state.blocked = True
            reason = f'{reason}, lock {state.lock / 60:.0f} min'
        self.db.log_change('check', f'{state.dest} via {state.nbr}: {old} -> {new} ({reason})')
        if why or DEAD in (old, new) or PROBATION in (old, new):
            # NETROM-119 lock log: dead / locked, released, probation, suspicion expired
            shown = 'locked' if new == DEAD and state.blocked else new
            lock_log.record(self.db, lock_log.SRC_CHECK, state.dest, state.nbr, old, shown, why or 'other', reason,
                            **args)

    def _set_dead(self, state: PairState, reason: str, backoff: bool = False, why: str = '', **args):
        if backoff and self.cfg.get('backoff', True):
            state.level += 1
        self._set(state, DEAD, reason, why, **args)

    def lock_time(self, level: int) -> float:
        """s of a lock: max_block, doubled per backoff level, at most backoff_max."""
        base = self.cfg.get('max_block', 120) * 60
        if not self.cfg.get('backoff', True) or level <= 0:
            return float(base)
        return float(min(base * 2 ** min(level, 16), max(base, self.cfg.get('backoff_max', 1440) * 60)))

    def has_alternative(self, dest: str, nbr: str) -> bool:
        """Another usable way to dest (not over nbr, not locked or dead)."""
        for peer in self.db.peers:
            if peer.call == nbr or peer.internal:
                continue
            if not self.db.is_alternative(peer.routes.get(dest), peer):   # same rule as the flap damping
                continue
            other = self.pairs.get((dest, peer.call))
            if other is not None and other.state == DEAD:
                continue
            return True
        return False

    def _release(self, state: PairState, reason: str, why: str = '', **args):
        """End of a lock: probation if it acts (effect) and another way exists, else ok."""
        if self.cfg.get('effect') and int(self.cfg.get('probation_factor', 4)) > 1 \
                and self.has_alternative(state.dest, state.nbr):
            self._set(state, PROBATION, reason, why, **args)
        else:
            self._set(state, OK, reason, why, **args)

    def _probe_result(self, dest: str, nbr: str, ok: bool, hard: str, detail: str):
        """Verification NRR shortly before the end of a lock."""
        state = self.pairs.get((dest, nbr))
        if state is None or state.state != DEAD:
            return
        now = time.time()
        self.e.history.count(f"nrr_{'ok' if ok else 'fail'}", nbr)
        state.events.append((now, ok, 'probe', detail))
        state.last_check = state.last = now
        if ok:
            self._release(state, 'probe: ok', 'probe_ok')
        elif hard or state.probes >= 2:
            self._set_dead(state, f"probe: {hard.replace('_', ' ') if hard else 'no answer'}, locked again",
                           backoff=True, why='probe_failed')
        # first timeout: tick() sends the second probe before the lock ends

    # ------------------------------------------------------------------ timers (worker, 1 s)
    def tick(self):
        now = time.time()
        for ring in (self.budget, self.manual_budget):
            while ring and now - ring[0][0] > 3600:
                ring.popleft()
        step = self.cfg.get('probation_step', 10) * 60
        for state in list(self.pairs.values()):
            if state.state == PROBATION:
                if now - state.step_since >= step:
                    factor = state.factor // 2
                    if factor <= 1:
                        self._set(state, OK, 'probation passed', 'probation_passed')
                    else:
                        state.factor, state.step_since = factor, now
                        self.db.penalize_route(state.dest, state.nbr, factor)
                        self.db.log_change('check', f'{state.dest} via {state.nbr}: probation x{factor}')
                continue
            if state.state == SUSPECT:
                self._expire_suspect(state, now)
                continue
            if state.state != DEAD:
                continue
            if now - state.since > (state.lock or self.lock_time(state.level)):
                if self._probe_running(state):
                    continue                                    # wait for the verification answer
                self._release(state, 'lock time over', 'lock_over')
                continue
            if state.blocked:
                reported = self.db.route_blocks.get((state.dest, state.nbr))
                if state.reported == 0 and reported:
                    self._release(state, 'announced again', 'announced')    # withdrawn, then announced again
                    continue
                state.reported = reported
        self._planner(now)

    def _suspect_since(self, state: PairState) -> float:
        """start of the current suspicion window: the last failure, at least the time it became suspect"""
        return max(state.since, state.fails[-1][0] if state.fails else 0.0)

    def _expire_suspect(self, state: PairState, now: float):
        """NETROM-115 (live 2.127.65): a suspect way without a failure within fail_window goes back to ok
        ('suspicion expired'); before, it stayed suspect for ever and was never checked again. A pending
        verification or a running check of this pair waits."""
        window = self.cfg.get('fail_window', 30) * 60
        while state.fails and now - state.fails[0][0] > window:
            state.fails.popleft()
        if state.fails or now - state.since <= window:
            return
        key = (state.dest, state.nbr)
        if key in self._verify or any(i['dest'] == state.dest and i['via'] == state.nbr for i in self.pending.values()):
            return
        self._set(state, OK, f'suspicion expired (no failure in {window // 60:.0f} min)', 'expired',
                  w=round(window / 60))

    def _probe_running(self, state: PairState) -> bool:
        return any(i.get('kind') == 'probe' and i['dest'] == state.dest and i['via'] == state.nbr
                   for i in self.pending.values())

    def used_bytes(self) -> int:
        """bytes of the automatic checks in the last hour (the budget bytes_hour)"""
        return sum(cost for _t, cost in self.budget)

    def manual_bytes(self) -> int:
        """bytes of manual NRR in the last hour: shown apart, they never hold back automatic checks (NETROM-116)"""
        return sum(cost for _t, cost in self.manual_budget)

    def _planner(self, now: float):
        cfg = self.cfg
        if not (cfg.get('on_demand') or cfg.get('cyclic') or cfg.get('verify', True)):
            self.pause = 'off'
            return
        if self._auto_open():
            self.pause = 'running'      # one automatic check at a time; manual ones never hold it (R50-RC-2)
            return
        gap_ok = now >= self.next_auto              # min_gap: on demand, verification, probe
        cyclic_ok = bool(cfg.get('cyclic')) and self._cyclic_ready(now)
        if not gap_ok and not cyclic_ok:
            self.pause = 'gap'
            return
        kind = ''
        candidate = self._verify_candidate(now) if gap_ok and cfg.get('verify', True) else None
        if candidate is not None:
            dest, peer, hops, kind = candidate
            candidate = dest, peer, hops
        elif gap_ok and (cfg.get('on_demand') or cfg.get('cyclic')):
            candidate = self._demand_candidate(now)
        if candidate is None and cyclic_ok:
            candidate = self._cyclic_candidate(now)
            kind = 'cyclic' if candidate is not None else ''
        if candidate is None:
            # 'gap' while a gap still holds a check back (min_gap, or the own gap of the cyclic check)
            self.pause = 'gap' if not gap_ok or (cfg.get('cyclic') and not cyclic_ok) else 'idle'
            return
        dest, peer, hops = candidate
        if self.used_bytes() + nrr_cost(hops) > cfg.get('bytes_hour', 4000):
            self.pause = 'budget'
            return
        reason = self._busy(peer)
        if reason:
            self.pause = reason
            return
        if self._manual_open(dest, peer.call):
            self.pause = 'running'      # R50-RC-2: a manual trace of the same pair is open, the automatic waits
            return
        self._next_kind = kind
        uid, err = self.e.nrr.request(dest, 'AUTO', via=peer.call, probe=kind == 'probe')   # -> on_request()
        self._next_kind = ''
        if uid:
            self.pause = ''
        else:
            self.pause = 'error'
            self.next_auto = now + cfg.get('min_gap', 60)
            if kind == 'cyclic':
                self.next_cyclic = now + (self.cyclic_gap() or cfg.get('min_gap', 60))

    def _auto_open(self) -> bool:
        if any(info.get('auto') for info in self.pending.values()):
            return True
        return any(isinstance(req, dict) and req.get('requester') == 'AUTO' for req in self.e.nrr.pending.values())

    def _manual_open(self, dest: str, via: str) -> bool:
        return any(not info.get('auto') and info.get('dest') == dest and info.get('via') == via
                   for info in self.pending.values())

    def _busy(self, peer) -> str:
        """Pause reasons for an automatic check over this first hop: link down, TX queue congested, a circuit
        over it with a backlog (choke / busy)."""
        if not peer.is_up:
            return 'link_down'      # a check never sets up a link (N- on demand)
        if self.e.l3.congested(peer, 0):
            return 'tx_queue'
        for cir in self.e.l4.active():
            # NETROM-117 (live 2.127.65): only a circuit with a backlog (choke / busy) holds the check back; an
            # open circuit alone does not (on a busy node a main neighbour almost always carries one)
            if not (getattr(cir, 'busy', False) or getattr(cir, 'peer_busy', False)):
                continue
            _n, best, _q = self.db.iscall(cir.l3node, DG)
            if best is peer:
                return 'choke'
        return ''

    def _allowed_peer(self, peer) -> bool:
        links = self.cfg.get('links') or []
        return not links or peer.call in links

    def _due(self, dest: str, nbr: str, now: float, interval: float = 0.0) -> bool:
        state = self.pairs.get((dest, nbr))
        interval = interval or self.cfg.get('per_dest', 6) * 3600
        return state is None or now - state.last_check >= interval

    def recheck_gap(self) -> float:
        """s between on-demand checks of a suspect pair: recheck_min if set, else automatic so that
        fail_count checks fit into fail_window; never below min_gap."""
        min_gap = float(self.cfg.get('min_gap', 60))
        fixed = int(self.cfg.get('recheck_min', 0) or 0)
        if fixed > 0:
            return max(min_gap, fixed * 60.0)
        window = self.cfg.get('fail_window', 30) * 60
        return max(min_gap, window / max(1, int(self.cfg.get('fail_count', 3))))

    def probe_lead(self) -> float:
        """s before the end of a lock when its verification NRR goes out (answer + one retry)."""
        return 2 * float(self.cfg.get('timeout', 120)) + 60.0

    def _verify_candidate(self, now: float):
        """(dest, peer, hops, kind): 'verify' = recheck of a manual 'no route',
        'probe' = check over a locked neighbour shortly before the lock ends."""
        for key, due in list(self._verify.items()):
            state = self.pairs.get(key)
            if state is None or state.state != SUSPECT:
                del self._verify[key]
                continue
            if now < due:
                continue
            peer, _err = self.e.nrr.first_hop(*key)
            if peer is None:
                del self._verify[key]           # neighbour gone / no longer reports it: no check
                continue
            entry = peer.routes.get(key[0])
            return key[0], peer, (entry.lt if entry is not None else 1) or 1, 'verify'
        lead = self.probe_lead()
        for key, state in self.pairs.items():
            if state.state != DEAD or not state.blocked or key in self._manual or state.probes >= 2:
                continue
            if (state.since + (state.lock or self.lock_time(state.level))) - now > lead:
                continue
            if self._probe_running(state):
                continue
            peer, _err = self.e.nrr.first_hop(*key, probe=True)
            if peer is None:
                continue                         # no probe possible: released when the lock ends
            entry = peer.routes.get(key[0])
            return key[0], peer, (entry.lt if entry is not None else 1) or 1, 'probe'
        return None

    def _demand_candidate(self, now: float):
        # 1. on demand: suspect pairs, the suspect way again (recheck_gap), then the alternatives
        window = self.cfg.get('fail_window', 30) * 60
        recheck = self.recheck_gap()
        for key in list(self._demand):
            state = self.pairs.get(key)
            if state is None or state.state != SUSPECT or now - self._suspect_since(state) > window:
                self._demand.remove(key)     # NETROM-115: window from the last failure; the pair expires in tick()
                continue
            dest, nbr = key
            ways = self._ways(dest, with_alternatives=self.cfg.get('alternatives', True), first=nbr)
            for peer, hops in ways:
                gap = recheck if peer.call == nbr else 0.0
                if self._due(dest, peer.call, now, gap) and self._allowed_peer(peer):
                    return dest, peer, hops
        return None

    def _cyclic_candidate(self, now: float):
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

    LOCKLOG_SNAP = 200      # NETROM-119: newest lock log entries in the snapshot (GUI)

    def _locklog(self) -> list:
        ring = getattr(self.db, 'lock_log', None)
        return ring.entries(self.LOCKLOG_SNAP) if ring is not None else []

    def hints(self) -> dict:
        # PRIO 131 (x50: 7500 nodes x 1100 links, 2.5 s under db.lock): one walk over the routes - a destination
        # whose routes with a quality are all LEARN, as before; O(routes) instead of O(nodes x links)
        all_learn = {}
        for p in self.db.peers:
            for call, entry in p.routes.items():
                if entry.quality:
                    all_learn[call] = all_learn.get(call, True) and entry.quality == LEARN
        learn_only = [call for call in self.db.nodes if all_learn.get(call)]
        return dict(learn_only=sorted(learn_only), unstable=self._unstable(), recheck_window=self.recheck_window())

    def recheck_window(self) -> dict:
        """R50-RC-1: the (fail_count - 1) rechecks do not fit into fail_window -> {'need': s, 'window': s}, else {}.
        Not an error: automatic failures in a row still count without the window, only scattered ones do not."""
        need = self.recheck_gap() * max(0, int(self.cfg.get('fail_count', 3)) - 1)
        window = self.cfg.get('fail_window', 30) * 60
        return dict(need=need, window=window) if need > window else {}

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
        next_cyclic = self.next_cyclic if self.cyclic_gap() else self.next_auto
        return dict(
            cfg=dict(self.cfg), pause=self.pause, used=self.used_bytes(), budget=self.cfg.get('bytes_hour', 0),
            used_manual=self.manual_bytes(),
            next_auto=self.next_auto if self.next_auto > now else 0.0, sent=dict(self.sent),
            next_cyclic=next_cyclic if self.cfg.get('cyclic') and next_cyclic > now else 0.0,   # NETROM-113
            pending=len(self.pending), manual=sorted(list(p) for p in self._manual),
            pairs=[dict(s.snapshot(), step_until=(s.step_since + 60 * self.cfg.get('probation_step', 10))
                        if s.state == PROBATION else 0.0)
                   for s in self.pairs.values() if s.state != OK or s.events],
            verify=[dict(dest=d, nbr=n, due=t) for (d, n), t in self._verify.items()],
            segments=self.segments(), hints=self.hints(), recheck_gap=self.recheck_gap(),
            locklog=self._locklog(),
        )

    def counts(self) -> dict:
        result = {OK: 0, SUSPECT: 0, DEAD: 0, PROBATION: 0}
        for state in self.pairs.values():
            result[state.state] += 1
        result['manual'] = len(self._manual)
        return result
