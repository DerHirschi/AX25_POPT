"""
Limits of the FTP server over radio (PRIO 145, ftp_ipoax25.md §5): the airtime of a shared channel.

    budget = Budget()
    budget.room(cfg, 'MD1ABC') -> bytes the call may still get this hour (min of call and total budget)
    budget.room(cfg, '')       -> the same for anonymous (one budget for all anonymous senders)
    budget.spend('MD1ABC', n)  -> count (book) n bytes; refund(call, n) gives booked bytes back
    budget.room_up(cfg, call)  -> bytes the call may still upload this hour (ftp_call_up_kb_per_hour, total)
    budget.spend_up / refund_up    the same for uploads (they count into the total budget too)
    budget.fetch_ok(cfg, key)  -> True and counted, or False: share_gets_per_hour reached (key: call, 'anon:<ip>')

The hour is a sliding window of the last 3600 s. Thread-safe; the clock can be given for tests.
"""
import threading
import time

WINDOW_S = 3600.0
ANON = ''                       # the key of the anonymous budget
UP = 'up:'                      # prefix of the upload keys
KB = 1024


class Budget:
    def __init__(self, clock=time.monotonic):
        self._clock = clock
        self._lock = threading.Lock()
        self._sent = []             # [(t, key, bytes)]
        self._fetches = {}          # key -> [t]

    def _drop_old(self, now: float):
        self._sent = [x for x in self._sent if now - x[0] < WINDOW_S]
        for key in [k for k, ts in self._fetches.items() if not ts or now - ts[-1] >= WINDOW_S]:
            del self._fetches[key]

    def used(self, key=None) -> int:
        """ bytes of the last hour: of one key, or of all (None) """
        with self._lock:
            self._drop_old(self._clock())
            return sum(n for _t, k, n in self._sent if key is None or k == key)

    def room(self, cfg: dict, call: str) -> int:
        key = str(call or ANON)
        per = int(cfg.get('ftp_call_kb_per_hour' if call else 'ftp_anon_kb_per_hour', 0) or 0) * KB
        total = int(cfg.get('ftp_total_kb_per_hour', 0) or 0) * KB
        with self._lock:
            self._drop_old(self._clock())
            mine = sum(n for _t, k, n in self._sent if k == key)
            all_ = sum(n for _t, _k, n in self._sent)
        return max(0, min(per - mine, total - all_))

    def _book(self, key: str, n: int):
        if n > 0:
            with self._lock:
                self._sent.append((self._clock(), key, int(n)))

    def spend(self, call: str, n: int):
        if n > 0:
            self._book(str(call or ANON), n)

    def _unbook(self, key: str, n: int):
        """ booked but not sent: the newest bookings of the key get smaller (never a negative entry, which would
            outlive its booking in the sliding window) """
        with self._lock:
            for i in range(len(self._sent) - 1, -1, -1):
                if n <= 0:
                    break
                t, k, booked = self._sent[i]
                if k != key or booked <= 0:
                    continue
                take = min(booked, n)
                self._sent[i] = (t, k, booked - take)
                n -= take

    def refund(self, call: str, n: int):
        """ booked but not sent (an aborted or shorter transfer) """
        if n > 0:
            self._unbook(str(call or ANON), n)

    def room_up(self, cfg: dict, call: str) -> int:
        per = int(cfg.get('ftp_call_up_kb_per_hour', 0) or 0) * KB
        total = int(cfg.get('ftp_total_kb_per_hour', 0) or 0) * KB
        key = UP + str(call or ANON)
        with self._lock:
            self._drop_old(self._clock())
            mine = sum(n for _t, k, n in self._sent if k == key)
            all_ = sum(n for _t, _k, n in self._sent)
        return max(0, min(per - mine, total - all_))

    def spend_up(self, call: str, n: int):
        if n > 0:
            self._book(UP + str(call or ANON), n)

    def refund_up(self, call: str, n: int):
        if n > 0:
            self._unbook(UP + str(call or ANON), n)

    def fetch_ok(self, cfg: dict, key: str) -> bool:
        limit = int(cfg.get('share_gets_per_hour', 10) or 0)
        with self._lock:
            now = self._clock()
            self._drop_old(now)
            hist = [t for t in self._fetches.get(key, []) if now - t < WINDOW_S]
            if len(hist) >= limit:
                self._fetches[key] = hist
                return False
            hist.append(now)
            self._fetches[key] = hist
            return True
