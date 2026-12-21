"""
Backend interface of the pipe tool (P3b §3). One backend = one local end of a pipe (file, socket, serial device).

The loop (S4) or the pipe (S6) calls it, never the port thread:
    open()              start without blocking; state 'starting' -> 'up' (or 'waiting'/'error')
    fileno()            for the selector; None = timer backend (file, serial reader thread)
    read(room)          data from the backend for AX.25, at most room bytes (back-pressure: room 0 = do not read)
    write(data) -> int  takes what goes without blocking; the caller keeps the rest
    tick(now)           timers: polling, reconnect, timeouts
    close()             every resource on its own, never raises
State for PipeManager.status(): state, last_error, since. Python >= 3.8.
"""
import time

STATES = ('off', 'starting', 'up', 'waiting', 'error')


def _no_wake():
    return None


class Backend:
    kind = ''

    def __init__(self, clock=time.time):
        self._clock = clock
        self.state = 'off'
        self.last_error = ''
        self.since = 0.0
        self._wake = _no_wake

    def set_wake(self, fnc):
        """ PipeLoop.add: a thread of the backend (serial reader) calls it when data came """
        self._wake = fnc if callable(fnc) else _no_wake

    def _set_state(self, state, error=''):
        if state != self.state:
            self.state = state
            self.since = self._clock()
        if error:
            self.last_error = str(error)[:200]

    def open(self):
        raise NotImplementedError

    def fileno(self):
        return None

    def read(self, room: int) -> bytes:
        return b''

    def write(self, data: bytes) -> int:
        raise NotImplementedError

    def tick(self, now=None):
        return None

    def close(self):
        self._set_state('off')


BACKOFF_S = (2, 4, 8, 16, 30, 60)


class Backoff:
    """ wait before the next attempt: 2, 4, 8, 16, 30, 60, 60 ... s (P3b §5); reset() after a success """
    def __init__(self, steps=BACKOFF_S):
        self._steps = tuple(steps)
        self._n = 0
        self.due = 0.0

    def fail(self, now) -> float:
        wait = self._steps[min(self._n, len(self._steps) - 1)]
        self._n += 1
        self.due = now + wait
        return wait

    def reset(self):
        self._n = 0
        self.due = 0.0

    @property
    def attempts(self) -> int:
        return self._n
