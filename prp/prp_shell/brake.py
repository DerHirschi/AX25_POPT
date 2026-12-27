"""
PRIO 104 K5: the brake of the console (spec prp.md D.8, SECURITY>PRP-64 SOLL 2, -65 KANN 1). Tk-free, in memory.

Only refused 'open' requests count (checks 5-8 of D.5: no admin right, no key or wrong tag, call not released);
wrong tags inside a session that was open never count - a listener can end a session, not lock the admin out.
- per base call: CALL_MAX refusals within CALL_WINDOW_S block the call for BLOCK_S; each refusal while blocked
  doubles the time, up to BLOCK_MAX_S.
- globally: more than GLOBAL_MAX refusals within GLOBAL_WINDOW_S pause every 'open' for GLOBAL_PAUSE_S.
- lift(call) only locally (the button in the PRP settings), or the time runs out.
One object per PoPT (get_brake); a restart starts empty (the security system keeps its own count for IPs).
"""
import collections
import threading
import time

CALL_MAX, CALL_WINDOW_S = 3, 600.0
BLOCK_S, BLOCK_MAX_S = 1800.0, 86400.0
GLOBAL_MAX, GLOBAL_WINDOW_S, GLOBAL_PAUSE_S = 10, 3600.0, 900.0
CALLS_MAX = 512             # tracked base calls at most (oldest dropped): a flood of forged calls stays small


def base_call(call) -> str:
    return str(call or '').split('-')[0].strip().upper()


class ShellBrake:
    def __init__(self, clock=time.monotonic):
        self._clock = clock
        self._lock = threading.Lock()
        self._times = collections.OrderedDict()     # base call -> deque of refusal times
        self._blocked = {}                          # base call -> (until, length)
        self._global = collections.deque()
        self._global_until = 0.0

    def blocked(self, call) -> float:
        """ seconds the call (or everyone) still waits, 0.0 when free """
        now = self._clock()
        with self._lock:
            until = max(self._blocked.get(base_call(call), (0.0, 0.0))[0], self._global_until)
            return max(0.0, until - now)

    def refused(self, call) -> bool:
        """ count one refused 'open'. True when the call (or everyone) got blocked by it now """
        now = self._clock()
        base = base_call(call)
        with self._lock:
            hit = False
            until, length = self._blocked.get(base, (0.0, 0.0))
            if until > now:
                length = min(BLOCK_MAX_S, length * 2)
                self._blocked[base] = (now + length, length)
                hit = True
            else:
                times = self._times.pop(base, collections.deque())
                self._times[base] = times
                while len(self._times) > CALLS_MAX:
                    self._times.popitem(last=False)
                times.append(now)
                while times and now - times[0] > CALL_WINDOW_S:
                    times.popleft()
                if len(times) >= CALL_MAX:
                    self._blocked[base] = (now + BLOCK_S, BLOCK_S)
                    times.clear()
                    hit = True
            self._global.append(now)
            while self._global and now - self._global[0] > GLOBAL_WINDOW_S:
                self._global.popleft()
            if len(self._global) > GLOBAL_MAX and self._global_until <= now:
                self._global_until = now + GLOBAL_PAUSE_S
                self._global.clear()
                hit = True
            for key in [k for k, (u, _l) in self._blocked.items() if u <= now]:
                del self._blocked[key]
            return hit

    def lift(self, call=None):
        """ local only: lift the block of one call, or (None) every block and the global pause """
        with self._lock:
            if call is None:
                self._blocked.clear()
                self._times.clear()
                self._global.clear()
                self._global_until = 0.0
            else:
                base = base_call(call)
                self._blocked.pop(base, None)
                self._times.pop(base, None)

    def state(self) -> dict:
        """ for the settings: {base call: seconds left}, 'all': seconds of the global pause """
        now = self._clock()
        with self._lock:
            out = {k: round(u - now) for k, (u, _l) in self._blocked.items() if u > now}
            if self._global_until > now:
                out['all'] = round(self._global_until - now)
            return out


_BRAKE = None
_BRAKE_LOCK = threading.Lock()


def get_brake() -> ShellBrake:
    global _BRAKE
    with _BRAKE_LOCK:
        if _BRAKE is None:
            _BRAKE = ShellBrake()
        return _BRAKE
