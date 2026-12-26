"""
Sysop PNs caused by a forward partner, gated per partner and cause (SECURITY>KOORDINATION-405 S7, R68).

Before, every incoming PN without a way and every mail that could not be stored gave its own local sysop PN: a
partner (or a sender behind it) could flood the sysop. Now:
  - the first case of a (partner, cause) gives the PN at once, as before (with the details of that mail);
  - further cases within WINDOW_S are only counted (the log keeps every one);
  - after the window one summary PN with the count (flush, from the 60 s task) - or the next case itself
    carries the count of the cases before it.
Memory only (a restart starts again: at most one PN more). At most KEYS_MAX keys, the oldest goes.
Thread-safe: the receive side runs in the connection, the flush in the BBS worker.
"""
import threading
import time

WINDOW_S = 3600
KEYS_MAX = 200
CALL_MAX = 12


def gate_key(partner, cause) -> tuple:
    return str(partner or '?').strip().upper()[:CALL_MAX] or '?', str(cause or '')


class SysopGate:
    def __init__(self, clock=None):
        self._clock = clock or time.time
        self._lock = threading.Lock()
        self._state = {}            # key -> [last PN ts, cases counted since, first counted ts]

    def offer(self, partner, cause) -> tuple:
        """ (send now, cases counted before this one). send False: only count it. """
        key = gate_key(partner, cause)
        now = self._clock()
        with self._lock:
            st = self._state.get(key)
            if st is None or now - st[0] >= WINDOW_S:
                before = st[1] if st else 0
                self._state[key] = [now, 0, None]
                self._prune()
                return True, before
            st[1] += 1
            if st[2] is None:
                st[2] = now
            return False, 0

    def due(self) -> list:
        """ [(partner, cause, count, first counted ts)] whose window is over; they count as told now """
        now = self._clock()
        out = []
        with self._lock:
            for key, st in self._state.items():
                if st[1] and now - st[0] >= WINDOW_S:
                    out.append((key[0], key[1], st[1], st[2]))
                    self._state[key] = [now, 0, None]
        return sorted(out)

    def _prune(self):
        while len(self._state) > KEYS_MAX:
            oldest = min(self._state, key=lambda k: self._state[k][0])
            del self._state[oldest]
