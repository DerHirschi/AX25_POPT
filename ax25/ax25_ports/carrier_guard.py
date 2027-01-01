"""
Carrier protection (R83 N3, DEV-Direwolf; spec doc/protokolle/TX_SPERRE_DAUERTRAEGER.md part 2): a port whose PTT
stays on longer than parm_carrier_max_s seconds in one go is stopped - PoPT stops delivering, then the device is
made to let the PTT go (port part: carrier_port.CarrierPortMixin). Pure: no I/O, no thread, the clock is handed
in (time.monotonic in the port). The port thread calls ptt()/stuck() with what its source heard and round()
once per port loop round: a hanging PTT tells nothing by itself, the round has to look.

Stages (the port runs them, this module says when):
    'trip'      PTT on longer than max_s: stage 1 - drop the port's waiting frames, release a PTT output of
                PoPT's own (PTT_OUTPUTS), deliver nothing for PAUSE_S
    'stage2'    no PTT off within CHECK_S after stage 1: the device has to let go (restart of PoPT's own Dire Wolf,
                6PACK silence and resync; a KISS TNC cannot: 'cannot')
    'released'  PTT off came (the counter-check), with the stage it came after
    'failed'    no PTT off within CHECK_S after stage 2 either (ERROR, audit)
    'locked'    the TRIPS_LOCK-th trip within TRIPS_WINDOW_S: the port sends nothing until the sysop releases it

The fixed values below are constants for now (KOORDINATION, R83): handbook doc/anleitungen/direwolf_dauertraeger.md and the
spec name them. Python >= 3.8, no Tk.
"""
import threading
from typing import Callable, Dict, List, Optional, Tuple

# factory value of parm_carrier_max_s (also for old configs without the key), range besides 0 (= off): one source
from ax25.ax25_ports.port_limits import CARRIER_MAX_RANGE, CARRIER_MAX_S  # noqa: F401  (named here for the port)

CHECK_S = 2.0                   # the counter-check: PTT off has to come within this after a stage
PAUSE_S = 60.0                  # the port delivers nothing for this long after a trip
TRIPS_LOCK = 3                  # this many trips ...
TRIPS_WINDOW_S = 600.0          # ... within this lock the port until the sysop releases it

ST_OFF = 'off'                  # parm_carrier_max_s 0
ST_NO_SOURCE = 'no_source'      # nothing tells the PTT of this port: no protection (WARNING at the start)
ST_OK = 'ok'
ST_CHECK = 'check'              # stage 1 or 2 ran, waiting for PTT off
ST_PAUSE = 'pause'
ST_LOCKED = 'locked'
STATES = (ST_OFF, ST_NO_SOURCE, ST_OK, ST_CHECK, ST_PAUSE, ST_LOCKED)


def carrier_max_s(port_cfg) -> int:
    """ the port's limit in seconds: 0 = off; a missing key gives CARRIER_MAX_S, a value out of range the next
        limit (the settings and the schema keep them out; a hand edited config must not switch it off) """
    cfg = port_cfg if isinstance(port_cfg, dict) else {}
    value = cfg.get('parm_carrier_max_s', CARRIER_MAX_S)
    if isinstance(value, bool):
        return CARRIER_MAX_S
    try:
        value = int(value)
    except (TypeError, ValueError):
        return CARRIER_MAX_S
    if value <= 0:
        return 0
    return max(CARRIER_MAX_RANGE[0], min(value, CARRIER_MAX_RANGE[1]))


class CarrierGuard:
    """ one port. Thread safe (one lock): the port thread feeds it and runs round(), the facade reads state()
        and calls release() """

    def __init__(self, max_s: int, clock: Callable[[], float], has_source: bool = True):
        self._clock = clock
        self._lock = threading.Lock()
        self.max_s = int(max_s)
        self.has_source = bool(has_source)
        self._ptt_since: Optional[float] = None     # PTT on since (clock), None = off or not known
        self._state = ST_OK
        self._stage = 0                 # 1 or 2 while ST_CHECK
        self._check_until = 0.0
        self._pause_until = 0.0
        self._trips: List[float] = []
        self.last: Optional[dict] = None    # the last trip: {'t', 'held_s', 'stages', 'result'}
        self.source = ''                # set by the port: 'dw' | 'gpio' | '6pack' | ''
        self.dropped = 0                # frames the port dropped since the last trip
        self.stats = dict(trips=0, released=0, failed=0, locked=0)

    # ------------------------------------------------------------------ input
    def ptt(self, on: bool, t: Optional[float] = None):
        """ the source heard PTT on or off (t: when, the guard's clock); a repeated on keeps its start """
        t = self._clock() if t is None else float(t)
        with self._lock:
            if on:
                if self._ptt_since is None:
                    self._ptt_since = t
            else:
                self._ptt_since = None

    def stuck(self, held_s: float, t: Optional[float] = None) -> bool:
        """ a source that finds a hanging PTT itself (6PACK: no TX counter back for max_s, TX_STUCK_S): trip now.
            False when the guard is off, already tripped or the port is locked """
        t = self._clock() if t is None else float(t)
        with self._lock:
            if not self._watching():
                return False
            self._ptt_since = t - max(float(held_s), float(self.max_s)) - 0.001
            return True

    def set_max(self, max_s: int):
        with self._lock:
            self.max_s = int(max_s)

    # ------------------------------------------------------------------ the round
    def _watching(self) -> bool:
        return self.max_s > 0 and self.has_source and self._state in (ST_OK, ST_PAUSE)

    def round(self, now: Optional[float] = None) -> List[Tuple[str, dict]]:
        """ what the port has to do now: [(action, detail)], [] mostly. Port thread """
        now = self._clock() if now is None else float(now)
        out = []
        with self._lock:
            if self._state == ST_CHECK:
                if self._ptt_since is None:
                    out.append(('released', {'stage': self._stage}))
                    self.stats['released'] += 1
                    self._end_check(now, 'released', out)
                elif now >= self._check_until:
                    if self._stage == 1:
                        self._stage = 2
                        self._check_until = now + CHECK_S
                        self.last['stages'] = 2
                        out.append(('stage2', {}))
                    else:
                        out.append(('failed', {}))
                        self.stats['failed'] += 1
                        self._ptt_since = None      # not watched again before the pause: one ERROR, no loop
                        self._end_check(now, 'failed', out)
                return out
            if self._state == ST_PAUSE and now >= self._pause_until:
                self._state = ST_OK
            if not self._watching() or self._ptt_since is None:
                return out
            held = now - self._ptt_since
            if held <= self.max_s:
                return out
            self._trips = [t for t in self._trips if now - t < TRIPS_WINDOW_S] + [now]
            self.stats['trips'] += 1
            self._state, self._stage, self._check_until = ST_CHECK, 1, now + CHECK_S
            self._pause_until = now + PAUSE_S
            self.last = {'t': now, 'held_s': round(held, 1), 'stages': 1, 'result': ''}
            out.append(('trip', {'held_s': round(held, 1), 'n': len(self._trips)}))
        return out

    def _end_check(self, now, result, out):
        self.last['result'] = result
        self._stage = 0
        if len(self._trips) >= TRIPS_LOCK:
            self._state = ST_LOCKED
            self.stats['locked'] += 1
            out.append(('locked', {'n': len(self._trips)}))
        else:
            self._state = ST_PAUSE
            self._pause_until = max(self._pause_until, now)

    # ------------------------------------------------------------------ the port asks
    def may_send(self, now: Optional[float] = None) -> bool:
        """ False while a trip is being handled, in the pause and while locked """
        now = self._clock() if now is None else float(now)
        with self._lock:
            if self._state in (ST_CHECK, ST_LOCKED):
                return False
            return not (self._state == ST_PAUSE and now < self._pause_until)

    def release(self) -> bool:
        """ the sysop releases a locked port (command ext.carrier_release): True if it was locked """
        with self._lock:
            if self._state != ST_LOCKED:
                return False
            self._state = ST_OK
            self._trips = []
            self._ptt_since = None
            return True

    def state(self, now: Optional[float] = None) -> dict:
        """ {'state', 'max_s', 'source', 'dropped', 'trips' (in the window), 'pause_s' (left), 'ptt_s' (on for),
            'last'} - plain data """
        now = self._clock() if now is None else float(now)
        with self._lock:
            if self.max_s <= 0:
                state = ST_OFF
            elif not self.has_source:
                state = ST_NO_SOURCE
            elif self._state == ST_PAUSE and now >= self._pause_until:
                state = ST_OK
            else:
                state = self._state
            return dict(state=state, max_s=self.max_s, source=self.source, dropped=self.dropped,
                        trips=len([t for t in self._trips if now - t < TRIPS_WINDOW_S]),
                        pause_s=round(max(0.0, self._pause_until - now), 1) if state == ST_PAUSE else 0.0,
                        ptt_s=None if self._ptt_since is None else round(now - self._ptt_since, 1),
                        last=None if self.last is None else dict(self.last, age_s=round(now - self.last['t'], 1)))


# ---------------------------------------------------------------------- registry (facade, PTT outputs)
_LOCK = threading.Lock()
GUARDS: Dict[int, CarrierGuard] = {}                # port id -> guard of the running port
PTT_OUTPUTS: Dict[int, Callable[[], None]] = {}      # port id -> fn that lets a PTT output of PoPT go


def register(port_id: int, guard: Optional[CarrierGuard]):
    with _LOCK:
        if guard is None:
            GUARDS.pop(int(port_id), None)
        else:
            GUARDS[int(port_id)] = guard


def guard_of(port_id) -> Optional[CarrierGuard]:
    with _LOCK:
        return GUARDS.get(int(port_id))


def guards() -> Dict[int, CarrierGuard]:
    with _LOCK:
        return dict(GUARDS)


def register_ptt_output(port_id: int, release: Optional[Callable[[], None]]):
    """ a PTT output PoPT drives itself for this port (none in R83: Dire Wolf keys its own PTT GPIO) registers the
        function that lets it go; stage 1 calls it. None removes it """
    with _LOCK:
        if release is None:
            PTT_OUTPUTS.pop(int(port_id), None)
        else:
            PTT_OUTPUTS[int(port_id)] = release


def ptt_output_of(port_id) -> Optional[Callable[[], None]]:
    with _LOCK:
        return PTT_OUTPUTS.get(int(port_id))
