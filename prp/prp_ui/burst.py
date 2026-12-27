"""
PRIO 76 U1: burst planner for PRP over UI frames, one per port. Tk-free, no thread of its own: the owner
(the datagram hub, U3) calls tick() regularly.

A burst goes out only when the channel was quiet long enough (port.quiet_for(), U0), holds at most `burst`
frames, the next burst waits at least the quiet time again (our own frames do not count as foreign: without
this gap the bursts would follow each other at once), and per port at most `per_min` frames go out in any
60 s. Modes passive/normal/aggressive give the defaults; every value can be set, but the hard limits below
always hold (SECURITY>PRP-23: confirmed as cap above the settings, no switch).

Fail closed: quiet_for() raising counts as "not quiet"; send() raising drops that frame (logged), the queue
goes on. Priority frames (answers, acknowledgements) go first, never past the limits.
A third, lowest class (put(low=True): pieces of objects, spec appendix C) goes out only while nothing else waits,
with its own limits (low_cfg, mode 'passive' by default, the hard limits hold too); the frames per minute of
the port are shared by all classes. left(item): the item was handed to send() (or dropped there).
"""
import logging
import threading
import time
from collections import deque

from cfg.log_helpers import log_throttled
from cfg.logger_config import logger

from prp.prp_ui.ui_const import MODES, DEFAULT_MODE  # noqa: F401  (R61: the settings page reads ui_const)
# hard limits, also for 'aggressive' and for any setting
HARD_BURST_MAX   = 7
HARD_QUIET_MIN_S = 3.0
HARD_PER_MIN_MAX = 30
QUEUE_MAX        = 256        # frames waiting per port; more are refused (put() -> False)
RATE_WINDOW_S    = 60.0


def limits(cfg: dict = None) -> dict:
    """ settings -> {'mode', 'quiet_s', 'burst', 'per_min'} within the hard limits.
    cfg keys: mode, quiet_s, burst, per_min (each optional; unreadable values fall back to the mode) """
    cfg = cfg if isinstance(cfg, dict) else {}
    mode = cfg.get('mode', DEFAULT_MODE)
    if mode not in MODES:
        mode = DEFAULT_MODE
    out = dict(MODES[mode], mode=mode)
    for key, kind in (('quiet_s', float), ('burst', int), ('per_min', int)):
        if key in cfg:
            try:
                out[key] = kind(cfg[key])
            except (TypeError, ValueError):  # bad value: the mode value stays (always inside the hard limits)
                pass
    out['quiet_s'] = max(HARD_QUIET_MIN_S, out['quiet_s'])
    out['burst'] = min(HARD_BURST_MAX, max(1, out['burst']))
    out['per_min'] = min(HARD_PER_MIN_MAX, max(1, out['per_min']))
    return out


class BurstPlanner:
    def __init__(self, quiet_for, send, cfg: dict = None, clock=time.monotonic, name='', airtime=None,
                 low_cfg: dict = None):
        """ quiet_for() -> s since a foreign frame (port.quiet_for), send(item) puts one UI frame out,
        airtime(item) -> s on air (the gap to the next burst counts from the estimated end of this one) """
        self._quiet_for = quiet_for
        self._airtime = airtime
        self._send = send
        self._clock = clock
        self._name = str(name)
        self._lock = threading.Lock()
        self._queue = deque()
        self._prio = deque()
        self._low = deque()
        self._sent_at = deque()             # send times inside RATE_WINDOW_S
        self._last_burst = None             # estimated end of our last burst
        self.limits = limits(cfg)
        self.low_limits = limits(low_cfg if isinstance(low_cfg, dict) else {'mode': 'passive'})

    def set_cfg(self, cfg: dict, low_cfg: dict = None):
        with self._lock:
            self.limits = limits(cfg)
            if low_cfg is not None:
                self.low_limits = limits(low_cfg)

    def put(self, item, prio=False, low=False) -> bool:
        """ queue one frame; False when the queue is full (the caller decides, nothing is dropped silently).
        Objects (low) may fill at most QUEUE_MAX - 32: datagrams always find room. """
        with self._lock:
            total = len(self._queue) + len(self._prio) + len(self._low)
            if total >= QUEUE_MAX or low and total >= QUEUE_MAX - 32:
                return False
            (self._low if low else self._prio if prio else self._queue).append(item)
            return True

    def left(self, item) -> bool:
        with self._lock:
            return item not in self._queue and item not in self._prio and item not in self._low

    def withdraw(self, item) -> bool:
        """ take a frame back that has not left yet (its request is given up); -> True when it was queued """
        with self._lock:
            for queue in (self._queue, self._prio, self._low):
                if item in queue:
                    queue.remove(item)
                    return True
            return False

    @property
    def low_waiting(self) -> int:
        with self._lock:
            return len(self._low)

    @property
    def waiting(self) -> int:
        with self._lock:
            return len(self._queue) + len(self._prio) + len(self._low)

    def _quiet(self) -> float:
        try:
            return float(self._quiet_for())
        except Exception as ex:
            log_throttled(logger, logging.WARNING, ('prp_ui_quiet', self._name),
                          f"PRP-UI {self._name}: channel state not readable ({type(ex).__name__}), not sending")
            return 0.0

    def _room(self, now, per_min) -> int:
        while self._sent_at and now - self._sent_at[0] >= RATE_WINDOW_S:
            self._sent_at.popleft()
        return per_min - len(self._sent_at)

    def _burst_air(self, items) -> float:
        if self._airtime is None:
            return 0.0
        total = 0.0
        for item in items:
            try:
                total += max(0.0, float(self._airtime(item)))
            except Exception as ex:
                # unknown: assume the longest frame at 1200 Bd (256 B ~ 1.7 s), the gap gets longer, not shorter
                log_throttled(logger, logging.WARNING, ('prp_ui_airtime', self._name),
                              f"PRP-UI {self._name}: airtime not known ({type(ex).__name__})")
                total += 1.7
        return total

    def tick(self) -> int:
        """ send one burst if allowed now -> number of frames sent """
        with self._lock:
            if not self._queue and not self._prio and not self._low:
                return 0
            now = self._clock()
            only_low = not self._queue and not self._prio
            lim = self.low_limits if only_low else self.limits
            if self._last_burst is not None and now - self._last_burst < lim['quiet_s']:
                return 0
            if self._quiet() < lim['quiet_s']:
                return 0
            count = min(lim['burst'], self._room(now, lim['per_min']))
            items = []
            while count > 0 and (self._prio or self._queue or only_low and self._low):
                items.append((self._prio or self._queue or self._low).popleft())
                count -= 1
            if not items:
                return 0
            for _ in items:
                self._sent_at.append(now)
            self._last_burst = now + self._burst_air(items)
        sent = 0
        for item in items:
            try:
                self._send(item)
                sent += 1
            except Exception as ex:
                log_throttled(logger, logging.WARNING, ('prp_ui_send', self._name),
                              f"PRP-UI {self._name}: frame not sent ({type(ex).__name__}), dropped")
        return sent
