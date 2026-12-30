"""
S3.4c (fern_gui.md §5.1a): the client side of query_async - a ticket book shared by LocalClient and NetClient.

    book = AsyncTickets(max_open=32)
    ticket = book.new('channel', done, owner='win7', deadline_s=0.5)     # 0: the book is full
    book.answer(ticket, ok, error, value)          # any thread (job thread, network thread)
    book.bind_job(ticket, job_id); book.answer_job(job_id, ok, error, value)   # NetClient: job_done by its id
    book.cancel(ticket); book.cancel_owner('win7')  # no done after that, a late answer is dropped
    book.on_give_up(ticket, fnc)                    # LocalClient: fnc() when the ticket ends without its answer
                                                    # (deadline, cancel, close) - frees the core's place (R69)
    book.fail_all('no connection to the core')      # connection lost, resync, logout
    book.poll()                                     # the GUI's fetch tick: the due done(ok, error, value) calls

done runs only inside poll(), in the thread that calls it (the Tk thread), exactly once per ticket unless it was
cancelled; an exception of done is logged, never raised. Order per name, head of the queue: a newer answer of a
name waits until the older tickets of that name are done or past their deadline (then done(False, 'timeout')), so
an older answer never overwrites a newer one; other names do not wait. owner is a key (str or int), never a window.

Tk-free, standard library only (Python >= 3.8).
"""
import collections
import itertools
import threading
import time

from cfg.logger_config import logger

TIMEOUT_TEXT = 'timeout'
NO_CONNECTION = 'no connection to the core'


class _Ticket:
    __slots__ = ('no', 'name', 'done', 'owner', 'until', 'answer', 'job_id', 'give_up')

    def __init__(self, no, name, done, owner, until):
        self.no, self.name, self.done, self.owner, self.until = no, name, done, owner, until
        self.answer = None              # (ok, error, value) once it came
        self.job_id = 0
        self.give_up = None             # fnc() when it ends without its answer (on_give_up)


class AsyncTickets:
    def __init__(self, max_open: int, clock=time.monotonic):
        self.max_open = int(max_open)
        self._clock = clock
        self._lock = threading.Lock()
        self._numbers = itertools.count(1)
        self._tickets = {}                              # no -> _Ticket (open: not yet delivered nor cancelled)
        self._by_name = collections.defaultdict(collections.deque)     # name -> ticket numbers in their order
        self._by_job = {}                               # job id -> ticket number (NetClient)

    def __len__(self):
        with self._lock:
            return len(self._tickets)

    def new(self, name: str, done, owner=None, deadline_s: float = 10.0, reserve_free: int = 0) -> int:
        """ a ticket (> 0), or 0 when max_open tickets are open - or max_open - reserve_free (PRIO 200: places kept
        for small queries, the NetClient) """
        if not callable(done):
            raise TypeError('done must be callable')
        if owner is not None and type(owner) not in (str, int):
            raise TypeError('owner must be a key (str or int), not a window')
        with self._lock:
            if len(self._tickets) >= self.max_open - max(0, int(reserve_free)):
                return 0
            no = next(self._numbers)
            self._tickets[no] = _Ticket(no, str(name), done, owner, self._clock() + float(deadline_s))
            self._by_name[str(name)].append(no)
            return no

    def drop(self, ticket: int):
        """ a ticket refused at once (query_async returned 0): gone without done """
        self.cancel(ticket)

    def on_give_up(self, ticket: int, fnc):
        """ fnc() once, outside the book's lock, when the ticket ends without the core's answer: past its deadline,
        cancelled, failed by fail_all or cleared (R69: the LocalClient frees the core's place, queries.give_up). A
        ticket that is gone or answered already: nothing """
        with self._lock:
            t = self._tickets.get(ticket)
            if t is not None and t.answer is None:
                t.give_up = fnc

    @staticmethod
    def _give_up(tickets):
        for t in tickets:
            fnc, t.give_up = t.give_up, None
            if fnc is None:
                continue
            try:
                fnc()
            except Exception as ex:     # noqa: BLE001  the core frees the place when the job ends: only logged
                logger.warning(f"UI query_async: give up of '{t.name}' failed: {ex!r}")

    def answer(self, ticket: int, ok: bool, error: str = '', value=None):
        """ the answer of a ticket (any thread); the first one counts, one of an unknown ticket is dropped """
        with self._lock:
            t = self._tickets.get(ticket)
            if t is not None and t.answer is None:
                t.answer = (bool(ok), str(error or ''), value if ok else None)
                t.give_up = None        # the core answered: its place is free

    def bind_job(self, ticket: int, job_id: int):
        with self._lock:
            t = self._tickets.get(ticket)
            if t is not None and job_id:
                t.job_id = job_id
                self._by_job[job_id] = ticket

    def rebind_job(self, ticket: int, old_id: int, new_id: int) -> bool:
        """ WEB-151 (CORE>WEB-19): the ticket hanging on job old_id moves to job new_id (a slow query asked again
        after its result transfer was gone); the old job hits no ticket any more. False and nothing changed when
        the ticket does not hang on old_id or new_id is bound to another ticket (job ids start again after a core
        restart, P151-6) """
        with self._lock:
            t = self._tickets.get(ticket)
            if t is None or not old_id or not new_id or t.job_id != old_id or self._by_job.get(old_id) != ticket:
                return False
            other = self._by_job.get(new_id)
            if other is not None and other != ticket:
                return False
            del self._by_job[old_id]
            t.job_id = new_id
            self._by_job[new_id] = ticket
            return True

    def answer_job(self, job_id: int, ok: bool, error: str = '', value=None) -> bool:
        """ job_done of the stream: True if it belonged to an open ticket """
        with self._lock:
            ticket = self._by_job.pop(job_id, None)
        if ticket is None:
            return False
        self.answer(ticket, ok, error, value)
        return True

    def cancel(self, ticket: int):
        with self._lock:
            gone = [self._remove(ticket)]
        self._give_up([t for t in gone if t is not None])

    def cancel_owner(self, owner):
        with self._lock:
            gone = [self._remove(no) for no in [no for no, t in self._tickets.items() if t.owner == owner]]
        self._give_up([t for t in gone if t is not None])

    def fail_all(self, text: str = NO_CONNECTION):
        """ every open ticket without an answer ends with done(False, text) at the next poll; the job ids are
        forgotten, a later job_done finds no ticket """
        with self._lock:
            gone = []
            for t in self._tickets.values():
                if t.answer is None:
                    t.answer = (False, str(text), None)
                    gone.append(t)
            self._by_job.clear()
        self._give_up(gone)

    def clear(self):
        """ the client closes: all tickets gone, no done """
        with self._lock:
            gone = list(self._tickets.values())
            self._tickets.clear()
            self._by_name.clear()
            self._by_job.clear()
        self._give_up(gone)

    def _remove(self, no):
        """ under _lock """
        t = self._tickets.pop(no, None)
        if t is None:
            return None
        q = self._by_name.get(t.name)
        if q is not None:
            try:
                q.remove(no)
            except ValueError:      # not queued under its name any more: nothing to take off
                pass
            if not q:
                del self._by_name[t.name]
        if t.job_id:
            self._by_job.pop(t.job_id, None)
        return t

    def poll(self, now: float = None) -> int:
        """ calls the due done in this thread; the number called """
        now = self._clock() if now is None else now
        due, expired = [], []
        with self._lock:
            for name in list(self._by_name):
                q = self._by_name[name]
                while q:
                    t = self._tickets[q[0]]
                    if t.answer is None:
                        if now < t.until:
                            break
                        t.answer = (False, TIMEOUT_TEXT, None)
                        expired.append(t)
                    self._remove(t.no)
                    due.append(t)
        self._give_up(expired)
        due.sort(key=lambda t: t.no)
        for t in due:
            ok, error, value = t.answer
            try:
                t.done(ok, error, value)
            except Exception as ex:     # the window's fault: logged, the other tickets go on
                logger.error(f"UI query_async: done of '{t.name}' failed: {ex!r}", exc_info=True)
        return len(due)
