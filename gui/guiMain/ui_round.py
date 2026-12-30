"""
PRIO 98 (200 ms bar, R67): a query a window reads in every round of its loop (schema.state every 2 s, dama.ports,
ft.rows every second, sched.plan) - the Tk thread waited a round trip for it each time over a network.

    q = RoundQuery(owner, 'ft.rows', on_answer=None)   # owner: the window (its main window's client answers)
    q.get()             # the first read waits (core_query) - one wait per open; every later read gives the last
                        # answer at once and asks again over query_async (one ticket on the way at most)
    RoundQuery(owner, 'ft.rows', first_async=True)  # A15 (N165, R83): the first read waits neither - it gives
                        # None (no answer yet) and asks over query_async; on_answer / the next get() bring it
    q.error             # '' or the text of the last failed answer (refused, timeout, connection gone)
    q.close()           # the window closes: the ticket on the way is cancelled, no done after that

The answer of a round follows in a later collector round; on_answer(value) is called then (the window may draw it
at once), the next get() gives it anyway. A round's answer is thawed (plain dicts and lists); a failed answer
gives None (as core_query did) and its text in error.
A ticket without its done after REFRESH_MAX_S (a lost done) is replaced by a new one. Without query_async (no
client, a client or fake without it, refused at once) every get() waits as before.
ask: optional, the waiting read (default ui_access.core_query); it may raise (the caller's old error path).
Tk thread only; standard library only, Python >= 3.8.
"""
import time

from core.ui_port.plain import thaw
from gui.guiMain import ui_access

REFRESH_MAX_S = 15.0        # a ticket still without its done after this: asked again


class RoundQuery:
    def __init__(self, owner, name: str, on_answer=None, ask=None, clock=time.monotonic, first_async: bool = False,
                 **args):
        self._owner, self.name, self._args = owner, name, dict(args)
        self._first_async = bool(first_async)
        self._on_answer, self._clock = on_answer, clock
        self._ask = ask if ask is not None else (lambda: ui_access.core_query(owner, name, **self._args))
        self._read = False          # the first (waiting) read done
        self._value = None
        self.error = ''
        self._ticket = 0
        self._sent = 0.0
        self._closed = False
        self.waited = 0             # waiting reads (tests, measurement)
        self.sent = 0               # query_async rounds sent
        self.logs_failure = False   # P131: True - the window logs a failure (self.error) itself, the async gate not

    def get(self):
        if self._closed:
            return self._value
        if not self._read:
            if self._first_async and self._send(self._clock()):
                self._read = True   # A15: no waiting read - None until the first answer (on_answer, next get)
                return self._value
            return self._wait()
        now = self._clock()
        if self._ticket and now - self._sent < REFRESH_MAX_S:
            return self._value      # this round's answer is still on the way: the last one
        self._cancel()
        if self._send(now):
            return self._value
        return self._wait()         # no query_async: as before

    def start(self) -> bool:
        """ A15: with first_async the first ask goes out now, without a read (several rounds of one window asked
        together, not one after the other); True if sent """
        if self._closed or self._read or not self._first_async or not self._send(self._clock()):
            return False
        self._read = True
        return True

    def _wait(self):
        self.waited += 1
        self._value = self._ask()   # may raise: the caller's error path, the next get() waits again
        self.error = ''
        self._read = True
        return self._value

    def _send(self, now) -> bool:
        if self._owner is None:
            return False
        ticket, answered = [0], [False]

        def done(ok, error, value):
            if self._closed or (ticket[0] and ticket[0] != self._ticket):
                return              # closed, or an old ticket replaced after a lost done
            answered[0] = True
            self._ticket = 0
            self._value = thaw(value) if ok else None     # plain dicts and lists, as a network client
            self.error = '' if ok else str(error or 'failed')
            if self._on_answer is not None:
                self._on_answer(self._value)
        done.logs_failure = self.logs_failure       # P131: the window logs .error itself - the gate says nothing
        try:
            ticket[0] = int(ui_access.core_query_async(self._owner, self.name, done, **self._args) or 0)
        except Exception:       # noqa: BLE001 - a client refusing the owner: asked the old way
            ticket[0] = 0
        if not ticket[0]:
            return False
        self.sent += 1
        if not answered[0]:         # done never runs inside query_async (S3.4c); if a fake does, nothing waits
            self._ticket, self._sent = ticket[0], now
        return True

    def _cancel(self):
        if self._ticket:
            ui_access.core_query_cancel(self._owner, self._ticket)
            self._ticket = 0

    def close(self):
        self._cancel()
        self._closed = True
