"""
TNC2-EMU: read-only tap of the hostmode traffic (PRIO 35d), for the TNC terminal window ("watch host mode").

Off unless the window switches it on (TNC2EMUPort.start_host_tap). Only bytes the port exchanges while the
session is in host mode are copied: client -> TNC ('in') and TNC -> client ('out'). The copy lives in memory
only: never in a log or a file (host mode data can hold the texts of users), bounded (oldest chunks go first,
counted), and cleared when the window stops the tap. The tap never changes what the port sends or receives.

Thread rule: put() in the port thread, take()/stop() in the GUI thread; one lock.
"""
import threading
from collections import deque

from .host_const import IN, OUT  # noqa: F401 (R62: for the terminal window without the tap)

MAX_BYTES = 64 * 1024           # pending copy at most (both directions); the window takes it every 50 ms


class HostTap:
    def __init__(self, max_bytes: int = MAX_BYTES):
        self.max_bytes = int(max_bytes)
        self._lock = threading.Lock()
        self._chunks = deque()
        self._size = 0
        self.dropped = 0            # bytes lost because the window did not take them in time
        self.stopped = False

    def put(self, direction: str, data: bytes):
        """ port thread: copy of what went through (never blocks the port for long) """
        if not data or self.stopped:
            return
        data = bytes(data)
        with self._lock:
            self._chunks.append((direction, data))
            self._size += len(data)
            while self._size > self.max_bytes and self._chunks:
                _direction, old = self._chunks.popleft()
                self._size -= len(old)
                self.dropped += len(old)

    def take(self) -> list:
        """ GUI thread: [(direction, bytes)] since the last call """
        with self._lock:
            chunks = list(self._chunks)
            self._chunks.clear()
            self._size = 0
        return chunks

    def stop(self):
        """ GUI thread: no more copies, forget what is pending """
        with self._lock:
            self.stopped = True
            self._chunks.clear()
            self._size = 0
