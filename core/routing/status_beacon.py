"""
STATUS beacon like TheNetNode-CB with BEACON_STATUS (BEACON metric 3, PAR Statusbake).

Every status_interval seconds the node sends one UI frame (PID F0, no digipeaters) to 'STATUS'
on each port of status_ports, from the node call:

    Links: nn, Convers: nn, Dest/Nodes: nnn, Buffers: nnnnn, Runtime: XXXXXXX
    CALL:srtt  CALL:--    ...

  - Links: AX.25 connections of all ports (TNN: number of L2 links);
  - Convers: local converse users;
  - Dest/Nodes: known destinations;
  - Buffers: TNN prints its free buffers. PoPT has no such pool; the field is kept for programs that
    read the beacon and carries the number of active L4 circuits instead;
  - Runtime: like TNN ('2d, 3h', ' 4h,12m', ' 5m, 3s', '    7s');
  - then every neighbour of a NET/ROM, INP or FlexNet type (TNN: peer type below LOCAL) as CALL:q
    with q = quality / 10, '--' without a usable quality, lines of at most 79 characters.

Longer than 256 bytes: TNN cuts the text into UI frames of 229 bytes (first) and 234 bytes (the
others). PoPT does the same, at most 127 frames. The layout of the text follows TNN so that scripts
of other stations that read 'STATUS' keep working; the code is PoPT's own.
Like TNN the frames go out as command with the poll bit set, the first beacon right after switching
it on (or the start), then every status_interval seconds.

METRIC beacon (TNN BEACON metric 2): after every L3RTT measurement of a neighbour, one UI frame to
'METRIC' on each port of metric_ports, same sender, PID and bits:

    22.12.26 14:05:03 CALL(01)
    L3RTT=1230ms L3SRTT=620ms (610ms/630ms) L2SRTT=800ms SUM=12345

  - date and time (local) of the measurement, the neighbour's call and the number of the port of its
    link (two digits);
  - L3RTT: this measurement (a neighbour without own measurement, N-: four times its L2 SRTT);
  - L3SRTT: the transport time used for the routes, in brackets ours / the one the neighbour told;
  - L2SRTT: smoothed round trip time of the AX.25 link;
  - SUM: TNN gives the info bytes of the L2 link; PoPT the bytes of the L3 frames over the link (on
    an interlink nearly the same).
"""
from __future__ import annotations

import time

from cfg.logger_config import logger
from core.routing.constants import LOCAL

DEST = 'STATUS'
METRIC_DEST = 'METRIC'
CMD_POLL = (True, True)         # command frame, poll bit set (as TNN sends every UI frame)
PID = 0xF0
SINGLE_MAX = 256
FIRST_PART = 229
NEXT_PART = 234
MAX_PARTS = 127
LINE_MAX = 79


def runtime_text(seconds: float) -> str:
    """Like the TNN status beacon: days+hours, hours+minutes, minutes+seconds or seconds; 7 characters."""
    rest = max(0, int(seconds))
    sec = rest % 60
    rest //= 60
    mins = rest % 60
    rest //= 60
    hours = rest % 24
    days = rest // 24
    if days:
        return f'{days:2d}d,{hours:2d}h'
    if hours:
        return f'{hours:2d}h,{mins:2d}m'
    if mins:
        return f'{mins:2d}m,{sec:2d}s'
    if sec:
        return f'    {sec:2d}s'
    return ' ' * 7


def status_text(links: int, convers: int, nodes: int, buffers: int, runtime_s: float, neighbours) -> str:
    """neighbours: [(call, quality)] in table order. Lines end with CR (AX.25 text)."""
    head = (f'Links: {links:2d}, Convers: {convers:2d}, Dest/Nodes: {nodes:3d}, Buffers: {buffers:5d}, '
            f'Runtime: {runtime_text(runtime_s):>7}')
    lines, line = [head], ''
    for call, quality in neighbours:
        quality = int(quality or 0)
        entry = f'{call}:{quality // 10:<4} ' if quality else f'{call}:--   '
        if line and len(line) + len(entry) > LINE_MAX:
            lines.append(line.rstrip())
            line = ''
        line += entry
    if line:
        lines.append(line.rstrip())
    return '\r'.join(lines) + '\r'


def metric_text(call: str, port_id: int, rtt10: int, quality: int, my_quality: int, his_quality: int,
                l2_srtt10: int, byte_sum: int, when: float | None = None) -> bytes:
    """Text of one METRIC beacon; times in 10 ms as the routing keeps them, shown in ms."""
    stamp = time.strftime('%d.%m.%y %H:%M:%S', time.localtime(time.time() if when is None else when))
    ms = [max(0, int(v or 0)) * 10 for v in (rtt10, quality, my_quality, his_quality, l2_srtt10)]
    text = (f'{stamp} {call}({int(port_id) % 100:02d})\r'
            f'L3RTT={ms[0]}ms L3SRTT={ms[1]}ms ({ms[2]}ms/{ms[3]}ms) L2SRTT={ms[4]}ms '
            f'SUM={max(0, int(byte_sum or 0))}\r')
    return text.encode('ascii', 'replace')


def split_frames(text: str) -> list:
    """Payloads of the UI frames: one up to 256 bytes, else 229 + 234 + ... bytes (at most 127)."""
    data = text.encode('latin-1', 'replace')
    if len(data) <= SINGLE_MAX:
        return [data]
    parts, pos, size = [], 0, FIRST_PART
    while pos < len(data) and len(parts) < MAX_PARTS:
        parts.append(data[pos:pos + size])
        pos += size
        size = NEXT_PART
    return parts


class StatusBeacon:
    """Worker part of the engine: config, timer and sending."""

    def __init__(self, engine, clock=time.monotonic):
        self.e = engine
        self._clock = clock
        self.interval = 300
        self.ports = ()
        self._next = 0.0
        self.metric_ports = ()
        self.sent = 0                  # frames sent since start (status / tests)
        self.metric_sent = 0           # METRIC frames sent since start
        self._warned = set()

    def configure(self, cfg: dict):
        cfg = cfg if isinstance(cfg, dict) else {}
        self.interval = int(cfg.get('status_interval', 300) or 300)
        ports = tuple(int(p) for p in cfg.get('status_ports', []) or ())
        if ports and not self.ports:
            self._next = self._clock()          # first beacon right after switching on (or the start)
        self.ports = ports
        self.metric_ports = tuple(int(p) for p in cfg.get('metric_ports', []) or ())

    def tick(self):
        """Every second (worker, engine enabled)."""
        if not self.ports or not self.e.node_call:
            return
        now = self._clock()
        if now < self._next:
            return
        self._next = now + self.interval
        self.send()

    def collect(self) -> dict:
        e = self.e
        links = 0
        ports = getattr(getattr(e.popt, 'port_manager', None), 'ax25_ports', None) or {}
        for port in list(ports.values()):
            links += len(getattr(port, 'connections', None) or {})
        convers = 0
        get_conv = getattr(e.popt, 'get_loConverse', None)
        conv = get_conv() if callable(get_conv) else None
        if conv is not None and hasattr(conv, 'user_count'):
            convers = int(conv.user_count())
        neighbours = [(p.call, p.quality) for p in e.db.peers if p.typ < LOCAL and not p.internal]
        return dict(links=links, convers=convers, nodes=len(e.db.nodes), buffers=len(list(e.l4.active())),
                    runtime_s=time.time() - e._started, neighbours=neighbours)

    def send(self) -> int:
        """Send on every configured radio port; returns the number of frames sent."""
        try:
            frames = split_frames(status_text(**self.collect()))
        except Exception as ex:
            logger.error(f'Routing: status beacon text failed: {ex!r}', exc_info=True)
            return 0
        count = self._send_ports(self.ports, DEST, frames, 'status')
        self.sent += count
        return count

    def metric(self, peer, rtt10: int) -> int:
        """After an L3RTT measurement of peer (worker): the METRIC beacon on every port of
        metric_ports; returns the number of frames sent. Never raises."""
        if not self.metric_ports or not self.e.node_call:
            return 0
        try:
            stats = getattr(peer, 'stats', None) or {}
            payload = metric_text(
                peer.call, getattr(peer, 'port_id', 0) or 0, rtt10, peer.quality, peer.my_quality,
                peer.his_quality, self.e.links.l2_srtt10(peer),
                int(stats.get('rx_bytes', 0) or 0) + int(stats.get('tx_bytes', 0) or 0))
        except Exception as ex:
            logger.error(f'Routing: metric beacon text for {getattr(peer, "call", "?")} failed: {ex!r}',
                         exc_info=True)
            return 0
        count = self._send_ports(self.metric_ports, METRIC_DEST, [payload], 'metric')
        self.metric_sent += count
        return count

    def _send_ports(self, ports, dest: str, frames: list, kind: str) -> int:
        count = 0
        for port_id in ports:
            port = self.e.get_port(port_id)
            if port is None or port_id in self.e.virtual_ports:
                if (kind, port_id) not in self._warned:
                    self._warned.add((kind, port_id))
                    logger.warning(f'Routing: {kind} beacon port {port_id} not available (no radio port)')
                continue
            for payload in frames:
                try:
                    if port.send_UI_frame(own_call=self.e.node_call, add_str=dest, text=payload,
                                          cmd_poll=CMD_POLL, pid=PID) is not False:
                        count += 1
                except Exception as ex:
                    logger.error(f'Routing: {kind} beacon on port {port_id} failed: {ex!r}', exc_info=True)
                    break
        return count
