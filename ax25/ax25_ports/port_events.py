"""
B28 (R82 gap audit, PRIO 71 A3): port failures and returns as a small ring in memory, read by the audit window
(core/statistics/port_provider.PortStatProvider.events). Only since the start, no file, no DB (SD cards).
Written by the port thread (ax25Port._reconnect, port_tasker), read by the statistics hub: one lock.
A4 (KOORDINATION>CORE-437): the mesh link (lost / back) and the MCast server (new member, member gone, loop)
too, through record_limited: one line per (port, kind, key) in LIMIT_WINDOW_S and at most LIMIT_AREA lines of an
area (mesh, mcast) in that window; what is held back comes as one line '<area>_more' (N more) when the window
ends - a flapping link or a member flood never fills the ring.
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
MESH_LOST = 'mesh_lost'             # mesh port: connection to the device lost, reconnecting (link thread)
MESH_BACK = 'mesh_back'             # mesh port: connected again
MESH_MORE = 'mesh_more'             # mesh lines held back in one window (text: how many)
MCAST_NEW = 'mcast_new'             # MCast server: a member registered (text: the call, never an address)
MCAST_GONE = 'mcast_gone'           # MCast server: a member deleted or not heard within the member timeout
MCAST_LOOP = 'mcast_loop'           # MCast server: own server call heard from the net (loop)
MCAST_MORE = 'mcast_more'           # MCast lines held back in one window (text: how many)
CARRIER_TRIP = 'carrier_trip'       # R83 N3: PTT on longer than parm_carrier_max_s, the port stops sending
CARRIER_END = 'carrier_end'         # the carrier ended after stage 1 or 2 (text: the stage)
CARRIER_FAILED = 'carrier_failed'   # no PTT off after stage 2
CARRIER_LOCKED = 'carrier_locked'   # 3 trips in 600 s: sending locked until the sysop releases it
CARRIER_RELEASE = 'carrier_release'     # the sysop released a locked port
KINDS = (PORT_DOWN, PORT_UP, PORT_FAILED, DAMA_VIOLATION, DAMA_DROP, DAMA_MASTER,
         MESH_LOST, MESH_BACK, MESH_MORE, MCAST_NEW, MCAST_GONE, MCAST_LOOP, MCAST_MORE,
         CARRIER_TRIP, CARRIER_END, CARRIER_FAILED, CARRIER_LOCKED, CARRIER_RELEASE)
RING_MAX = 1000
TEXT_MAX = 120
LIMIT_WINDOW_S = 600.0              # record_limited: one window
LIMIT_AREA = 30                     # lines of one area per window, more: one '<area>_more' line (CORE-437 a)
LIMIT_KEYS_MAX = 4096               # remembered (port, kind, key) of the per-key throttle

_RING = deque(maxlen=RING_MAX)
_LOCK = threading.Lock()
_LIM = {'start': None, 'count': {}, 'more': {}, 'last': {}}     # under _LOCK


def printable(text, limit: int = TEXT_MAX) -> str:
    """ text of a ring line: printable characters only, at most limit (user text, calls from the net) """
    return ''.join(ch for ch in str(text or '') if ch.isprintable())[:limit]


def record(port_id, kind: str, text: str = '', down_s: float = None, clock=time.time):
    """ one event; never raises (a port thread must not die on its audit note) """
    try:
        ent = (float(clock()), int(port_id), str(kind), printable(text),
               None if down_s is None else round(float(down_s), 1))
    except (TypeError, ValueError):
        return
    with _LOCK:
        _RING.append(ent)


def record_limited(port_id, kind: str, key: str = '', text: str = '', down_s: float = None,
                   clock=time.time) -> bool:
    """ record() with the throttle of A4 (module doc); the area is the part of kind before '_'.
        True: in the ring; False: held back (counted for the '<area>_more' line). Never raises """
    try:
        now, pid, kind = float(clock()), int(port_id), str(kind)
        ent = (now, pid, kind, printable(text), None if down_s is None else round(float(down_s), 1))
    except (TypeError, ValueError):
        return False
    area = kind.split('_', 1)[0]
    with _LOCK:
        _roll(now)
        last = _LIM['last']
        lkey = (pid, kind, printable(key, 40))
        if now - last.get(lkey, now - LIMIT_WINDOW_S - 1) < LIMIT_WINDOW_S \
                or _LIM['count'].get(area, 0) >= LIMIT_AREA:
            held = _LIM['more'].get(area, (pid, 0))
            _LIM['more'][area] = (held[0], held[1] + 1)
            return False
        if len(last) >= LIMIT_KEYS_MAX:
            for old in [k for k, ts in last.items() if now - ts >= LIMIT_WINDOW_S] or list(last)[:LIMIT_KEYS_MAX // 2]:
                last.pop(old, None)
        last[lkey] = now
        _LIM['count'][area] = _LIM['count'].get(area, 0) + 1
        _RING.append(ent)
    return True


def _roll(now: float):
    """ under _LOCK: a window that ended gives its '<area>_more' lines and a new window starts """
    start = _LIM['start']
    if start is not None and now - start < LIMIT_WINDOW_S:
        return
    end = now if start is None else start + LIMIT_WINDOW_S
    for area, (pid, n) in sorted(_LIM['more'].items()):
        if n:
            _RING.append((min(end, now), pid, f'{area}_more', str(n), None))
    _LIM['start'], _LIM['count'], _LIM['more'] = now, {}, {}


def recorder(port_id):
    """ callable(kind, text) recording for this port (DAMA master/slave audit hook) """
    return lambda kind, text='': record(port_id, kind, text)


def entries(start: float, end: float, clock=time.time) -> list:
    """ [(ts, port_id, kind, text, down_s)] with start <= ts <= end (end 0: up to now), oldest first """
    with _LOCK:
        _roll(float(clock()))
        items = list(_RING)
    return [e for e in items if e[0] >= start and (not end or e[0] <= end)]


def clear():
    with _LOCK:
        _RING.clear()
        _LIM.update(start=None, count={}, more={}, last={})
