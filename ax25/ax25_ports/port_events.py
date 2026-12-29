"""
B28 (R82 gap audit, PRIO 71 A3): port failures and returns as a small ring in memory, read by the audit window
(core/statistics/port_provider.PortStatProvider.events). Only since the start, no file, no DB (SD cards).
Written by the port thread (ax25Port._reconnect, port_tasker), read by the statistics hub: one lock.
No Tk.
"""
import threading
import time
from collections import deque

PORT_DOWN = 'port_down'         # device lost, restart with backoff
PORT_UP = 'port_up'             # device back
PORT_FAILED = 'port_failed'     # device lost, no restart (driver cannot, or parm_dev_reconnect off)
DAMA_VIOLATION = 'dama_violation'   # own DAMA master: a station sent without poll
DAMA_DROP = 'dama_drop'             # own DAMA master: a station dropped (no answer / polls by itself)
DAMA_MASTER = 'dama_master'         # DAMA slave: the master of the channel changed
KINDS = (PORT_DOWN, PORT_UP, PORT_FAILED, DAMA_VIOLATION, DAMA_DROP, DAMA_MASTER)
RING_MAX = 1000
TEXT_MAX = 120

_RING = deque(maxlen=RING_MAX)
_LOCK = threading.Lock()


def record(port_id, kind: str, text: str = '', down_s: float = None, clock=time.time):
    """ one event; never raises (a port thread must not die on its audit note) """
    try:
        ent = (float(clock()), int(port_id), str(kind), str(text or '')[:TEXT_MAX],
               None if down_s is None else round(float(down_s), 1))
    except (TypeError, ValueError):
        return
    with _LOCK:
        _RING.append(ent)


def recorder(port_id):
    """ callable(kind, text) recording for this port (DAMA master/slave audit hook) """
    return lambda kind, text='': record(port_id, kind, text)


def entries(start: float, end: float) -> list:
    """ [(ts, port_id, kind, text, down_s)] with start <= ts <= end (end 0: up to now), oldest first """
    with _LOCK:
        items = list(_RING)
    return [e for e in items if e[0] >= start and (not end or e[0] <= end)]


def clear():
    with _LOCK:
        _RING.clear()
