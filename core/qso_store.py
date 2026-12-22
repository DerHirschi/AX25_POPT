"""
QSO store: keeps the QSO text of connections while no GUI is attached.

Without a GUI nobody drains conn.rx_tx_buf_guiData. A connection is only
cleaned up when that buffer is empty (AX25Conn.conn_cleanup()), so headless
connections were never removed. The core tasker drains the buffers into this
store instead. Each connection gets a ring of recent entries, limited in bytes,
so a later remote GUI can show the last part of a QSO.

No Tk dependency, stdlib only (Python >= 3.8).
"""
import time
from collections import deque
from threading import RLock

QSO_STORE_MAX_BYTES = 64 * 1024     # per connection
QSO_STORE_MAX_CONN  = 100           # closed connections kept (oldest dropped)
# entries per connection: the byte limit counts payload only; many tiny entries (one per frame or keystroke) cost
# ~100 B each in tuple and time stamp. Soak R39: 18 000 entries in 90 min, worst case 64 Ki per ring x 100 rings.
QSO_STORE_MAX_ENTRIES = 2048


def _entry_len(data):
    try:
        return len(data)
    except TypeError:
        return 0


class _QsoRing:
    def __init__(self, max_bytes: int, max_entries: int = QSO_STORE_MAX_ENTRIES):
        self.max_bytes = max_bytes
        self.max_entries = max(1, int(max_entries))
        self.entries   = deque()
        self.n_bytes   = 0
        self.last_upd  = time.time()

    def add(self, tag, data):
        size = _entry_len(data)
        self.entries.append((time.time(), tag, data))
        self.n_bytes += size
        while len(self.entries) > 1 and (self.n_bytes > self.max_bytes or len(self.entries) > self.max_entries):
            _t, _tag, old = self.entries.popleft()
            self.n_bytes -= _entry_len(old)
        self.last_upd = time.time()


class QsoStore:
    """ Ring of QSO entries (time, tag, data) per connection uid """
    def __init__(self, max_bytes=QSO_STORE_MAX_BYTES, max_conn=QSO_STORE_MAX_CONN, max_entries=QSO_STORE_MAX_ENTRIES):
        self._max_bytes = int(max_bytes)
        self._max_entries = int(max_entries)
        self._max_conn  = int(max_conn)
        self._rings     = {}
        self._lock      = RLock()

    # == Drain
    def drain_conn(self, conn):
        """ Moves everything from conn.rx_tx_buf_guiData into the store. Returns number of entries """
        buf = getattr(conn, 'rx_tx_buf_guiData', None)
        if buf is None or buf.is_empty:
            return 0
        data = buf.buffer_read_all()
        if not data:
            return 0
        key = str(getattr(conn, 'uid', id(conn)))
        with self._lock:
            ring = self._rings.get(key)
            if ring is None:
                ring = _QsoRing(self._max_bytes, self._max_entries)
                self._rings[key] = ring
                self._limit_conns()
            for ent in data:
                try:
                    tag, payload = ent[0], ent[1]
                except (TypeError, IndexError):
                    tag, payload = 'SYS', ent
                ring.add(tag, payload)
        return len(data)

    def _limit_conns(self):
        if len(self._rings) <= self._max_conn:
            return
        by_age = sorted(self._rings.items(), key=lambda kv: kv[1].last_upd)
        for key, _ring in by_age[:len(self._rings) - self._max_conn]:
            del self._rings[key]

    # == Read
    def get_qso(self, uid: str):
        """ [(time, tag, data), ...] of one connection, oldest first """
        with self._lock:
            ring = self._rings.get(str(uid))
            if ring is None:
                return []
            return list(ring.entries)

    def get_uids(self):
        with self._lock:
            return list(self._rings.keys())

    def get_size(self, uid: str):
        with self._lock:
            ring = self._rings.get(str(uid))
            return ring.n_bytes if ring is not None else 0

    def clear(self, uid=None):
        with self._lock:
            if uid is None:
                self._rings.clear()
            else:
                self._rings.pop(str(uid), None)
