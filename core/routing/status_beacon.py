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
"""
from __future__ import annotations

import time

from cfg.logger_config import logger
from core.routing.constants import LOCAL

DEST = 'STATUS'
PID = 0xF0
SINGLE_MAX = 256
FIRST_PART = 229
NEXT_PART = 234
MAX_PARTS = 127
LINE_MAX = 79


def runtime_text(seconds: float) -> str:
    """TNN bake(): days+hours, hours+minutes, minutes+seconds or seconds; 7 characters."""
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
        self.sent = 0                  # frames sent since start (status / tests)
        self._warned = set()

    def configure(self, cfg: dict):
        cfg = cfg if isinstance(cfg, dict) else {}
        self.interval = int(cfg.get('status_interval', 300) or 300)
        ports = tuple(int(p) for p in cfg.get('status_ports', []) or ())
        if ports and not self.ports:
            self._next = self._clock() + self.interval     # first beacon one interval after switching on
        self.ports = ports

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
        count = 0
        for port_id in self.ports:
            port = self.e.get_port(port_id)
            if port is None or port_id in self.e.virtual_ports:
                if port_id not in self._warned:
                    self._warned.add(port_id)
                    logger.warning(f'Routing: status beacon port {port_id} not available (no radio port)')
                continue
            for payload in frames:
                try:
                    if port.send_UI_frame(own_call=self.e.node_call, add_str=DEST, text=payload,
                                          pid=PID) is not False:
                        count += 1
                except Exception as ex:
                    logger.error(f'Routing: status beacon on port {port_id} failed: {ex!r}', exc_info=True)
                    break
        self.sent += count
        return count
