"""
Routing traffic monitor (PoPT, Phase 7): bytes and frames of all routing protocol frames,
per direction, link (peer), port and kind, plus the AX.25 load of every port.

Kinds:
    nodes    NODES broadcasts (UI and I-frame), BROAD
    inp      INP routing information frames (RIF)
    l3rtt    L3RTT measurement frames
    nrr      NET/ROM record route
    l4ctl    L4 control (CONREQ/ACK/DISC/DISCACK/INFOACK/PID change)
    l4data   L4 INFO (user data of circuits, also transit)
    ip       IP datagrams (over NET/ROM and AX.25)
    arp      ARP over AX.25
    flexnet  FlexNet L3 (routing frames, the FlexNet data path is AX.25 digipeating)

Overhead = every kind except l4data and ip. Counted is the L3 payload (no AX.25/KISS header),
the port load is measured on the AX.25 frames of the port (ax25Statistics, incl. own TX).

Thread model: count() and minute_tick() run in the routing worker (holds db.lock), the
snapshot is built there, too. The port counters are read lock-free from ax25Statistics.
"""
from __future__ import annotations
import logging
import time
from collections import deque

from ax25.ax25_netrom import codec

# the PoPT logger by name: no cfg.logger_config import, the module stays pure (S2 IMPORT_PURE, R58)
logger = logging.getLogger('PoPT')

KINDS = ('nodes', 'inp', 'l3rtt', 'nrr', 'l4ctl', 'l4data', 'ip', 'arp', 'flexnet')
PAYLOAD_KINDS = frozenset(('l4data', 'ip'))
OVERHEAD_KINDS = tuple(k for k in KINDS if k not in PAYLOAD_KINDS)
MINUTES = 60                     # minute buckets kept for the GUI
MAX_KEYS = 4000                  # guard: distinct (peer, port, kind, dir) keys per bucket
_L3RTT_RAW = codec.encode_ax25call(codec.L3RTT_CALL)[:6]


def classify(frame: bytes) -> str:
    """Kind of a NET/ROM L3 frame (or NODES UI payload)."""
    if not frame:
        return 'l4ctl'
    if frame[0] == codec.NODES_SIGNATURE:
        return 'inp' if codec.is_rif(frame) else 'nodes'
    if len(frame) < 20:
        return 'l4ctl'
    if frame[7:13] == _L3RTT_RAW:
        return 'l3rtt'
    if codec.is_nrr(frame):
        return 'nrr'
    opcode = frame[19] & codec.OP_MASK
    if opcode == 0:
        return 'ip'
    if opcode == codec.OP_INFO:
        return 'l4data'
    return 'l4ctl'


def _direction(direction: str) -> str:
    return 'tx' if str(direction).upper().startswith('TX') else 'rx'


class _Bucket:
    __slots__ = ('start', 'data', 'ports')

    def __init__(self, start: float):
        self.start = start
        self.data = {}            # (peer, port_id, kind, dir) -> [bytes, frames]
        self.ports = {}           # port_id -> [rx_bytes, tx_bytes] AX.25 load in this minute


class TrafficMeter:
    def __init__(self, port_counters=None, port_info=None, clock=time.time):
        """port_counters(): {port_id: (rx_bytes, tx_bytes, rx_frames, tx_frames)} cumulative;
        port_info(port_id) -> (name, baud). Both optional (tests, no PoPT core)."""
        self._port_counters = port_counters
        self._port_info = port_info
        self._clock = clock
        self.started = clock()
        self.totals = {}          # (peer, port_id, kind, dir) -> [bytes, frames] since start
        self._minutes = deque(maxlen=MINUTES)
        self._current = _Bucket(self.started)
        self._port_last = None    # last cumulative port counters
        self._hour = {}           # (port_id, kind, dir) -> bytes, taken by the history once an hour
        self._hour_ports = {}     # port_id -> [sum_load_pct, minutes, max_load_pct, rx_bytes, tx_bytes]
        self.overflow = 0
        self._port_delta()        # baseline now, so the first minute already has port bytes

    # ------------------------------------------------------------------ counting (worker)
    def count(self, direction: str, peer_call: str, port_id: int, frame: bytes, size: int | None = None,
              kind: str = ''):
        kind = kind or classify(frame)
        size = len(frame) if size is None else int(size)
        key = (str(peer_call), int(port_id), kind, _direction(direction))
        data = self._current.data
        entry = data.get(key)
        if entry is None:
            if len(data) >= MAX_KEYS:
                self.overflow += 1
                return
            entry = data[key] = [0, 0]
        entry[0] += size
        entry[1] += 1
        total = self.totals.get(key)
        if total is None:
            if len(self.totals) >= MAX_KEYS:
                self.overflow += 1
                return
            total = self.totals[key] = [0, 0]
        total[0] += size
        total[1] += 1
        hkey = (key[1], kind, key[3])
        self._hour[hkey] = self._hour.get(hkey, 0) + size

    def minute_tick(self):
        """Close the current minute (worker, once a minute)."""
        now = self._clock()
        bucket = self._current
        bucket.ports = self._port_delta()
        for port_id, (rx, tx) in bucket.ports.items():
            load = self.port_load(port_id, rx + tx, max(1.0, now - bucket.start))
            acc = self._hour_ports.setdefault(port_id, [0.0, 0, 0.0, 0, 0])
            if load is not None:
                acc[0] += load
                acc[1] += 1
                acc[2] = max(acc[2], load)
            acc[3] += rx
            acc[4] += tx
        self._minutes.append(bucket)
        self._current = _Bucket(now)

    def _port_delta(self) -> dict:
        if self._port_counters is None:
            return {}
        try:
            counters = dict(self._port_counters())
        except Exception as ex:
            logger.debug(f'Routing traffic: port counters: {ex}')
            return {}
        last, self._port_last = self._port_last, counters
        if last is None:
            return {}
        result = {}
        for port_id, values in counters.items():
            old = last.get(port_id, (0, 0, 0, 0))
            result[int(port_id)] = (max(0, values[0] - old[0]), max(0, values[1] - old[1]))
        return result

    def port_load(self, port_id: int, size: int, seconds: float) -> float | None:
        """Occupied share of the configured port baud rate in % (None: no baud rate)."""
        baud = self._baud(port_id)
        if not baud:
            return None
        return min(999.0, size * 8 * 100.0 / (baud * seconds))

    def _baud(self, port_id: int) -> int:
        if self._port_info is None:
            return 0
        try:
            return int(self._port_info(port_id)[1] or 0)
        except Exception:
            return 0

    def _name(self, port_id: int) -> str:
        if self._port_info is None:
            return f'Port {port_id}'
        try:
            return str(self._port_info(port_id)[0] or f'Port {port_id}')
        except Exception:
            return f'Port {port_id}'

    def take_hour(self) -> dict:
        """History writer, once an hour: traffic of the past hour, then reset."""
        hour, self._hour = self._hour, {}
        ports, self._hour_ports = self._hour_ports, {}
        result = dict(traffic={}, ports={})
        for (port_id, kind, direction), size in hour.items():
            entry = result['traffic'].setdefault(str(port_id), {})
            entry.setdefault(kind, [0, 0])[0 if direction == 'rx' else 1] += size
        for port_id, (load_sum, minutes, load_max, rx, tx) in ports.items():
            result['ports'][str(port_id)] = dict(
                load_avg=round(load_sum / minutes, 2) if minutes else None,
                load_max=round(load_max, 2) if minutes else None, rx=rx, tx=tx)
        return result

    # ------------------------------------------------------------------ snapshot (worker)
    def snapshot(self) -> dict:
        now = self._clock()
        buckets = list(self._minutes)
        window = sum(1 for _ in buckets) or 0
        seconds = max(60.0, now - buckets[0].start) if buckets else max(1.0, now - self.started)
        by_port = {}
        by_peer = {}
        series = []
        for bucket in buckets + [self._current]:
            over = [0, 0]
            pay = [0, 0]
            # per minute and port / link: [over_rx, over_tx, pay_rx, pay_tx]
            m_port = {}
            m_peer = {}
            for (peer, port_id, kind, direction), (size, frames) in bucket.data.items():
                d = 0 if direction == 'rx' else 1
                slot = d + (2 if kind in PAYLOAD_KINDS else 0)
                if bucket is not self._current:
                    pkind = by_port.setdefault(port_id, {}).setdefault(kind, [0, 0, 0, 0])
                    pkind[d] += size
                    pkind[2 + d] += frames
                    ekind = by_peer.setdefault((peer, port_id), {}).setdefault(kind, [0, 0, 0, 0])
                    ekind[d] += size
                    ekind[2 + d] += frames
                    m_port.setdefault(port_id, [0, 0, 0, 0])[slot] += size
                    m_peer.setdefault(peer, [0, 0, 0, 0])[slot] += size
                (pay if kind in PAYLOAD_KINDS else over)[d] += size
            if bucket is not self._current:
                series.append(dict(t=bucket.start, over_rx=over[0], over_tx=over[1], pay_rx=pay[0], pay_tx=pay[1],
                                   ports={p: list(v) for p, v in bucket.ports.items()},
                                   by_port=m_port, by_peer=m_peer))
        ports = []
        port_ids = set(by_port)
        for bucket in buckets:
            port_ids |= set(bucket.ports)
        for port_id in sorted(port_ids):
            kinds = by_port.get(port_id, {})
            over = [sum(kinds.get(k, [0, 0])[d] for k in OVERHEAD_KINDS) for d in (0, 1)]
            pay = [sum(kinds.get(k, [0, 0])[d] for k in PAYLOAD_KINDS) for d in (0, 1)]
            loads = [self.port_load(port_id, sum(b.ports.get(port_id, (0, 0))), 60.0) for b in buckets]
            loads = [x for x in loads if x is not None]
            ax25 = [sum(b.ports.get(port_id, (0, 0))[d] for b in buckets) for d in (0, 1)]
            # routing share only over minutes with port counters (else the share is too high)
            measured = [b for b in buckets if port_id in b.ports]
            routed = sum(size for b in measured for (_p, pid, _k, _d), (size, _f) in b.data.items()
                         if pid == port_id)
            last = buckets[-1].ports.get(port_id, (0, 0)) if buckets else (0, 0)
            baud = self._baud(port_id)
            ports.append(dict(
                port_id=port_id, name=self._name(port_id), baud=baud,
                kinds={k: list(v) for k, v in kinds.items()}, overhead=over, payload=pay, ax25=ax25,
                load_last=self.port_load(port_id, sum(last), 60.0) if buckets else None,
                load_avg=sum(loads) / len(loads) if loads else None, load_max=max(loads) if loads else None,
                overhead_load=self.port_load(port_id, sum(over), seconds) if baud else None,
                routing_share=min(100.0, 100.0 * routed / sum(ax25)) if sum(ax25) else None))
        peers = []
        for (peer, port_id), kinds in sorted(by_peer.items()):
            over = [sum(kinds.get(k, [0, 0])[d] for k in OVERHEAD_KINDS) for d in (0, 1)]
            pay = [sum(kinds.get(k, [0, 0])[d] for k in PAYLOAD_KINDS) for d in (0, 1)]
            peers.append(dict(call=peer, port_id=port_id, kinds={k: list(v) for k, v in kinds.items()},
                              overhead=over, payload=pay))
        totals = {}
        for (peer, port_id, kind, direction), (size, frames) in self.totals.items():
            entry = totals.setdefault(kind, [0, 0, 0, 0])
            d = 0 if direction == 'rx' else 1
            entry[d] += size
            entry[2 + d] += frames
        return dict(started=self.started, minutes=window, seconds=seconds, ports=ports, peers=peers,
                    series=series, totals=totals, overflow=self.overflow)
