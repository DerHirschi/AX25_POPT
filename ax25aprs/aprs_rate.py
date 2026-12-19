"""Small thread-safe event counter for status displays (no Tk, no DB)."""
import threading
import time
from collections import deque


class RateCounter:
    """Counts events in fixed buckets; count(window) sums the buckets of the last `window` seconds.

    Memory is bounded by max_window / bucket. Safe to call from any thread.
    """

    def __init__(self, max_window=600, bucket=10, clock=time.time):
        self._bucket = max(1, int(bucket))
        self._max_window = max(self._bucket, int(max_window))
        self._clock = clock
        self._lock = threading.Lock()
        self._buckets = deque()     # [bucket_start, count], oldest first
        self._total = 0

    def add(self, n=1):
        start = int(self._clock()) // self._bucket * self._bucket
        with self._lock:
            self._total += n
            if self._buckets and self._buckets[-1][0] == start:
                self._buckets[-1][1] += n
            else:
                self._buckets.append([start, n])
            self._drop_old(start)

    def count(self, window=60):
        now = int(self._clock())
        oldest = now - min(int(window), self._max_window)
        with self._lock:
            self._drop_old(now)
            return sum(c for s, c in self._buckets if s + self._bucket > oldest)

    @property
    def total(self):
        """ Events since start """
        with self._lock:
            return self._total

    def _drop_old(self, now):
        limit = now - self._max_window - self._bucket
        while self._buckets and self._buckets[0][0] <= limit:
            self._buckets.popleft()
