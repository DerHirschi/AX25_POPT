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


class Backend:
    kind = ''

    def __init__(self, clock=time.time):
        self._clock = clock
        self.state = 'off'
        self.last_error = ''
        self.since = 0.0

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
