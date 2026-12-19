"""
Bounded, thread safe buffers for the core.

The core runs without a GUI (headless/server). Buffers that are only drained
by a consumer (GUI monitor, remote monitor) must not grow without limit while
nobody reads them. BoundedBuffer keeps the newest entries and counts what it
had to drop.

The read/write API is a subset of classes.CLbuffers.ListBuffer, so it can be
used as a drop-in replacement where only these methods are used.
No Tk dependency, stdlib only (Python >= 3.8).
"""
from collections import deque
from threading import RLock


class BoundedBuffer:
    """ Thread locked FIFO with a maximum length; oldest entries are dropped """
    def __init__(self, maxlen: int):
        if maxlen < 1:
            raise ValueError('maxlen must be >= 1')
        self._buffer  = deque(maxlen=int(maxlen))
        self._lock    = RLock()
        self._dropped = 0

    # == Write
    def buffer_write(self, data):
        with self._lock:
            if len(self._buffer) == self._buffer.maxlen:
                self._dropped += 1
            self._buffer.append(data)

    # == Read
    @property
    def buffer_read(self):
        with self._lock:
            if not self._buffer:
                return None
            return self._buffer.popleft()

    def buffer_read_n(self, n: int):
        """ Same contract as ListBuffer.buffer_read_n(): None if empty """
        with self._lock:
            if not self._buffer:
                return None
            n   = min(max(int(n), 0), len(self._buffer))
            ret = [self._buffer.popleft() for _ in range(n)]
            return ret

    def buffer_read_all(self):
        with self._lock:
            ret = list(self._buffer)
            self._buffer.clear()
            return ret

    def buffer_clear(self):
        with self._lock:
            self._buffer.clear()

    @property
    def buffer_get(self):
        with self._lock:
            return list(self._buffer)

    # == State
    @property
    def is_empty(self):
        with self._lock:
            return not self._buffer

    @property
    def length(self):
        with self._lock:
            return len(self._buffer)

    @property
    def maxlen(self):
        return self._buffer.maxlen

    def get_dropped(self, reset=False):
        """ Number of entries dropped because the buffer was full """
        with self._lock:
            ret = self._dropped
            if reset:
                self._dropped = 0
            return ret
