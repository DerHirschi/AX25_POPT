"""
R56 step 2b (KOORDINATION>PRP-58): the remote monitor frames of one PRP link, kept in the core for the admin window
(query prp.mon_lines, prp/prp_ui_port_admin.py). Before, the main window kept them (guiMain RemoteMonBuffers) and the
ToplevelManager handed each frame to the window.

    ring.append(conf)          PRP RX thread: one decoded frame (prp_protocol_handler, prp_mon_feed)
    ring.after(seq, limit)     any thread: (newest seq, [(seq, conf)] after seq, at most limit + 1)
    ring.last(n)               any thread: (newest seq, the last n frames)

Bounded (RING_MAX frames), a lock between the RX thread and the core tasker. Tk-free, Python >= 3.8.
"""
import collections
import threading

RING_MAX = 2000             # frames kept per link (the window shows at most 400 when a station is chosen)


class MonRing:
    def __init__(self, maxlen: int = RING_MAX):
        self._lock = threading.Lock()
        self._ring = collections.deque(maxlen=max(1, int(maxlen)))
        self._seq = 0

    def append(self, conf: dict):
        if not isinstance(conf, dict):
            return
        with self._lock:
            self._seq += 1
            self._ring.append((self._seq, conf))

    def after(self, seq: int, limit: int):
        with self._lock:
            return self._seq, [(s, c) for s, c in self._ring if s > seq][:limit + 1]

    def last(self, n: int):
        with self._lock:
            items = list(self._ring)[-n:] if n > 0 else []
            return self._seq, items

    def __len__(self):
        with self._lock:
            return len(self._ring)
