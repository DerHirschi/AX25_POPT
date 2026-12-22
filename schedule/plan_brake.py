"""
Send brake for remote triggers of the planner (PRIO 69, security MUSS of CLI SCHED T, R42).

A remote 'run now' (by 'cli:<CALL>', 'prp:<CALL>', 'mqtt:<name>', or a rule with an outside origin) sends on air.
Before, the planner was built without a brake: SCHED T could send a beacon as often as the user typed it.
The planner now always has one (fail closed: no brake given = this one), and it counts in the trigger itself,
not only in check_remote_trigger (that one only looks).

Limits (constants on purpose, a setting only on request):
  MIN_GAP_S      one remote trigger per entry within 10 min
  PER_CALLER_H   6 remote triggers per hour per caller (the call without SSID: 'cli:MD1XXX-2' = 'MD1XXX')
  GLOBAL_H       12 remote triggers per hour for the whole station
Local triggers (GUI, rules with a local origin) do not count and are not braked.

    brake = RemoteBrake(clock)
    brake.peek(eid, by)  -> (ok, reason, retry_in_s)     reads only
    brake.take(eid, by)  -> (ok, reason, retry_in_s)     counts on ok
reason on a refusal: 'send_brake: <rule>' (plan_view shows the code 'send_brake' with a text).
"""
import collections
import threading
import time
from typing import Callable, Optional, Tuple

MIN_GAP_S = 600.0
PER_CALLER_H = 6
GLOBAL_H = 12
REASON_SEND_BRAKE = 'send_brake'
_HOUR = 3600.0


def caller_of(by: str) -> str:
    """ 'cli:md1xxx-2' -> 'MD1XXX'; 'mqtt:home' -> 'MQTT:HOME' (no call: the whole name) """
    by = str(by or '').strip()
    kind, _sep, who = by.partition(':')
    who = who or kind
    if kind.lower() in ('cli', 'prp'):
        who = who.split('-')[0]
        return who.upper()
    return f'{kind}:{who}'.upper()


class RemoteBrake:

    def __init__(self, clock: Callable[[], float] = time.time, min_gap_s: float = MIN_GAP_S,
                 per_caller_h: int = PER_CALLER_H, global_h: int = GLOBAL_H):
        self._clock = clock
        self.min_gap_s = float(min_gap_s)
        self.per_caller_h = int(per_caller_h)
        self.global_h = int(global_h)
        self._lock = threading.Lock()
        self._last = {}                                         # eid -> time of the last remote trigger
        self._callers = collections.defaultdict(collections.deque)
        self._global = collections.deque()
        self.denied = 0

    @staticmethod
    def _trim(dq, now):
        while dq and dq[0] <= now - _HOUR:
            dq.popleft()

    def _check(self, eid, by, now) -> Tuple[bool, str, Optional[float]]:
        last = self._last.get(eid)
        if last is not None and now - last < self.min_gap_s:
            return False, f'{REASON_SEND_BRAKE}: 1 per {int(self.min_gap_s // 60)} min for this entry', \
                self.min_gap_s - (now - last)
        caller = caller_of(by)
        calls = self._callers.get(caller, ())
        if calls:
            self._trim(calls, now)
            if not calls:
                del self._callers[caller]                     # no empty deque per caller ever seen (NIT)
        if len(calls) >= self.per_caller_h:
            return False, f'{REASON_SEND_BRAKE}: {self.per_caller_h}/h for this caller', calls[0] + _HOUR - now
        self._trim(self._global, now)
        if len(self._global) >= self.global_h:
            return False, f'{REASON_SEND_BRAKE}: {self.global_h}/h for the station', \
                self._global[0] + _HOUR - now
        return True, '', None

    def peek(self, eid: str, by: str):
        with self._lock:
            return self._check(eid, by, self._clock())

    def take(self, eid: str, by: str):
        now = self._clock()
        with self._lock:
            ok, reason, retry = self._check(eid, by, now)
            if not ok:
                self.denied += 1
                return ok, reason, retry
            self._last[eid] = now
            self._callers[caller_of(by)].append(now)
            self._global.append(now)
            return True, '', None


class _CallableBrake:
    """ an old-style remote_brake(eid, by) -> (ok, reason, retry) (tests, PRIO 69 sketch): asked for peek and take """

    def __init__(self, fnc):
        self._fnc = fnc
        self.denied = 0

    def peek(self, eid, by):
        return tuple(self._fnc(eid, by))

    def take(self, eid, by):
        res = tuple(self._fnc(eid, by))
        if not res[0]:
            self.denied += 1
        return res


def make_brake(remote_brake, clock):
    """ the planner's brake: None -> RemoteBrake (fail closed), an object with peek/take as it is, a callable
    wrapped """
    if remote_brake is None:
        return RemoteBrake(clock)
    if hasattr(remote_brake, 'peek') and hasattr(remote_brake, 'take'):
        return remote_brake
    if callable(remote_brake):
        return _CallableBrake(remote_brake)
    raise TypeError(f'remote_brake: {remote_brake!r}')
