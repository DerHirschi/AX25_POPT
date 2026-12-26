"""
PRIO 98 (fern_gui.md §5.2a): the client side of a command whose end got lost on the net - "result unknown".

    book = PendingCalls()
    local, ends = book.sending('cfg.set')    # before the POST /gui/v1/call: a local id < 0, or 0: the book is
                                             # full of commands still waiting for an answer - do not send
    job = book.accepted(local, job_id)       # the answer {"ok": true, "job_id": n}: the id the caller gets (job_id,
                                             # or `local` if lost() ended it meanwhile)
    book.refused(local)                      # an error answer (§7): not queued, call gives 0, no job_done
    ends = book.no_answer(local)             # sent, no complete answer: [unknown job_done], call gives `local`
    book.done(job_id)                        # each job_done of the stream: True = deliver it, False = drop it
    ends = book.lost()                       # connection lost, resync, logout, close: the unknown job_done of
                                             # every open command

The client delivers the returned job_done fields to its own subscriptions as if they came from the core, in its
next delivery round, never inside call() (the caller registers its waiter only after call() returned). Every
command gets exactly one end (its real job_done or the unknown one); a real one after the unknown one is dropped.
The book never sends anything again: an unknown command could run twice (a second transmission). ok stays False in
the unknown job_done, so code that reads only ok never shows a success; the third state is the field 'unknown'.

len(book) counts the open commands, so an empty book is falsy: test it with `is not None`.

Tk-free, standard library only, any thread (Python >= 3.8).
"""
import collections
import itertools
import threading
import time

from cfg.logger_config import logger

RESULT_UNKNOWN = 'connection lost - result unknown'
MAX_OPEN = 64                   # open commands per client, sent or waiting for job_done (as ui_access.JOB_WAITERS_MAX):
                                # beyond, the oldest waiting one ends as unknown; all of them still sending: refused
ENDED_KEEP_S = 3600.0           # an id that ended as unknown: its late real job_done is dropped for this long
ENDED_MAX = 4096                # ... and at most this many ids (beyond, the oldest is forgotten: §5.2a limit)


def is_unknown(fields) -> bool:
    """ True for the job_done of a command whose result is unknown (§5.2a) """
    return isinstance(fields, dict) and fields.get('unknown') is True


def unknown_job_done(job_id: int, name: str) -> dict:
    return {'id': int(job_id), 'name': str(name), 'ok': False, 'error': RESULT_UNKNOWN, 'unknown': True}


class PendingCalls:
    def __init__(self, max_open: int = MAX_OPEN, clock=time.monotonic):
        self._lock = threading.Lock()
        self._max = max(1, int(max_open))
        self._clock = clock
        self._local_ids = itertools.count(1)
        self._sending = {}                          # local id (< 0) -> name: POST sent, no answer yet
        self._open = collections.OrderedDict()      # job id (> 0) or local id (< 0) -> name: waiting for job_done
        self._ended = collections.OrderedDict()     # job id -> time it ended as unknown: its late job_done is dropped

    def __len__(self):
        with self._lock:
            return len(self._sending) + len(self._open)

    def sending(self, name: str) -> tuple:
        """ before the POST: (local id < 0, [unknown job_done of the oldest waiting command if the book was full]);
        (0, []) if all MAX_OPEN are still being sent (no answer yet): refused, do not send (CORE-62) """
        with self._lock:
            if len(self._sending) >= self._max:
                return 0, []
            local = -next(self._local_ids)
            self._sending[local] = str(name)
            return local, self._trim()

    def accepted(self, local: int, job_id: int) -> int:
        """ the core queued it: from now on its job_done ends it """
        with self._lock:
            name = self._sending.pop(local, None)
            if name is None:                        # already ended by lost() under its local id: the caller waits
                self._mark_ended(int(job_id))       # on that id, the real job_done is dropped
                return local
            self._open[int(job_id)] = name
            return int(job_id)

    def refused(self, local: int):
        """ an error answer (§7): the command was not queued, it gets no job_done """
        with self._lock:
            self._sending.pop(local, None)

    def no_answer(self, local: int) -> list:
        """ sent, no complete answer: its unknown job_done, under the local id (the caller gets that id) """
        with self._lock:
            name = self._sending.pop(local, None)
            return [] if name is None else [unknown_job_done(local, name)]

    def done(self, job_id) -> bool:
        """ a job_done of the stream: True = it ends an open command (deliver it), False = no open command """
        if isinstance(job_id, bool):
            return False
        try:
            job_id = int(job_id)
        except (TypeError, ValueError):
            return False
        with self._lock:
            if self._open.pop(job_id, None) is not None:
                return True
            self._expire()
            if self._ended.pop(job_id, None) is not None:
                logger.debug(f'call_book: job_done {job_id} after its unknown end, dropped')
                return False
            return True                             # not sent by this book (another way): pass it on unchanged

    def lost(self) -> list:
        """ connection lost, resync, logout, close: every open command ends as unknown, exactly once """
        with self._lock:
            ends = [unknown_job_done(job, name) for job, name in self._open.items()]
            ends += [unknown_job_done(local, name) for local, name in self._sending.items()]
            for job in self._open:
                if job > 0:
                    self._mark_ended(job)
            self._open.clear()
            self._sending.clear()
            return ends

    # -- under the lock
    def _trim(self) -> list:
        ends = []
        while len(self._sending) + len(self._open) > self._max and self._open:
            job, name = self._open.popitem(last=False)
            if job > 0:
                self._mark_ended(job)
            ends.append(unknown_job_done(job, name))
        return ends

    def _mark_ended(self, job: int):
        self._ended[job] = self._clock()
        self._ended.move_to_end(job)
        self._expire()
        while len(self._ended) > ENDED_MAX:
            self._ended.popitem(last=False)

    def _expire(self):
        until = self._clock() - ENDED_KEEP_S
        while self._ended:
            job, ts = next(iter(self._ended.items()))
            if ts > until:
                break
            self._ended.popitem(last=False)
