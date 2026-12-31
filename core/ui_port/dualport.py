"""
S2 (Fern-GUI), order 3 (KOORDINATION>CORE-61, sketch §3.5): the port group (dual port) monitor as a stream.

    query   port_groups()                     -> {primary_id: {'primary': id, 'secondary': id|None, 'members': [id]}}
    query   dualport_monitor(port_id, since)  -> {'seq': int, 'entries': [[prim, sec], ...], 'dropped': int,
                                                  'more': bool}
    command portgroup.monitor_clear(port_id)

The entries live in a ring with a sequence number per group (at the primary port), not in the window: two windows
(or a local and a remote one) see the same frames, a window opened later reads the ring from since=0.
A reader passes the 'seq' of its last answer as 'since'; 'dropped' counts entries it missed because the ring was
full; 'more' says that the answer was cut at READ_MAX and the next read follows at once.

An entry is a pair [primary side, secondary side]; a side is None or the compact frame of sketch §3.5:
    {'tx': bool, 'raw': hex of the AX.25 frame, 'time': epoch seconds of the reception, 'mod': 8 | 128}
Plain data (JSON-ready). The window decodes a side with decode_side() - the same codec as the port, no live frame
and no AXIP address cross the facade.

The ring is filled from the port's buffer (DEV-AX25: dualPort_monitor_take) when it is read: a group nobody watches
costs nothing more than before. Local only for now (S3: Security). Tk-free (Python >= 3.8).
"""
import datetime
import json
import threading
from collections import deque

from core.ui_port.commands import command
from core.ui_port.queries import query

RING_MAX = 10000        # entries per group (as the port's own buffer, ax25Port.GROUP_MON_MAX)
READ_MAX = 500          # entries per answer


class SeqRing:
    """ thread-safe ring with a running sequence number (from 1) """

    def __init__(self, maxlen: int = RING_MAX):
        self._buf = deque(maxlen=maxlen)
        self._seq = 0
        self._cleared_to = 0
        self._lock = threading.Lock()

    @property
    def seq(self) -> int:
        return self._seq

    def extend(self, items):
        with self._lock:
            for item in items:
                self._seq += 1
                self._buf.append((self._seq, item))

    def clear(self):
        with self._lock:
            self._buf.clear()
            self._cleared_to = self._seq

    def pairs_since(self, since: int) -> list:
        """ A12 (history): [(seq, item)] after 'since', in order (the journal of the QSO history) """
        with self._lock:
            return [(seq, item) for seq, item in self._buf if seq > since]

    def restore(self, pairs, seq: int = 0):
        """ A12: the ring as it was before a restart - [(seq, item)] in order, the sequence number goes on from
        max(seq, the last of them): a reader's 'since' of before the restart stays valid. Only on an empty ring """
        with self._lock:
            if self._buf or self._seq:
                raise RuntimeError('restore on a ring in use')
            for got, item in pairs:
                self._buf.append((int(got), item))
            self._seq = max([int(seq)] + [s for s, _i in self._buf])
            first = self._buf[0][0] if self._buf else self._seq + 1
            self._cleared_to = first - 1        # what came before the kept ones is not 'dropped' again

    def read(self, since: int, limit: int = READ_MAX, max_bytes: int = 0) -> dict:
        """ max_bytes > 0 (GCV-79): the entries of one answer together at most so many bytes in JSON (at least one
        entry) - the rest is 'more', read from the answer's 'seq' on. Without it 500 large QSO entries went over the
        query's result limit, and every read of that 'since' failed again """
        with self._lock:
            if since < 0 or since > self._seq:
                since = 0               # a reader from before a restart of the core: from the start
            first = self._buf[0][0] if self._buf else self._seq + 1
            dropped = max(0, first - 1 - max(since, self._cleared_to))
            entries = [(seq, item) for seq, item in self._buf if seq > since]
            more = len(entries) > limit
            entries = entries[:limit]
            if max_bytes > 0:
                size, cut = 0, len(entries)
                for i, (_seq, item) in enumerate(entries):
                    size += len(json.dumps(item, ensure_ascii=False, default=str).encode('utf-8')) + 1
                    if size > max_bytes and i:
                        cut = i
                        break
                if cut < len(entries):
                    entries, more = entries[:cut], True
            last = entries[-1][0] if entries else self._seq
            return {'seq': last, 'entries': [item for _seq, item in entries], 'dropped': dropped, 'more': more}


class DualPortRings:
    """ primary port id -> SeqRing; held by the core (rings(core)) """

    def __init__(self):
        self._rings = {}
        self._lock = threading.Lock()

    def ring(self, primary_id: int) -> SeqRing:
        with self._lock:
            ring = self._rings.get(primary_id)
            if ring is None:
                ring = self._rings[primary_id] = SeqRing()
            return ring


_rings_lock = threading.Lock()


def rings(core) -> DualPortRings:
    """ the core's rings (created at the first use) """
    with _rings_lock:
        got = getattr(core, 'ui_dualport', None)
        if got is None:
            got = DualPortRings()
            core.ui_dualport = got
        return got


def _epoch(value):
    if isinstance(value, datetime.datetime):
        return value.timestamp()
    if type(value) in (int, float):
        return float(value)
    return None


MON_DIST_MAX = 12          # calls of a frame with a distance (from, to, up to 8 digis; more are cut)


def mon_distances(conf) -> dict:
    """ core side: {call: km} from USER_DB for the calls of a frame conf (from, to, digis; 0 left out). The window
    shows them (monitor_frame_inp reads 'mon_dist'); it never gets the database. {} on any error """
    try:
        from UserDB.UserDBmain import USER_DB
        calls = [conf.get('from_call_str', ''), conf.get('to_call_str', '')]
        calls += [c for c, _bit in conf.get('via_calls_str_c_bit', [])]
        out = {}
        for call in calls[:MON_DIST_MAX]:
            if call and call not in out:
                dist = float(USER_DB.get_distance(call) or 0)
                if dist:
                    out[str(call)] = dist
        return out
    except Exception as ex:     # noqa: BLE001 - display data only: without it the window shows no distance
        import logging
        from cfg.log_helpers import log_throttled
        from cfg.logger_config import logger
        log_throttled(logger, logging.WARNING, ('ui_port_mon_dist', type(ex).__name__),
                      f'monitor: no distances ({type(ex).__name__})')
        return {}


def mon_pacsat(conf) -> str:
    """ core side: the PACSAT monitor line of a frame conf ('' for other frames), for the window ('mon_pacsat') """
    if str(conf.get('pid_hex', '')) not in ('0xbb', '0xbd') and not conf.get('eax'):
        return ''
    from ax25.ax25_util.ax25monitor import eax_mon_view, _pacsat_of
    from ax25.ax25_ft.pacsat.pb_rx import monitor_text
    return _pacsat_of(eax_mon_view(conf)[0], monitor_text)


def compact_side(data):
    """ a side of the port's buffer ({tx, ax25frame: conf, frame_rawData}) -> the compact frame; None if empty """
    if not data:
        return None
    conf = data.get('ax25frame') or {}
    raw = data.get('frame_rawData') or conf.get('ax25_raw') or b''
    return {'tx': bool(data.get('tx', False)), 'raw': bytes(raw).hex(), 'time': _epoch(conf.get('rx_time')),
            'mod': 128 if conf.get('modulo') == 128 else 8, 'dist': mon_distances(conf),
            'pb': mon_pacsat(conf)}


def decode_side(side) -> dict:
    """ GUI side: the compact frame -> the frame conf monitor_frame_inp() takes ({} if empty or not decodable) """
    if not side or not side.get('raw'):
        return {}
    from ax25.ax25_l2.ax25dec_enc import AX25Frame
    frame = AX25Frame()
    try:
        frame.decode_ax25frame(bytes.fromhex(side['raw']), modulo=side.get('mod', 8))
    except Exception:
        return {}
    if side.get('time') is not None:
        frame.rx_time = datetime.datetime.fromtimestamp(side['time'])
    conf = frame.get_frame_conf()
    dist = side.get('dist')
    if isinstance(dist, dict) and dist:
        conf['mon_dist'] = dict(dist)
    conf['mon_pacsat'] = str(side.get('pb') or '')
    return conf


def _primary(core, port_id: int):
    port = core.port_manager.ax25_ports.get(port_id)
    check = getattr(port, 'check_dualPort', None)
    if not callable(check) or not check():
        raise ValueError(f'port {port_id} is not in a port group')
    primary = getattr(port, 'dualPort_primaryPort', None)
    if primary is None:
        raise ValueError(f'port {port_id} is not in a port group')
    return primary


def _pump(core, primary) -> SeqRing:
    ring = rings(core).ring(int(primary.port_id))
    take = getattr(primary, 'dualPort_monitor_take', None)
    if callable(take):
        ring.extend([[compact_side(pair[0]), compact_side(pair[1])] for pair in take()])
    return ring


@query('port_groups', args={}, local_only=True)
def _port_groups(core):
    """ {primary_id: {'primary': id, 'secondary': id or None, 'members': [ids]}} of the port groups """
    out = {}
    primaries = getattr(core.port_manager, 'get_all_dualPorts_primary', None)
    for port_id, port in sorted((primaries() if callable(primaries) else {}).items()):
        if not port.check_dualPort():
            continue
        sec = getattr(port, 'dualPort_secondaryPort', None)
        out[int(port_id)] = {'primary': int(port_id),
                             'secondary': int(sec.port_id) if sec is not None else None,
                             'members': sorted(int(i) for i in (getattr(port, 'portGroup_ports', None) or {}))}
    return out


@query('dualport_monitor', args={'port_id': int, 'since': (int, 0)}, local_only=True)
def _dualport_monitor(core, port_id, since):
    """ the entries of a port group's monitor after 'since' (port_id: any member) """
    return _pump(core, _primary(core, port_id)).read(since)


@command('portgroup.monitor_clear', role='operator', local_only=True, args={'port_id': int})
def _monitor_clear(core, port_id):
    """ empties a port group's monitor for every window (the 'clear' button) """
    primary = _primary(core, port_id)
    clear = getattr(primary, 'dualPort_monitor_clear', None)
    if callable(clear):
        clear()
    rings(core).ring(int(primary.port_id)).clear()
