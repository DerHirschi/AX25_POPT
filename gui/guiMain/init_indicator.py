"""
Init symbol of the icon bar (user 22.12., KOORDINATION>GUI-117): on while anything initialises (start, port
re-init ...), off only when ALL of them are done and nothing started again for OFF_DELAY seconds - no flicker
between single ports. Counts instead of on/off; an end without a begin is ignored (never below 0).
Tk-free; begin()/end() may come from any thread, busy() is asked by the icon bar in the Tk thread.
"""
import threading
import time

OFF_DELAY = 1.5         # s without a running init before the symbol goes off (internal setting)


class InitIndicator:
    def __init__(self, off_delay: float = OFF_DELAY, clock=time.monotonic):
        self._lock = threading.Lock()
        self._running = 0
        self._last_end = None           # clock time the last init ended
        self._off_delay = float(off_delay)
        self._clock = clock

    def begin(self):
        with self._lock:
            self._running += 1

    def end(self):
        with self._lock:
            if self._running > 0:
                self._running -= 1
            self._last_end = self._clock()

    @property
    def running(self) -> int:
        return self._running

    def busy(self) -> bool:
        """ True: show the symbol (an init runs, or the last ended less than off_delay ago) """
        with self._lock:
            if self._running:
                return True
            return self._last_end is not None and self._clock() - self._last_end < self._off_delay
