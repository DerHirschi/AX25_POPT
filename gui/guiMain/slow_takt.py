"""
KOORDINATION>GUI-191/192 (R59): one beat for the slow queries of a GUI process. The core takes at most
MAX_OPEN_QUERIES open queries of a client (core/ui_port/clients.py: a further one is refused, 'too many open
queries') and keeps at most RESULTS_WAITING_MAX unread results per subscription (core/ui_port/events.py: a further
one comes as ok=False 'result not delivered ...'). Both bounds hold for all windows of the process together, so
three windows that ask at once lost an answer. The beat sends at most as many slow queries as both bounds allow
and lets the others wait, first in first out:

    takt = SlowTakt(collector.result_waiters)       # the main window's collector keeps one (ui_events_tk)
    ticket, why = takt.ask(owner, name, send, done)  # send() -> job id (or raises); done(ok, error, result)
    takt.pump()                                     # every round of the Tk tasker (collector.drain)
    takt.forget(owner)                              # a closed window: its waiting queries leave the queue

Rules:
  * Busy ('too many open queries' / 'too many queries') and a lost result ('result not delivered') go back to the
    head of the queue, at most TRIES_MAX times with a doubling pause (BACKOFF_S .. BACKOFF_MAX_S); then done gets
    ok=False and the reason, so the window shows why (no silent gap). A query that writes (a WRITE_VERBS word in
    its name) is not sent again after a lost result - it ran already.
  * Order: sent in the order asked; the answers of one owner reach it in that order too.
  * An owner that is a widget and no longer exists gets nothing: its entries are dropped, no done on a dead widget.
  * No lock, no wait: everything runs in the Tk thread (ask, the job_done of the collector, pump).
Tk-free, standard library only (Python >= 3.8).
"""
import itertools
import logging
import time
from collections import deque

from cfg.log_helpers import log_throttled
from cfg.logger_config import logger

TRIES_MAX = 6               # sends of one query (busy or lost result), then it ends with its reason
BACKOFF_S = 0.1             # pause before the next try, doubled each time ...
BACKOFF_MAX_S = 2.0         # ... up to this
ANSWER_MAX_S = 60.0         # a sent query without job_done by then is given up (its job_done got lost: resync)
WAIT_MAX = 64               # queries waiting to be sent; a further one is refused at once
BUSY = ('too many open queries', 'too many queries')     # the core's M3 refusals (core/ui_port/clients.py)
LOST = 'result not delivered'                           # core/ui_port/events.py (RESULTS_WAITING_MAX)
WRITE_VERBS = ('save', 'set', 'apply', 'delete', 'add', 'put', 'send', 'clear', 'write', 'drop')   # in the name:
                            # a slow query that changes data (bbs.msg_save ...) - after a lost result not sent again
GONE = 'no answer from the core within {:.0f} s'
TICKET_BASE = 1 << 40       # a ticket of a waiting query: positive, never a job id of the core


KEEP_FOR_TK = 1             # S3.4b point 7: open places the beat leaves to the Tk thread's own (job) queries


def width(origin: str = '') -> int:
    """ slow queries on their way at once: what both bounds of the core allow for a client of this origin (read,
    not copied), less KEEP_FOR_TK - the job queries of the Tk thread share the open places with them; a full beat
    refused them at start-up ('channel: too many open queries', live log R65). Unknown origin: the smallest bound """
    from core.ui_port import clients
    from core.ui_port.events import RESULTS_WAITING_MAX
    by_origin = getattr(clients, 'MAX_OPEN_QUERIES_BY_ORIGIN', {})
    open_max = by_origin.get(origin, clients.MAX_OPEN_QUERIES)
    return max(1, min(int(open_max) - KEEP_FOR_TK, int(RESULTS_WAITING_MAX)))


def is_busy(reason: str) -> bool:
    return str(reason).endswith(BUSY)


def lost(error) -> bool:
    """ the core dropped the result (RESULTS_WAITING_MAX) - locally the plain text, over the net with the class in
    front ('JobFailed: result not delivered ...', net client _error_text): both count (P172 S5) """
    text = str(error or '')
    return text.startswith(LOST) or text.split(': ', 1)[-1].startswith(LOST)


def writes(name: str) -> bool:
    """ the slow query changes data (its name says so): its lost result must not make it run twice """
    verb = str(name).split('.', 1)[-1]
    return any(word in verb for word in WRITE_VERBS)


def alive(owner) -> bool:
    """ a widget that is gone (destroyed window: winfo_exists() 0, or TclError) is not; anything else is - also
    a stand-in whose winfo_exists() gives no Tk answer (not an int) """
    exists = getattr(owner, 'winfo_exists', None)
    if not callable(exists):
        return True
    try:
        answer = exists()
    except Exception:       # noqa: BLE001 - TclError of a destroyed widget, or no Tk any more
        return False
    return bool(answer) if isinstance(answer, int) else True


class _Entry:
    __slots__ = ('ticket', 'owner', 'name', 'send', 'done', 'tries', 'due', 'job', 'sent_at', 'answer', 'resend')

    def __init__(self, ticket, owner, name, send, done):
        self.ticket, self.owner, self.name, self.send, self.done = ticket, owner, name, send, done
        self.tries, self.due, self.job, self.sent_at, self.answer = 0, 0.0, 0, 0.0, None
        self.resend = not writes(name)


class SlowTakt:
    def __init__(self, waiters: dict, clock=time.monotonic):
        self._waiters = waiters             # the collector's result_waiters: job id -> done(ok, error, result)
        self._clock = clock
        self._wait = deque()                # not sent yet, first in first out
        self._out = {}                      # job id -> entry on its way
        self._order = {}                    # id(owner) -> deque of the owner's entries in the order asked
        self._tickets = itertools.count(TICKET_BASE)
        self.width = width()                # the smallest bound until the client is known (size_for)

    def size_for(self, origin: str):
        """ the client of the queries is known (collector.results_of): its origin's bound (S3.4c: local 4, net 2) """
        self.width = width(origin)

    def __repr__(self):
        return f'SlowTakt(waiting={len(self._wait)}, out={len(self._out)}/{self.width})'

    @property
    def waiting(self) -> int:
        return len(self._wait)

    @property
    def out(self) -> int:
        return len(self._out)

    # ------------------------------------------------------------ the window's side
    def ask(self, owner, name: str, send, done) -> tuple:
        """ (job id or ticket, '') - done comes later; (0, reason) refused at once (done is not called then) """
        if not self._wait and len(self._out) < self.width:
            job, why = self._try(send)
            if job:
                entry = self._entry(owner, name, send, done)
                entry.tries = 1
                self._sent(entry, job)
                return job, ''
            if not is_busy(why):
                return 0, why
            entry = self._entry(owner, name, send, done)
            entry.tries = 1
            self._back(entry, why)
            return entry.ticket, ''
        if len(self._wait) >= WAIT_MAX:
            return 0, f'{name}: {len(self._wait)} queries wait already'
        entry = self._entry(owner, name, send, done)
        self._wait.append(entry)
        self.pump()
        return entry.ticket, ''

    def forget(self, owner):
        """ the owner closes: its waiting queries leave the queue, an answer on its way is dropped when it comes """
        key = id(owner)
        self._wait = deque(e for e in self._wait if e.owner is not owner)
        for entry in self._order.pop(key, ()):
            entry.owner, entry.done = None, None
        for entry in self._out.values():
            if entry.owner is owner:
                entry.owner, entry.done = None, None

    def fail_all(self, text: str):
        """ the client is gone (KOORDINATION, R67 GUI-2 hunt; the same rule as core LocalClient.close, CORE-120):
        every query waiting or on its way ends with exactly one done(False, text, None), in the order each owner
        asked, only to owners that still exist; then the beat is empty and a late job_done finds no waiter """
        entries = list(self._wait) + list(self._out.values())
        for job in list(self._out):
            self._waiters.pop(job, None)
        self._wait.clear()
        self._out.clear()
        for entry in entries:
            if entry.answer is None:
                entry.answer = (False, str(text), None)
        for owner in {id(e.owner): e.owner for e in entries if e.owner is not None}.values():
            self._deliver(owner)
        self._order.clear()

    def clear(self):
        """ the collector closes: nothing waits any more, no done comes """
        for job in list(self._out):
            self._waiters.pop(job, None)
        self._wait.clear()
        self._out.clear()
        self._order.clear()

    # ------------------------------------------------------------ the beat
    def pump(self, now: float = None):
        """ Tk thread, every round: answers overdue are given up, waiting queries go out while there is room """
        now = self._clock() if now is None else now
        for job, entry in list(self._out.items()):
            if now - entry.sent_at > ANSWER_MAX_S:
                self._out.pop(job, None)
                self._waiters.pop(job, None)
                self._finish(entry, False, GONE.format(ANSWER_MAX_S), None)
        while self._wait and len(self._out) < self.width:
            entry = self._wait[0]
            if entry.owner is None or not alive(entry.owner):
                self._wait.popleft()
                self._drop(entry)
                continue
            if entry.due > now:
                break                       # its pause runs: the order stays, the others wait behind it
            self._wait.popleft()
            entry.tries += 1
            job, why = self._try(entry.send)
            if job:
                self._sent(entry, job)
            elif is_busy(why):
                self._back(entry, why)
                break
            else:
                self._finish(entry, False, why, None)

    # ------------------------------------------------------------ internal
    def _entry(self, owner, name, send, done) -> _Entry:
        entry = _Entry(next(self._tickets), owner, name, send, done)
        self._order.setdefault(id(owner), deque()).append(entry)
        return entry

    @staticmethod
    def _try(send) -> tuple:
        try:
            return int(send() or 0), ''
        except Exception as ex:         # noqa: BLE001 - CommandRefused, QueryTimeout, JobFailed: its reason
            return 0, str(ex) or type(ex).__name__

    def _sent(self, entry, job):
        entry.job, entry.sent_at = job, self._clock()
        self._out[job] = entry
        self._waiters[job] = lambda ok, error, result, _e=entry: self._answered(_e, ok, error, result)

    def _back(self, entry, why):
        """ busy or lost: once more at the head of the queue after a pause, or the end with its reason """
        if entry.tries >= TRIES_MAX:
            self._finish(entry, False, f'{why} (given up after {entry.tries} tries)', None)
            return
        entry.due = self._clock() + min(BACKOFF_MAX_S, BACKOFF_S * (2 ** (entry.tries - 1)))
        self._wait.appendleft(entry)

    def _answered(self, entry, ok, error, result):
        """ the collector's job_done of a sent query """
        self._out.pop(entry.job, None)
        if not ok and lost(error) and entry.resend and entry.owner is not None:
            self._back(entry, error)
        else:
            self._finish(entry, ok, error, result)
        self.pump()

    def _finish(self, entry, ok, error, result):
        entry.answer = (bool(ok), str(error or ''), result)
        self._deliver(entry.owner)

    def _drop(self, entry):
        entry.answer, entry.done = (False, '', None), None
        self._deliver(entry.owner)

    def _deliver(self, owner):
        """ the answers of one owner in the order it asked: the first ones that are there """
        if owner is None:
            return
        line = self._order.get(id(owner))
        while line and line[0].answer is not None:
            entry = line.popleft()
            done, entry.done = entry.done, None
            if done is None or not alive(owner):
                continue
            try:
                done(*entry.answer)
            except Exception as ex:     # noqa: BLE001 - one window's error must not stop the others' answers
                log_throttled(logger, logging.ERROR, ('slow_takt_done', entry.name),
                              f'GUI: the answer of {entry.name!r} failed in its window: {ex}', exc_info=True)
        if line is not None and not line:
            self._order.pop(id(owner), None)
