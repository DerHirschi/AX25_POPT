""" Duplicate/loop filter of the MCast server (user decision 4, no Tk).

The same frame (identical bytes incl. address field) heard again within the window is not forwarded and does not
move a member address: it is a loop over another server or a duplicate. Window = port parameter
parm_Multicast_anti_spam in seconds, 0 = filter off.
"""
import hashlib
import time

DUP_MAX = 4096          # remembered frames


def frame_key(frame) -> bytes:
    raw = getattr(frame, 'data_bytes', b'')
    if not raw:
        return b''
    return hashlib.blake2b(bytes(raw), digest_size=16).digest()


class DupFilter:
    def __init__(self, window: float = 2.0, max_entries=DUP_MAX, clock=time.time):
        self._clock = clock
        self._max = max_entries
        self._seen = {}         # key: first seen
        self.window = 0.0
        self.set_window(window)
        self.dropped = 0
        self.passed = 0

    def set_window(self, window):
        try:
            self.window = max(0.0, float(window or 0))
        except (TypeError, ValueError):
            self.window = 0.0
        if not self.window:
            self._seen.clear()

    def is_dup(self, key: bytes) -> bool:
        """ Records key; True if it was seen within the window (then it is counted as dropped) """
        if not self.window or not key:
            self.passed += 1
            return False
        now = self._clock()
        first = self._seen.get(key)
        if first is not None and now - first < self.window:
            self.dropped += 1
            return True
        if len(self._seen) >= self._max:
            self._prune(now)
        self._seen[key] = now
        self.passed += 1
        return False

    def _prune(self, now):
        self._seen = {k: t for k, t in self._seen.items() if now - t < self.window}
        if len(self._seen) >= self._max:
            # window too long for the traffic: keep the newest half
            newest = sorted(self._seen.items(), key=lambda kv: kv[1])[len(self._seen) // 2:]
            self._seen = dict(newest)
