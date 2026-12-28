"""
R63 b (live log 2.127.71): a forward partner out of reach for hours gave three ERROR lines every 5 min (one per
scheduled try). Now the tries of one partner whose connect script failed come further apart, one log line per
try - WARNING, ERROR from the ERROR_AFTER-th failure in a row on. A try that reaches the forward resets it.
Pure, no Tk, no core; one module-wide book (the scheduler and the task live in the core's thread).

    wait after the k-th failure in a row: 0 for k = 1 (the plan's next slot), then BASE_S * 2 ** (k - 2) up to MAX_S
"""
import time

BASE_S = 10 * 60            # after the 2nd failure: 10 min, then 20, 40, 60 ...
MAX_S = 60 * 60             # ... at most one try an hour
ERROR_AFTER = 3             # the 3rd failure in a row is the first ERROR line
KEYS_MAX = 256


class FwdBackoff:
    def __init__(self, clock=time.monotonic):
        self._clock = clock
        self._book = {}         # key -> [fails in a row, not before (monotonic)]

    @staticmethod
    def wait_s(fails: int) -> float:
        if fails < 2:
            return 0.0
        return float(min(MAX_S, BASE_S * 2 ** (fails - 2)))

    def failed(self, key: str) -> tuple:
        """ one more failure of key: (fails in a row, wait in s, is_error) """
        key = str(key or '').upper()
        if key not in self._book and len(self._book) >= KEYS_MAX:
            self._book.pop(next(iter(self._book)))
        ent = self._book.setdefault(key, [0, 0.0])
        ent[0] += 1
        wait = self.wait_s(ent[0])
        ent[1] = self._clock() + wait
        return ent[0], wait, ent[0] >= ERROR_AFTER

    def ok(self, key: str):
        self._book.pop(str(key or '').upper(), None)

    def may_start(self, key: str) -> bool:
        ent = self._book.get(str(key or '').upper())
        return ent is None or self._clock() >= ent[1]

    def fails(self, key: str) -> int:
        return self._book.get(str(key or '').upper(), [0])[0]

    def held(self, call) -> bool:
        """ KOORDINATION>BBS-204: True while an automatic start of call (any SSID) must wait - every automatic way
            asks this (schedule, forward queue, MAIL beacon, planner catch-up); only a start by hand goes """
        return not self.may_start(str(call or '').split('-')[0])

    def left_s(self, call) -> float:
        ent = self._book.get(str(call or '').split('-')[0].upper())
        return max(0.0, ent[1] - self._clock()) if ent else 0.0


BACKOFF = FwdBackoff()
