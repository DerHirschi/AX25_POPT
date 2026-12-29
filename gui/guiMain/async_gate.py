"""
R69 (KOORDINATION, Rueckfall-Auftrag): one gate for the query_async tickets of a GUI process (S3.4c, fern_gui.md
5.1a). The client keeps at most clients.MAX_OPEN_ASYNC open tickets (local 32, net 8): a further query_async is
refused at once (0, 'too many open queries'), and before this gate about twenty windows then asked the old way, in
the Tk thread, waiting for the core (the "synchronous fall-back"). A window opening with more than 32 queries at
once (smoke R69: dama.ports, mh.dama_masters, stats.cached in one millisecond) lost some of them.

    gate = AsyncGate()                                  # the main window's collector keeps one (ui_events_tk)
    ticket = gate.ask(client, owner, key, name, args, done)   # > 0; done(ok, error, value) exactly once, later
    gate.pump()                                         # every round of the Tk tasker (collector.drain)
    gate.cancel(ticket) / gate.forget(owner)            # no done after that

Rules:
  * Staggered: at most width(origin) tickets of the gate are open at the client at once (MAX_OPEN_ASYNC less
    KEEP_FREE for callers that talk to the client directly; not local also at most RESULTS_WAITING_MAX); the others
    wait, first in first out.
  * Refused at once (the client returned 0): sent again in a later round, at most TRIES_MAX sends with a doubling
    pause (BACKOFF_S .. BACKOFF_MAX_S); then done(False, reason, None) - the window shows a hint or nothing. An
    unregistered query is not sent again. Never synchronous: no done inside ask(), nothing asked the old way.
  * WAIT_MAX queries may wait; a further one ends with done(False, ...) in the next round (no silent gap).
  * A burst over the width is logged once per owner type and minute with the owner that asked most (INFO), so the
    window that sends it is found.
  * An owner that is a widget and no longer exists gets nothing: its waiting entries are dropped.
  * A refusal StepUpRequired (an answer done(False, 'StepUpRequired ...') or the client raising it) is not
    staggered: ui_access.ask_step_up(owner, retry, cancel) shows the dialog (DEV-GUI, R70
    feature/gui-r70-step-up-paths); accepted, the query goes out again with the same done; refused or without
    a window, done gets the refusal. Used only where ui_access has needs_step_up / ask_step_up.
  * P172 S5 (BBS settings over the remote GUI): a result the core dropped ('result not delivered: n earlier results
    not read yet', RESULTS_WAITING_MAX of core/ui_port/events.py - a window asking three slow queries at once lost
    the third) is asked again like a refused one: back to the head of the queue with the doubling pause, at most
    TRIES_MAX sends - as the beat of the slow queries does (slow_takt). A query that writes is never sent again.
  * Every done(False, ...) to a live owner writes a warning, once a minute per query name (P131: many windows drop
    a failure without a word) - unless the done says it logs the failure itself (attribute logs_failure = True).
  * No lock, no wait: everything runs in the Tk thread (ask, the client's poll inside collector.drain, pump).
Tk-free, standard library only (Python >= 3.8).
"""
import itertools
import logging
import time
from collections import Counter, deque

from cfg.log_helpers import log_throttled
from cfg.logger_config import logger
from gui.guiMain.slow_takt import alive, lost, writes

TRIES_MAX = 5               # sends of one refused query, then it ends with REFUSED
BACKOFF_S = 0.1             # pause before the next send, doubled each time ...
BACKOFF_MAX_S = 2.0         # ... up to this
WAIT_MAX = 256              # queries waiting at once; a further one ends with FULL
KEEP_FREE = 4               # open places left to callers that use the client's query_async directly
REFUSED = '{name}: refused by the core ({tries} tries)'
UNKNOWN = '{name}: unknown query'
FULL = '{name}: {n} queries wait already'
FAILED_TEXT_MAX = 200       # characters of a failure's text in the log line
TICKET_BASE = 1 << 41       # the gate's own tickets: apart from the client's (and from SlowTakt's 1 << 40)


def width(origin: str = '') -> int:
    """ tickets open at the client at once for this origin (read from the core's bound, not copied). Not local
    (the remote GUI): at most RESULTS_WAITING_MAX as well - the core keeps no more unread results per subscription,
    a further one is dropped ('result not delivered'). With 4 at once the link probe window lost two of its five
    reads at the start; under load the sends again ran out and it showed 'No answer' (KOORDINATION>CORE-245, P176
    menu:linkprobe on ws2). Locally the collector reads at once, the width stays. """
    from core.ui_port import clients
    by_origin = getattr(clients, 'MAX_OPEN_ASYNC', {})
    open_max = by_origin.get(origin, min(by_origin.values()) if by_origin else 8)
    room = max(1, int(open_max) - KEEP_FREE)
    if origin == 'local':
        return room
    from core.ui_port.events import RESULTS_WAITING_MAX
    return max(1, min(room, int(RESULTS_WAITING_MAX)))


class _Entry:
    __slots__ = ('ticket', 'client', 'owner', 'key', 'name', 'args', 'done', 'tries', 'due', 'real')

    def __init__(self, ticket, client, owner, key, name, args, done):
        self.ticket, self.client, self.owner, self.key = ticket, client, owner, key
        self.name, self.args, self.done = name, args, done
        self.tries, self.due, self.real = 0, 0.0, 0


class AsyncGate:
    def __init__(self, clock=time.monotonic, known=None):
        self._clock = clock
        self._known = known                 # name -> registered? (None: ui_access.has_query)
        self._wait = deque()                # not sent yet (or sent again after a refusal), first in first out
        self._out = {}                      # gate ticket -> entry open at the client
        self._failed = deque()              # (entry, error): done(False, error, None) in the next pump
        self._tickets = itertools.count(TICKET_BASE)
        self.width = width()
        self._origin = None
        self.stats = Counter()              # sent, retried, refused, queued, full, cancelled (tests, report)

    def __repr__(self):
        return f'AsyncGate(waiting={len(self._wait)}, out={len(self._out)}/{self.width})'

    @property
    def waiting(self) -> int:
        return len(self._wait)

    @property
    def out(self) -> int:
        return len(self._out)

    def owns(self, ticket) -> bool:
        return isinstance(ticket, int) and ticket >= TICKET_BASE

    # ------------------------------------------------------------ the window's side
    def ask(self, client, owner, key, name: str, args: dict, done) -> int:
        """ a ticket (> 0); done(ok, error, value) follows exactly once in a later round, never inside ask """
        if not callable(done):
            raise TypeError('done must be callable')
        self._size(client)
        entry = _Entry(next(self._tickets), client, owner, key, str(name), dict(args or {}), done)
        if len(self._wait) >= WAIT_MAX:
            self.stats['full'] += 1
            self._failed.append((entry, FULL.format(name=name, n=len(self._wait))))
            return entry.ticket
        if not self._wait and len(self._out) < self.width:
            self._send(entry)
        else:
            self.stats['queued'] += 1
            self._wait.append(entry)
            self._burst()
        return entry.ticket

    def cancel(self, ticket: int) -> bool:
        """ no done for this ticket; the client's ticket is cancelled too. True if it was the gate's """
        entry = self._out.pop(ticket, None)
        if entry is not None:
            self._cancel_real(entry)
        else:
            for e in list(self._wait):
                if e.ticket == ticket:
                    self._wait.remove(e)
                    entry = e
                    break
        self._failed = deque((e, why) for e, why in self._failed if e.ticket != ticket)
        if entry is None:
            return False
        entry.done = None
        self.stats['cancelled'] += 1
        return True

    def forget(self, key):
        """ the owner (its owner_key) closes: its waiting entries go, an answer on its way gets no done """
        self._wait = deque(e for e in self._wait if e.key != key)
        self._failed = deque((e, why) for e, why in self._failed if e.key != key)
        for ticket, entry in list(self._out.items()):
            if entry.key == key:
                self._out.pop(ticket, None)
                entry.done = None

    def fail_all(self, text: str):
        """ the client is gone: what waits or is open at the old client ends with done(False, text, None) in the
        next pump, exactly once (a late answer of the old client finds no done); the places are free again """
        for entry in list(self._out.values()) + list(self._wait):
            self._failed.append((entry, str(text)))
        self._out.clear()
        self._wait.clear()

    def clear(self):
        self._wait.clear()
        self._out.clear()
        self._failed.clear()

    # ------------------------------------------------------------ the beat
    def pump(self, now: float = None) -> int:
        """ Tk thread, every round: failed entries get their done, waiting ones go out while there is room """
        now = self._clock() if now is None else now
        n = 0
        while self._failed:
            entry, why = self._failed.popleft()
            n += self._call(entry, False, why, None)
        while self._wait and len(self._out) < self.width:
            entry = self._wait[0]
            if not alive(entry.owner):
                self._wait.popleft()
                continue                    # a closed window: nothing for it
            if entry.due > now:
                break                       # its pause runs: the order stays
            self._wait.popleft()
            if not self._send(entry, now):
                break                       # refused again: the others wait behind it
        while self._failed:                 # refused for good in this round
            entry, why = self._failed.popleft()
            n += self._call(entry, False, why, None)
        return n

    # ------------------------------------------------------------ inside
    def _size(self, client):
        origin = getattr(client, 'origin', None)
        if origin != self._origin:
            self._origin = origin
            self.width = width(origin or '')

    def _known_query(self, name) -> bool:
        if self._known is not None:
            return bool(self._known(name))
        from gui.guiMain.ui_access import has_query
        return has_query(name)

    def _send(self, entry, now: float = None) -> bool:
        """ True if the client took it; refused: back to the head of the queue with a pause, or failed """
        entry.tries += 1
        fnc = getattr(entry.client, 'query_async', None)
        real = 0
        if callable(fnc):
            from gui.guiMain.ui_access import transport
            try:
                real = int(transport(fnc, entry.name, entry.name, entry.args,
                                     lambda ok, error='', value=None, e=entry: self._answered(e, ok, error, value),
                                     owner=entry.key) or 0)
            except Exception as ex:     # noqa: BLE001 - CommandRefused (no connection) or a client refusing the owner
                if self._step_up(entry, str(ex)):
                    return True         # the dialog decides: sent again or done(False) - nothing waits behind it
                log_throttled(logger, logging.WARNING, ('ui_async_gate', entry.name),
                              f'GUI: query_async {entry.name!r}: {ex}')
                real = 0
        if real:
            entry.real = real
            self._out[entry.ticket] = entry
            self.stats['sent'] += 1
            return True
        if not self._known_query(entry.name):
            self._failed.append((entry, UNKNOWN.format(name=entry.name)))
            return True                     # nothing to wait for: the next one may go
        if entry.tries >= TRIES_MAX:
            self.stats['refused'] += 1
            self._failed.append((entry, REFUSED.format(name=entry.name, tries=entry.tries)))
            return True
        self.stats['retried'] += 1
        now = self._clock() if now is None else now
        entry.due = now + min(BACKOFF_MAX_S, BACKOFF_S * (2 ** (entry.tries - 1)))
        self._wait.appendleft(entry)
        return False

    def _answered(self, entry, ok, error, value):
        if self._out.get(entry.ticket) is entry:
            self._out.pop(entry.ticket, None)
        if not ok and entry.done is not None and self._lost_again(entry, error):
            return                      # the core dropped the result: asked again (P172 S5)
        if not ok and entry.done is not None and self._step_up(entry, error):
            return                      # the dialog decides: sent again with the same done, or done(refusal)
        self._call(entry, ok, error, value)

    def _lost_again(self, entry, error) -> bool:
        """ a reading query whose result the core dropped: back to the head of the queue with a pause; True if so """
        if not lost(error) or writes(entry.name) or entry.tries >= TRIES_MAX:
            return False
        self.stats['retried'] += 1
        entry.real = 0
        entry.due = self._clock() + min(BACKOFF_MAX_S, BACKOFF_S * (2 ** (entry.tries - 1)))
        self._wait.appendleft(entry)
        return True

    def _step_up(self, entry, error) -> bool:
        """ StepUpRequired: the step-up dialog (ui_access.ask_step_up, R70); True if it took the entry over """
        from gui.guiMain import ui_access
        needs, ask = getattr(ui_access, 'needs_step_up', None), getattr(ui_access, 'ask_step_up', None)
        if not (callable(needs) and callable(ask)) or not needs(error):
            return False
        if entry.done is None:
            return True                     # cancelled meanwhile: nothing to ask for

        def retry():
            if entry.done is None:
                return                      # cancelled while the dialog was open
            entry.tries, entry.due, entry.real = 0, 0.0, 0
            self._wait.appendleft(entry)    # out in the next pump, before the others

        def cancel():
            self._failed.append((entry, str(error)))
        try:
            shown = bool(ask(entry.owner, retry, cancel))
        except Exception as ex:             # noqa: BLE001 - no dialog: the refusal as it was
            logger.debug(f'GUI: step-up for {entry.name!r} not asked: {ex!r}')
            shown = False
        if not shown:
            self._failed.append((entry, str(error)))
        return True

    @staticmethod
    def _call(entry, ok, error, value) -> int:
        done, entry.done = entry.done, None
        if done is None or not alive(entry.owner):
            return 0
        if not ok and not getattr(done, 'logs_failure', False):
            # KOORDINATION P131: a failed answer in the log, once a minute per query - many windows drop it (a done
            # with logs_failure = True writes its own line)
            log_throttled(logger, logging.WARNING, ('ui_async_failed', entry.name),
                          f'GUI: query_async {entry.name!r} failed: {str(error or "-")[:FAILED_TEXT_MAX]}')
        try:
            done(ok, error, value)
        except Exception as ex:     # noqa: BLE001 - one window's fault never stops the others' answers
            logger.error(f'GUI: done of query_async {entry.name!r} failed: {ex!r}', exc_info=True)
        return 1

    def _cancel_real(self, entry):
        cancel = getattr(entry.client, 'cancel', None)
        if entry.real and callable(cancel):
            try:
                cancel(int(entry.real))
            except Exception as ex:     # noqa: BLE001 - the client is gone: its tickets with it
                log_throttled(logger, logging.WARNING, 'ui_async_gate_cancel', f'GUI: cancel: {ex}')

    def _burst(self):
        """ more queries at once than the client keeps open: name the owner that asked most (to find the window) """
        if len(self._wait) != 1:
            return                          # once per burst: when the first one has to wait
        owners = Counter(type(e.owner).__name__ for e in self._out.values())
        top, count = owners.most_common(1)[0] if owners else ('?', 0)
        log_throttled(logger, logging.INFO, ('ui_async_gate_burst', top),
                      f'GUI: query_async burst over {self.width} open at once - staggered; most from {top} '
                      f'({count}): {sorted(Counter(e.name for e in self._out.values()).items())[:8]}')
