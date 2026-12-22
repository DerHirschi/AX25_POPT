"""
ByteQueue: a bounded, locked byte buffer between two threads (pipe P3b, M7/S12).

put() never blocks and never grows past the limit: it takes what fits (partial=True) or all or nothing, and counts
what it dropped. The reader takes with get(). high()/low() give the hysteresis for back-pressure (RNR on at 100 %,
off under 50 %, AX25>CORE-10). Python >= 3.8.
"""
import threading

DEFAULT_LIMIT = 64 * 1024
LIMIT_MIN, LIMIT_MAX = 4 * 1024, 1024 * 1024


def clamp_limit(value) -> int:
    """ config value (bytes) -> 4 KiB .. 1 MiB, unreadable = 64 KiB """
    try:
        value = int(value)
    except (TypeError, ValueError):
        return DEFAULT_LIMIT
    return max(LIMIT_MIN, min(LIMIT_MAX, value))


class ByteQueue:
    def __init__(self, limit=DEFAULT_LIMIT):
        self._limit = clamp_limit(limit)
        self._buf = bytearray()
        self._lock = threading.Lock()
        self.dropped = 0          # bytes refused because the queue was full
        self.total_in = 0
        self.total_out = 0

    @property
    def limit(self) -> int:
        return self._limit

    def __len__(self) -> int:
        return len(self._buf)

    def room(self) -> int:
        with self._lock:
            return self._limit - len(self._buf)

    def put(self, data, partial=True) -> int:
        """ bytes taken. partial: as much as fits, the rest is dropped and counted; else all or nothing """
        if not data:
            return 0
        with self._lock:
            room = self._limit - len(self._buf)
            take = min(room, len(data)) if partial else (len(data) if len(data) <= room else 0)
            if take:
                self._buf += data[:take]
                self.total_in += take
            self.dropped += len(data) - take
            return take

    def count_dropped(self, n: int):
        """ bytes refused outside put() (line mode 'text' converts before it puts) """
        if n > 0:
            with self._lock:
                self.dropped += n

    def get(self, size=None) -> bytes:
        """ up to size bytes (None = all), b'' when empty """
        with self._lock:
            if size is None or size >= len(self._buf):
                out, self._buf = bytes(self._buf), bytearray()
            else:
                out = bytes(self._buf[:size])
                del self._buf[:size]
            self.total_out += len(out)
            return out

    def unget(self, data):
        """ put back in front what a writer could not take (keeps the order; may pass the limit by that much) """
        if not data:
            return
        with self._lock:
            self._buf[0:0] = data
            self.total_out -= len(data)

    def clear(self) -> int:
        with self._lock:
            n = len(self._buf)
            self._buf = bytearray()
            return n

    def high(self) -> bool:
        """ full: switch back-pressure on """
        return len(self._buf) >= self._limit

    def low(self) -> bool:
        """ under half: back-pressure may end """
        return len(self._buf) < self._limit // 2
