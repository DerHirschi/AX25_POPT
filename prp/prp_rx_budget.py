"""
LZHUF unpack budget of the PRP receive path (SECURITY>PRP-35 SOLL-1).

fnc/lzhuf limits one frame (MAX_OUT_PRP bytes, MAX_S_PRP seconds). That still lets a peer
send frame after frame, each costing seconds of CPU in the port thread. Two more limits:

- per batch (PRP_OPT_PRP_BATCH): all compressed frames inside one batch together get at most
  BATCH_OUT bytes and BATCH_S seconds, whatever the login state (B-0428).
- all connections together before the login (SECURITY>PRP-38 SOLL-1): GLOBAL_PRE_LOGIN_OUT bytes and
  GLOBAL_PRE_LOGIN_S seconds per WINDOW_S, so many connections cannot add up their budgets.
- per connection before the login (the peer has not proved the admin password to us,
  own 'login_ok'): at most PRE_LOGIN_OUT unpacked bytes and PRE_LOGIN_S seconds of decoding
  in a sliding window of WINDOW_S seconds. Normal users never log in (CLI-ESC may run before
  the login), so the limits are sized for a reading user, not for a file transfer.

A frame that does not fit is dropped. The budget never allows more than the per-frame limit.
"""
import threading
import time

from fnc.lzhuf import MAX_OUT_PRP, MAX_S_PRP

WINDOW_S = 60.0
PRE_LOGIN_OUT = 256 * 1024          # unpacked bytes per WINDOW_S before the login (~4 KiB/s of text)
PRE_LOGIN_S = 10.0                  # decode seconds per WINDOW_S before the login (1/6 of a core at most)
GLOBAL_PRE_LOGIN_OUT = 1024 * 1024  # all connections together before the login, per WINDOW_S (SOLL-1)
GLOBAL_PRE_LOGIN_S = 20.0           # = 1/3 of a core at most, whatever the number of connections
BATCH_OUT = 4 * MAX_OUT_PRP         # sum of the inner frames of one batch
BATCH_S = MAX_S_PRP


class Allowance:
    """ What one decode may use: max_out bytes, max_s seconds. reduced: below the frame limit
        because of a budget (a LZHUF error then is the budget, not a bomb). """
    __slots__ = ('max_out', 'max_s', 'reduced')

    def __init__(self, max_out: int, max_s: float):
        self.max_out = max(0, int(max_out))
        self.max_s = max(0.0, float(max_s))
        self.reduced = self.max_out < MAX_OUT_PRP or self.max_s < MAX_S_PRP

    @property
    def empty(self) -> bool:
        return self.max_out <= 0 or self.max_s <= 0


class SpendWindow:
    """ Bytes and seconds spent in the last WINDOW_S seconds (a short list of (ts, bytes, s)). """

    def __init__(self, max_out: int, max_s: float, window: float = WINDOW_S, clock=time.monotonic):
        self._max_out = max_out
        self._max_s = max_s
        self._window = window
        self._clock = clock
        self._spent = []

    def _trim(self, now: float):
        edge = now - self._window
        while self._spent and self._spent[0][0] < edge:
            self._spent.pop(0)
        if len(self._spent) > 512:                       # bound the list: fold the oldest half
            half = len(self._spent) // 2
            ts = self._spent[half - 1][0]
            out = sum(e[1] for e in self._spent[:half])
            sec = sum(e[2] for e in self._spent[:half])
            self._spent[:half] = [(ts, out, sec)]

    def left(self):
        now = self._clock()
        self._trim(now)
        out = self._max_out - sum(e[1] for e in self._spent)
        sec = self._max_s - sum(e[2] for e in self._spent)
        return out, sec

    def spend(self, out: int, sec: float):
        now = self._clock()
        self._spent.append((now, max(0, int(out)), max(0.0, float(sec))))
        self._trim(now)


class BatchBudget:
    """ One per received batch frame: the inner frames share BATCH_OUT / BATCH_S. """

    def __init__(self, max_out: int = BATCH_OUT, max_s: float = BATCH_S):
        self.out_left = max_out
        self.s_left = max_s

    def spend(self, out: int, sec: float):
        self.out_left -= max(0, int(out))
        self.s_left -= max(0.0, float(sec))


class SharedWindow:
    """ SpendWindow behind a lock: one for all PRP connections (port threads). """

    def __init__(self, max_out: int, max_s: float, clock=time.monotonic):
        self._lock = threading.Lock()
        self._win = SpendWindow(max_out, max_s, clock=clock)

    def left(self):
        with self._lock:
            return self._win.left()

    def spend(self, out: int, sec: float):
        with self._lock:
            self._win.spend(out, sec)

    def reset(self):
        """ tests only: forget what was spent """
        with self._lock:
            self._win = SpendWindow(self._win._max_out, self._win._max_s, clock=self._win._clock)


GLOBAL_PRE_LOGIN = SharedWindow(GLOBAL_PRE_LOGIN_OUT, GLOBAL_PRE_LOGIN_S)


class RxBudget:
    """ Per PRP connection: the pre-login window plus the batch running right now. """

    def __init__(self, clock=time.monotonic, shared=None):
        self._clock = clock
        self._pre_login = SpendWindow(PRE_LOGIN_OUT, PRE_LOGIN_S, clock=clock)
        self._shared = GLOBAL_PRE_LOGIN if shared is None else shared
        self.batch = None                                # BatchBudget while a batch is unpacked

    def allowance(self, logged_in: bool) -> Allowance:
        out, sec = MAX_OUT_PRP, MAX_S_PRP
        if not logged_in:
            p_out, p_sec = self._pre_login.left()
            g_out, g_sec = self._shared.left()
            out, sec = min(out, p_out, g_out), min(sec, p_sec, g_sec)
        if self.batch is not None:
            out, sec = min(out, self.batch.out_left), min(sec, self.batch.s_left)
        return Allowance(out, sec)

    def spend(self, logged_in: bool, out: int, sec: float):
        if not logged_in:
            self._pre_login.spend(out, sec)
            self._shared.spend(out, sec)
        if self.batch is not None:
            self.batch.spend(out, sec)
