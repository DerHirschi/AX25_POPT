"""
P182 layer A (KOORDINATION>DIREWOLF-58/59/60, sketch DEV-Direwolf/planung/SKIZZE_GPIO_STATUS_TXSPERRE.md 2.2-2.5,
7.3): the TX lock between Dire Wolf ports - in software, before PoPT hands a frame to Dire Wolf.

A rule names ports that must not transmit while another of them is busy:
    {'ports': [a, b, ...], 'events': 'tx' | 'rx' | 'both', 'direction': 'mutual' | 'one_way',
     'hold_ms': 300, 'max_ms': 60000, 'on': True}
    tx    the other port transmits (its PTT, or its claim before the PTT line came)
    rx    the other port receives (its DCD: Dire Wolf's line or PoPT's GPIO input)
    one_way   only ports[0] locks the others; it is never locked itself (fixed right of way)
    hold_ms   the lock stays this long after the event ended
    max_ms    an event longer than this: 'rx' is ignored until it drops once (a stuck squelch never blocks for
              good); 'tx' stays locked with a warning (stuck) - a carrier that long is the job of the carrier
              protection (sketch 7.2), lifting the lock would mean two transmitters at once (7.3)
Factory: no rule - claim() is True at once, no lock taken.

Use: the port asks claim(port, airtime_s) right before it hands a frame to Dire Wolf; False keeps the frame in
PoPT (the port asks again next round; T1 is held by is_frame_pending). The sources tell note(port, 'tx'|'rx', on).
claim() hands the channel to one claimant at a time under one lock; a port that was refused comes first when
the channel is free (no port locks another out for good). A claim counts as 'tx' of that port until its PTT-off
or its air time plus GUARD_S. Unknown state (note(..., None)): busy, for at most max_ms. A port that is gone
(gone(port): stopped, its Dire Wolf down): it cannot transmit, nothing locks through it (fail open).
Pure: no I/O, the clock injected. Python >= 3.8.

The one lock of PoPT: ACTIVE (install(rules)); None without a switched-on rule (factory) - the TX path of the
ports then reads that one name and asks nothing (no lock, no queue). The port part: ax25Port._radio_out (asks
claim, port group first), _txlock_hold (the frames held back, per sending port, drained by its own loop),
is_frame_pending (T1 waits while a frame is held). The key is the sending PoPT port's id, not (device,
tnc_channel): one PoPT port is one radio channel and the rules name ports; a multi channel slave asks with its own
id, not its master's, and goes out through its master's tx_out on its channel (DIREWOLF>CORE-17, CORE>DIREWOLF-16).
"""
import threading
import time
from typing import Callable, Dict, Iterable, List, Optional, Tuple

EVENTS = ('tx', 'rx', 'both')
DIRECTIONS = ('mutual', 'one_way')
HOLD_MS = 300
MAX_MS = 60000
HOLD_MS_MAX = 10000
MAX_MS_RANGE = (1000, 600000)
GUARD_S = 0.5               # a claim covers its air time plus this (TXDELAY, persistence wait of Dire Wolf)
WAIT_FRESH_S = 2.0          # a refused port keeps its turn while it asks again within this
RULES_MAX = 16
PORTS_PER_RULE_MAX = 8


def new_rule(**kw) -> dict:
    rule = dict(ports=[], events='tx', direction='mutual', hold_ms=HOLD_MS, max_ms=MAX_MS, on=True)
    rule.update(kw)
    return rule


def _is_int(v) -> bool:
    return isinstance(v, int) and not isinstance(v, bool)


def check_rules(rules, port_ids: Optional[Iterable] = None) -> List[str]:
    """ errors of the rules ([] = ok); port_ids: the ports there are (None: not checked) """
    errors = []
    if not isinstance(rules, list):
        return ['txlock.rules: a list']
    if len(rules) > RULES_MAX:
        errors.append(f'txlock.rules: at most {RULES_MAX}')
    known = set(port_ids) if port_ids is not None else None
    for i, rule in enumerate(rules[:RULES_MAX]):
        tag = f'txlock.rules[{i}]'
        if not isinstance(rule, dict):
            errors.append(f'{tag}: a mapping')
            continue
        ports = rule.get('ports')
        if not isinstance(ports, list) or not all(_is_int(p) for p in ports) or len(set(ports)) != len(ports):
            errors.append(f'{tag}.ports: a list of different port numbers')
        elif not 2 <= len(ports) <= PORTS_PER_RULE_MAX:
            errors.append(f'{tag}.ports: 2-{PORTS_PER_RULE_MAX} ports')
        elif known is not None and set(ports) - known:
            errors.append(f'{tag}.ports: no such port {sorted(set(ports) - known)}')
        if rule.get('events', 'tx') not in EVENTS:
            errors.append(f"{tag}.events: {', '.join(EVENTS)}")
        if rule.get('direction', 'mutual') not in DIRECTIONS:
            errors.append(f"{tag}.direction: {', '.join(DIRECTIONS)}")
        hold = rule.get('hold_ms', HOLD_MS)
        if not _is_int(hold) or not 0 <= hold <= HOLD_MS_MAX:
            errors.append(f'{tag}.hold_ms: 0-{HOLD_MS_MAX}')
        mx = rule.get('max_ms', MAX_MS)
        if not _is_int(mx) or not MAX_MS_RANGE[0] <= mx <= MAX_MS_RANGE[1]:
            errors.append(f'{tag}.max_ms: {MAX_MS_RANGE[0]}-{MAX_MS_RANGE[1]}')
        if not isinstance(rule.get('on', True), bool):
            errors.append(f'{tag}.on: true or false')
    return errors


class _Event:
    __slots__ = ('on', 'since', 'off_at')

    def __init__(self):
        self.on = False             # True, False or None (not known)
        self.since = None           # when the current state began
        self.off_at = None          # when it last went off (hold)


class TxLock:
    def __init__(self, rules=None, clock: Callable[[], float] = time.monotonic):
        self._clock = clock
        self._lock = threading.Lock()
        self._rules: List[dict] = []
        self._ev: Dict[Tuple[int, str], _Event] = {}
        self._claim: Dict[int, float] = {}          # port -> claim ends (monotonic)
        self._waiting: Dict[int, Tuple[float, float]] = {}  # port -> (first refused, last asked)
        self._gone = set()
        self.stats = dict(claims=0, refused=0, stuck=0)
        self.set_rules(rules or [])

    # ---------------------------------------------------------------- config
    def set_rules(self, rules) -> List[str]:
        """ the checked rules (only switched-on ones are kept); returns the errors, an erroneous set is not
            taken (the old rules stay) """
        errors = check_rules(rules)
        if errors:
            return errors
        keep = []
        for r in rules:
            if r.get('on', True):
                rule = new_rule()
                rule.update(r)
                rule['ports'] = list(r['ports'])
                keep.append(rule)
        with self._lock:
            self._rules = keep
            self._waiting.clear()
            self._claim.clear()                 # a rule change releases the open claims (DIREWOLF>CORE-17 c)
        return []

    @property
    def active(self) -> bool:
        return bool(self._rules)

    # ---------------------------------------------------------------- sources
    def note(self, port: int, kind: str, on: Optional[bool], t: Optional[float] = None):
        """ PTT ('tx') or DCD ('rx') of a port: True, False or None (not known); from the reader threads """
        if kind not in ('tx', 'rx'):
            return
        t = self._clock() if t is None else t
        with self._lock:
            self._gone.discard(port)
            ev = self._ev.setdefault((port, kind), _Event())
            if ev.on is not on or ev.since is None:
                if ev.on and not on:
                    ev.off_at = t
                ev.on, ev.since = on, t
            if kind == 'tx' and on is False:
                self._claim.pop(port, None)         # its transmission ended: the claim is done

    def gone(self, port: int):
        """ the port stopped or its Dire Wolf is down: it cannot transmit, nothing locks through it """
        with self._lock:
            self._gone.add(port)
            self._claim.pop(port, None)
            self._waiting.pop(port, None)
            for kind in ('tx', 'rx'):
                self._ev.pop((port, kind), None)

    def release(self, port: int):
        """ the port restarts its device: its open claim and its turn go (its events stay: its Dire Wolf may
            still be on air) """
        with self._lock:
            self._claim.pop(port, None)
            self._waiting.pop(port, None)

    # ---------------------------------------------------------------- the lock
    def _busy(self, other: int, rule: dict, now: float) -> Optional[Tuple[str, float, bool]]:
        """ (event, since, stuck) if other is busy for rule, else None; lock held """
        if other in self._gone:
            return None
        hold = rule['hold_ms'] / 1000.0
        mx = rule['max_ms'] / 1000.0
        kinds = ('tx', 'rx') if rule['events'] == 'both' else (rule['events'],)
        for kind in kinds:
            if kind == 'tx':
                end = self._claim.get(other)
                if end is not None and now < end:
                    return 'tx', end, False
            ev = self._ev.get((other, kind))
            if ev is None:
                continue
            if ev.on is None or ev.on:
                long = ev.since is not None and now - ev.since > mx
                if long and (kind == 'rx' or ev.on is None):
                    continue                        # stuck squelch / unknown: never blocks for good
                return kind, ev.since, long
            if ev.off_at is not None and now - ev.off_at < hold:
                return kind, ev.off_at, False
        return None

    def _blockers(self, port: int, now: float) -> List[Tuple[int, str, float, bool]]:
        out = []
        for rule in self._rules:
            ports = rule['ports']
            if port not in ports:
                continue
            others = ports[:1] if rule['direction'] == 'one_way' else ports
            if rule['direction'] == 'one_way' and port == ports[0]:
                continue
            for other in others:
                if other == port:
                    continue
                busy = self._busy(other, rule, now)
                if busy is not None:
                    out.append((other,) + busy)
        return out

    def _turn_of_other(self, port: int, now: float) -> bool:
        """ another port of a common rule was refused earlier and still asks: it comes first """
        mine = self._waiting.get(port)
        for rule in self._rules:
            if port not in rule['ports']:
                continue
            for other in rule['ports']:
                w = self._waiting.get(other)
                if other == port or w is None or now - w[1] > WAIT_FRESH_S:
                    continue
                if rule['direction'] == 'one_way' and port == rule['ports'][0]:
                    continue                        # right of way: the first port never waits for the others
                if mine is None or w[0] < mine[0]:
                    return True
        return False

    def claim(self, port: int, airtime_s: float = 0.0, now: Optional[float] = None) -> bool:
        """ may port hand a frame to Dire Wolf now? True: the channel is its for airtime_s + GUARD_S (or until
            its PTT-off); False: keep the frame, ask again """
        if not self._rules:
            return True
        now = self._clock() if now is None else now
        with self._lock:
            if not any(port in r['ports'] for r in self._rules):
                return True
            blocked = self._blockers(port, now)
            if any(b[3] for b in blocked):
                self.stats['stuck'] += 1
            if blocked or self._turn_of_other(port, now):
                first = self._waiting.get(port, (now, now))[0]
                self._waiting[port] = (first, now)
                self.stats['refused'] += 1
                return False
            self._waiting.pop(port, None)
            end = now + max(0.0, float(airtime_s or 0.0)) + GUARD_S
            self._claim[port] = max(self._claim.get(port, 0.0), end)
            self.stats['claims'] += 1
            return True

    def state(self, port: int, now: Optional[float] = None) -> dict:
        """ for the status row: {'rules': n, 'locked': bool, 'by': [(port, event, since_s, stuck)], 'waiting'} """
        now = self._clock() if now is None else now
        with self._lock:
            rules = sum(1 for r in self._rules if port in r['ports'])
            blocked = self._blockers(port, now) if rules else []
            return {'rules': rules, 'locked': bool(blocked),
                    'by': [(o, e, round(max(0.0, now - s), 1) if s <= now else 0.0, st) for o, e, s, st in blocked],
                    'waiting': port in self._waiting}


# ---------------------------------------------------------------------------- the one lock of PoPT
ACTIVE: Optional[TxLock] = None         # None: no switched-on rule (factory) - the ports ask nothing
_install_lock = threading.Lock()


def install(rules, clock: Callable[[], float] = time.monotonic) -> List[str]:
    """ the rules of PoPT (core setup, a settings change); [] or only switched-off rules: ACTIVE None. Returns
        the errors; an erroneous set is not taken (the old one stays). A change releases the open claims """
    global ACTIVE
    rules = rules or []
    errors = check_rules(rules)
    if errors:
        return errors
    with _install_lock:
        if not any(isinstance(r, dict) and r.get('on', True) for r in rules):
            ACTIVE = None
            return []
        lock = ACTIVE if ACTIVE is not None else TxLock(clock=clock)
        lock.set_rules(rules)
        ACTIVE = lock
    return []


def note(port: int, kind: str, on: Optional[bool], t: Optional[float] = None):
    """ a source (the PTT / DCD lines of Dire Wolf, tx_confirm_port): nothing without ACTIVE """
    lock = ACTIVE
    if lock is not None:
        lock.note(port, kind, on, t)
