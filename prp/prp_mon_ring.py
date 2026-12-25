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
import time

RING_MAX = 2000             # frames kept per link (the window shows at most 400 when a station is chosen)
PRP_CONN_MAX = 512          # connections with PRP remembered per ring (SECURITY>PRP-54 MUSS 1), the oldest drops
PRP_CONN_TTL = 3600.0       # s since the last PRP frame of a connection, then it is forgotten
_PRP_FLAG = b'\x8D\x81'     # prp_const.PRP_FLAG (this module stays without imports)


def _conn_key(conf):
    """ both directions of one AX.25 connection on one port """
    return conf.get('port'), frozenset((str(conf.get('from_call_str', '')), str(conf.get('to_call_str', ''))))


class MonRing:
    def __init__(self, maxlen: int = RING_MAX):
        self._lock = threading.Lock()
        self._ring = collections.deque(maxlen=max(1, int(maxlen)))
        self._seq = 0
        self._prp_conns = collections.OrderedDict()

    def _mark(self, conf, now=None):
        """ SECURITY>PRP-54 MUSS 1: a connection that once carried PRP marks every later frame prp_conn = True, so the
        facade masks a later fragment that has neither the PRP flag nor decoder items """
        now = time.monotonic() if now is None else now
        try:
            key = _conn_key(conf)
            seen = self._prp_conns.get(key)
            if seen is not None and now - seen > PRP_CONN_TTL:
                del self._prp_conns[key]
                seen = None
            if conf.get('prp_mon') is not None or _PRP_FLAG in bytes(conf.get('payload') or b''):
                self._prp_conns[key] = seen = now
                self._prp_conns.move_to_end(key)
                while len(self._prp_conns) > PRP_CONN_MAX:
                    self._prp_conns.popitem(last=False)
            if seen is not None:
                conf['prp_conn'] = True
        except (TypeError, ValueError):
            conf['prp_conn'] = True           # unreadable: treated as PRP, masked unless clean (fail closed)

    def append(self, conf: dict):
        if not isinstance(conf, dict):
            return
        with self._lock:
            self._mark(conf)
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
