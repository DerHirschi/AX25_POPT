"""
Fern-GUI S3.4b points 3/4: a window's short queries whose answer changes seldom (stats.providers, stats.describe,
bbs.partner_states) asked once and kept, instead of once per read - the statistics model read stats.providers
32 times while its window opened (smoke test, R65).

    cache = QueryCache(ask, ask_async, cancel)  # ask(name, default, **args) -> value at once (the old way, waits)
                                            # ask_async(name, args, done) -> ticket, 0: not sent (S3.4c query_async)
                                            # cancel(ticket): a renewal no longer wanted frees its place
    cache.prime('bbs.partner_states', {})   # PRIO 98 R71: entry with the default, asked over ask_async now - the
                                            # first get() then never waits (default until the answer is there)
    cache.get('stats.providers', [])        # the kept value; the first read of a name (and args) asks at once
    QueryCache(ask, ask_async, cancel, first_async=True)   # A15 (N165, R83): the first read waits neither - it gives
                                            # the default and asks over ask_async (prime() for args known late)
    cache.invalidate('stats.providers')     # the event says it changed (stats_ready, bbs_changed): asked again now
    cache.invalidate('stats.describe', now=False, provider='p1')   # only this entry; asked on its next read
    cache.close()                           # the window closes: nothing kept, its renewals on the way cancelled

Rules:
  * Invalid in the first place by the event: invalidate() marks the entry and sends its query with ask_async at
    once, so the answer is there before the next read in most cases; MAX_AGE_S is only the fall-back for a change
    without an event (or a lost one). now=False: marked only, sent on the next read (without waiting) - for an
    event that comes often and names more than it changes (stats_ready after every stats.cached refresh).
  * An invalid entry still shows its last value while its new answer is on the way (it never waits for it); the
    answer replaces it, an answer of a query sent before a later invalidate() is dropped (the newer one follows).
  * Without query_async (ask_async None, or it gives 0 - refused, not sent) the next read asks at once as before.
  * A failed answer keeps the last value; the next try follows after MAX_AGE_S (no hammering of a refusing core).
  * NETMAP-LEER (R73, Testwache slow core): an entry without any real answer yet (the first read gave the default
    - a timeout - or prime()) is asked again on the next read after a growing wait (ask_again: 2 s up to 30 s),
    not after MAX_AGE_S with the default kept as if it were the answer. Only after done(): never a second ticket.
  * A refresh without its answer after REFRESH_MAX_S (a lost done) is sent again on the next read.
  * WEB>GUI-2-21: an entry WITHOUT a real answer yet keeps its answer on the way through invalidate() - it is taken
    and the entry stays invalid (asked once again on the next read). Dropping it made a frequent event (stats_ready
    every refresh) faster than a slow answer (remote GUI, answer in parts): stats.describe never landed, the
    statistics window stayed at 'Loading ...' for ever. An entry with a real answer drops it as before.
Tk thread only (done of query_async runs in the client's poll, the collector's drain); standard library only,
Python >= 3.8.
"""
import itertools
import logging
import time

from cfg.log_helpers import log_throttled
from cfg.logger_config import logger
from gui.guiMain.ask_again import AskAgain

_GENERATIONS = itertools.count(1)    # never twice, also across close() (GUI-2 NIT 2: a late done of an old round)
MAX_AGE_S = 5.0         # fall-back: a value without an event this old is asked again on the next read
REFRESH_MAX_S = 15.0    # a refresh still without its answer: sent again (its done got lost)


def args_key(args: dict) -> str:
    return repr(sorted((str(k), repr(v)) for k, v in (args or {}).items()))


class _Entry:
    __slots__ = ('name', 'args', 'value', 'stamp', 'valid', 'ticket', 'sent', 'gen', 'good', 'again', 'stale')

    def __init__(self, name, args, value, stamp, good=True, clock=None):
        self.name, self.args, self.value, self.stamp = name, dict(args), value, stamp
        self.valid, self.ticket, self.sent, self.gen = True, 0, 0.0, next(_GENERATIONS)
        self.good = good            # a real answer is in value (False: the default after a timeout / prime)
        self.again = AskAgain(clock=clock)
        self.stale = False          # WEB>GUI-2-21: invalidated while its first answer was on the way: taken, then
                                    # invalid (asked once again)


class QueryCache:
    def __init__(self, ask, ask_async=None, cancel=None, clock=time.monotonic, max_age_s: float = MAX_AGE_S,
                 first_async: bool = False):
        self._ask, self._ask_async, self._cancel, self._clock = ask, ask_async, cancel, clock
        self._first_async = bool(first_async)
        self._max_age = float(max_age_s)
        self._entries = {}          # (name, args_key) -> _Entry
        self.asked = 0              # synchronous asks (waiting), for tests and the measurement
        self.refreshed = 0          # asynchronous refreshes sent
        self.answers = 0            # GUI-2-112: answers of query_async taken (a reader can see that one came)

    # ------------------------------------------------------------ reading
    def get(self, name: str, default=None, **args):
        key = (name, args_key(args))
        entry = self._entries.get(key)
        now = self._clock()
        if entry is None:
            if self._first_async and self.prime(name, default, **args):
                return default      # A15: asked over ask_async, the default until its answer (never waits)
            value = self._ask_now(name, default, args)
            # the ask gives the default itself (or None) without an answer: no real answer yet
            self._entries[key] = _Entry(name, args, value, now, good=value is not default and value is not None,
                                        clock=self._clock)
            return value
        if not entry.good and not entry.ticket and entry.again.due():
            if self._refresh(key, entry, now):      # NETMAP-LEER: no answer yet - asked again (after done only)
                return entry.value
            entry.again.failed()                    # not sent (no client, too many tickets): later again
        if entry.valid and now - entry.stamp < self._max_age:
            return entry.value
        if entry.ticket and now - entry.sent < REFRESH_MAX_S:
            return entry.value      # its new answer is on the way
        self._drop_ticket(entry)
        if self._refresh(key, entry, now):
            return entry.value
        entry.value, entry.stamp, entry.valid = self._ask_now(name, default, args), now, True
        return entry.value

    def prime(self, name: str, default=None, **args) -> bool:
        """ PRIO 98 R71 (BBS>KOORDINATION-405): warm an entry up when the window opens. A new entry holds default
        and its query goes over ask_async at once; get() returns default until the answer is there, without
        waiting. True: sent. False: the entry was there already, or no async way (ask_async None or 0) - then
        nothing is kept and the first get() asks at once as before """
        key = (name, args_key(args))
        if key in self._entries:
            return False
        now = self._clock()
        entry = _Entry(name, args, default, now, good=False, clock=self._clock)
        entry.valid = False
        self._entries[key] = entry
        if self._refresh(key, entry, now):
            return True
        self._entries.pop(key, None)
        return False

    def has(self, name: str, **args) -> bool:
        return (name, args_key(args)) in self._entries

    def waiting(self, out_only: bool = False, name: str = None) -> bool:
        """ PRP-136: an entry's query is out, or (out_only False) an entry has no real answer yet (primed, or only
        the default after a failure) - a window that reads through this cache is not yet complete. name: only the
        entries of that query name (not its args key: the entries of one query with other arguments count together)
        """
        return any(entry.ticket or (not out_only and not entry.good) for entry in self._entries.values()
                   if name is None or entry.name == name)

    # ------------------------------------------------------------ the event
    def invalidate(self, name: str = None, now: bool = True, **match) -> int:
        """ the entries of name (all with None) whose args contain match are invalid now; each is asked again at
        once (query_async; now=False: on its next read) - or, without it, on its next read. Returns how many """
        n = 0
        stamp = self._clock()
        for key, entry in list(self._entries.items()):
            if name is not None and entry.name != name:
                continue
            if any(entry.args.get(k) != v for k, v in match.items()):
                continue
            entry.valid = False
            n += 1
            if entry.ticket and not entry.good:
                entry.stale = True      # WEB>GUI-2-21: no real answer yet - the one on its way is taken, then asked
                continue                # once again (a frequent event must not starve a slow first answer)
            entry.gen = next(_GENERATIONS)  # an answer on its way is older than this change: dropped
            self._drop_ticket(entry)    # ... and its place is free at once (CORE>GUI-37 KANN a)
            if not now and self._ask_async is not None:
                continue            # get() sends it, without waiting
            if not self._refresh(key, entry, stamp):
                self._entries.pop(key, None)    # no async way: the next read asks at once
        return n

    def drop(self, name: str = None, **match) -> int:
        """ the entries of name (all with None) whose args contain match are forgotten: the next read asks at once
        and waits - with first_async (A15) without waiting, the default until the answer (a change of the reader's
        own that it must see in its very next read) """
        n = 0
        for key, entry in list(self._entries.items()):
            if name is not None and entry.name != name:
                continue
            if any(entry.args.get(k) != v for k, v in match.items()):
                continue
            self._drop_ticket(entry)
            self._entries.pop(key, None)
            n += 1
        return n

    def close(self):
        """ the window closes: its renewals on the way are cancelled (CORE>GUI-37 KANN b - the owner is the main
        window, so core_queries_forget is no way here), a late done finds no entry """
        for entry in self._entries.values():
            self._drop_ticket(entry)
        self._entries.clear()

    def _drop_ticket(self, entry):
        ticket, entry.ticket = entry.ticket, 0
        if ticket and self._cancel is not None:
            try:
                self._cancel(ticket)
            except Exception as ex:     # noqa: BLE001 - a client that is gone: the ticket went with it
                log_throttled(logger, logging.WARNING, 'ui_query_cache_cancel', f"UI query cache: cancel ({ex})")

    # ------------------------------------------------------------ inside
    def _ask_now(self, name, default, args):
        self.asked += 1
        return self._ask(name, default, **args)

    def _refresh(self, key, entry, now) -> bool:
        if self._ask_async is None:
            return False
        gen = entry.gen

        def done(ok, error='', value=None):
            self._done(key, gen, ok, error, value)
        try:
            ticket = int(self._ask_async(entry.name, dict(entry.args), done) or 0)
        except Exception as ex:     # noqa: BLE001 - any refusal of the client: the old way (ask at once)
            log_throttled(logger, logging.WARNING, ('ui_query_cache_async', entry.name),
                          f"UI query cache: {entry.name} not sent asynchronously ({ex})")
            ticket = 0
        if not ticket:
            return False
        entry.ticket, entry.sent = ticket, now
        self.refreshed += 1
        return True

    def _done(self, key, gen, ok, error, value):
        entry = self._entries.get(key)
        if entry is None or entry.gen != gen:
            return                  # closed, or invalidated again after it was sent: the newer answer follows
        entry.ticket = 0
        # failed: the next try after MAX_AGE_S (or ask_again); taken while stale: invalid, asked once again
        entry.stamp, entry.valid = self._clock(), not (ok and entry.stale)
        entry.stale = False
        if ok:
            entry.value, entry.good = value, True
            entry.again.answered()
            self.answers += 1
            return
        if not entry.good:
            entry.again.failed()    # no real answer yet: the next read asks again after the wait (not MAX_AGE_S)
        log_throttled(logger, logging.WARNING, ('ui_query_cache_failed', entry.name),
                      f"UI query cache: {entry.name}: {error} - the last answer stays")
