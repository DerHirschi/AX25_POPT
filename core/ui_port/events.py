"""
UiEvents: the core publishes screen state, user interfaces collect it in their own thread (S1, KOORDINATION>CORE-19).

    events = UiEvents()
    sub = events.subscribe(handler, name='tk')          # handler(kind, fields); owner = the calling thread
    events.publish('alarm', name='dx', on=True)         # any thread, never blocks, never raises
    sub.drain()                                         # in the owner thread: delivers what other threads sent

Rules (thread rule 1/4 of the sketch):
  * The core never calls a user interface, it only publishes.
  * A subscriber's handler runs only in its owner thread: published in that thread it is delivered at once
    (exactly like the direct call it replaces), from any other thread it waits in the subscriber's queue
    until the owner drains it.
  * Fields are plain data (str, int, float, bool, None, lists/tuples/dicts of these), never core or GUI objects.
  * Bounded queues: an overflow is counted and logged once (throttled), never dropped silently.
  * State refreshes listed in COALESCE wait at most once per key in a queue (the refresh reads the current state).

Tk-free, standard library only (Python >= 3.8).
"""
import logging
import threading
import time
from collections import deque

from cfg.log_helpers import log_throttled
from cfg.logger_config import logger

QUEUE_MAX = 2000            # events waiting per subscriber
DRAIN_BUDGET_S = 0.05       # one drain() call: at most this long (the rest waits for the next round)
DRAIN_MAX = 500             # ... and at most this many events

# kind -> field that makes up the coalesce key (None: one per kind)
COALESCE = {
    'channel_changed': 'what',
    'port_block_hit': None,
}


def coalesce_key(kind: str, fields: dict):
    if kind not in COALESCE:
        return None
    field = COALESCE[kind]
    return kind, (fields.get(field) if field else None)


class Subscription:
    """ One user interface (Tk, web, tests). Built by UiEvents.subscribe(). """

    def __init__(self, handler, name: str, owner: threading.Thread, maxlen: int = QUEUE_MAX):
        self.handler = handler
        self.name = str(name)
        self.owner = owner
        self.maxlen = int(maxlen)
        self.delivered = 0
        self.dropped = 0
        self.failed = 0
        self._q = deque()
        self._pending = set()           # coalesce keys waiting in _q
        self._lock = threading.Lock()
        self.active = True

    def __repr__(self):
        return f"Subscription({self.name!r}, waiting={len(self._q)})"

    # ------------------------------------------------------------ publisher side
    def _offer(self, kind: str, fields: dict) -> bool:
        if threading.current_thread() is self.owner:
            self._deliver(kind, fields)
            return True
        key = coalesce_key(kind, fields)
        with self._lock:
            if key is not None and key in self._pending:
                return True
            if len(self._q) >= self.maxlen:
                self.dropped += 1
                dropped = self.dropped
            else:
                self._q.append((kind, fields, key))
                if key is not None:
                    self._pending.add(key)
                return True
        log_throttled(logger, logging.WARNING, ('ui_events_full', self.name),
                      f"UI events: queue of '{self.name}' full ({self.maxlen}), '{kind}' dropped "
                      f"({dropped} dropped so far) - is its collector still running?")
        return False

    # ------------------------------------------------------------ owner side
    def waiting(self) -> int:
        return len(self._q)

    def drain(self, budget_s: float = DRAIN_BUDGET_S, max_n: int = DRAIN_MAX) -> int:
        """ Owner thread: delivers queued events in order; stops after budget_s / max_n (at least one event) """
        if threading.current_thread() is not self.owner:
            log_throttled(logger, logging.ERROR, ('ui_events_foreign_drain', self.name),
                          f"UI events: drain of '{self.name}' from thread "
                          f"'{threading.current_thread().name}', owner is '{self.owner.name}': not drained")
            return 0
        deadline = time.monotonic() + budget_s
        n = 0
        while n < max_n:
            with self._lock:
                if not self._q:
                    break
                kind, fields, key = self._q.popleft()
                if key is not None:
                    self._pending.discard(key)
            self._deliver(kind, fields)
            n += 1
            if time.monotonic() >= deadline:
                break
        return n

    def _deliver(self, kind: str, fields: dict):
        if not self.active:
            return
        try:
            self.handler(kind, fields)
            self.delivered += 1
        except Exception as ex:
            self.failed += 1
            log_throttled(logger, logging.ERROR, ('ui_events_handler', self.name, kind),
                          f"UI events: '{self.name}' failed on '{kind}': {ex!r}", exc_info=True)

    def stats(self) -> dict:
        return {'name': self.name, 'owner': self.owner.name, 'waiting': len(self._q),
                'delivered': self.delivered, 'dropped': self.dropped, 'failed': self.failed}


class UiEvents:
    """ The bus. publish() from any thread; subscribers collect in their own thread. """

    def __init__(self, maxlen: int = QUEUE_MAX):
        self._maxlen = int(maxlen)
        self._subs = ()                 # copy on write: publish() reads it without a lock
        self._lock = threading.Lock()
        self.published = 0

    def subscribe(self, handler, name: str = 'ui', owner: threading.Thread = None) -> Subscription:
        sub = Subscription(handler, name, owner or threading.current_thread(), self._maxlen)
        with self._lock:
            self._subs = self._subs + (sub,)
        logger.info(f"UI events: '{sub.name}' subscribed (thread '{sub.owner.name}')")
        return sub

    def unsubscribe(self, sub: Subscription):
        sub.active = False
        with self._lock:
            self._subs = tuple(s for s in self._subs if s is not sub)

    def subscribers(self) -> tuple:
        return self._subs

    def publish(self, kind: str, **fields) -> int:
        """ Any thread, never blocks on a user interface, never raises. Returns the number of subscribers reached """
        self.published += 1
        n = 0
        for sub in self._subs:
            try:
                n += sub._offer(kind, fields)
            except Exception as ex:     # pragma: no cover - _offer handles its own errors
                log_throttled(logger, logging.ERROR, ('ui_events_publish', kind),
                              f"UI events: publish '{kind}' failed: {ex!r}", exc_info=True)
        return n

    def drain_owned(self, budget_s: float = DRAIN_BUDGET_S) -> int:
        """ Drains every subscriber owned by the calling thread (the core tasker in the Tk thread) """
        me = threading.current_thread()
        return sum(sub.drain(budget_s) for sub in self._subs if sub.owner is me and sub.waiting())

    def stats(self) -> list:
        return [sub.stats() for sub in self._subs]
