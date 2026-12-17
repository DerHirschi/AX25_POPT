"""
Traffic-light status of the routing machine, computed from a published engine
snapshot (no Tk, unit tested). Used by the side-frame tab and the overview tab.

Fixed rules, shown to the user in the legend (no own judgement of the network):
    Engine    red    : no node call / worker not running
              yellow : an enabled, permanent link is down or being set up
              off    : routing disabled
    Circuits  red    : a circuit stays in Setup or DiscReq longer than hang_sec(snap)
                       (parameter cir_hang, default 90 s)
              yellow : a circuit in Setup/DiscReq, or choked (own or partner busy)
    Bridge    off    : routing disabled; otherwise green (the bridge has no error counters),
                       the text names the blocked directions
    IP        off    : no own IP address
              red    : kernel interface enabled but not active
              yellow : datagrams dropped within the last DROP_WINDOW seconds
"""
import time

HANG_SEC = 90               # default of the parameter cir_hang (DEFAULT_PARAMS)


def hang_sec(snap: dict) -> int:
    """Hang threshold in seconds from the published parameters (configurable: cir_hang)."""
    params = (snap or {}).get('status', {}).get('params', {}) or {}
    try:
        return int(params.get('cir_hang', HANG_SEC))
    except (TypeError, ValueError):
        return HANG_SEC
DROP_WINDOW = 60


def link_state(peer: dict) -> str:
    """Effective link state: an L link (no measurement, no L2 connection, like TNN) and a
    PoPT-internal station are 'static'; otherwise the engine state up/connecting/down."""
    if peer.get('internal') or (peer.get('soll_typ') == 'L' and peer.get('link_state') == 'down'):
        return 'static'
    return peer.get('link_state', 'down') or 'down'

GREEN, YELLOW, RED, OFF = 'up', 'wait', 'down', 'off'


class CircuitWatch:
    """Remembers since when each circuit is in its current state (hang detection)."""

    def __init__(self):
        self._since = {}

    def update(self, circuits: list, now: float | None = None) -> dict:
        now = time.time() if now is None else now
        result = {}
        for cir in circuits:
            key = (cir.get('index'), cir.get('my_id'))
            state = cir.get('state', '')
            old = self._since.get(key)
            since = old[1] if old and old[0] == state else now
            result[key] = (state, since)
        self._since = result
        return {key: now - since for key, (_state, since) in result.items()}


def engine_light(snap: dict) -> tuple[str, dict]:
    status = snap.get('status', {})
    peers = snap.get('peers', [])
    info = dict(nodes=status.get('num_nodes', 0), links=status.get('num_peers', len(peers)),
                last_change=status.get('last_change', 0.0), text=status.get('status', ''))
    if not status.get('node_call'):
        return RED, info
    if not status.get('running', True):
        return RED, info
    if not status.get('enabled'):
        return OFF, info
    light = GREEN
    for peer in peers:
        if not peer.get('enabled', True) or peer.get('internal') or peer.get('on_demand'):
            continue
        state = link_state(peer)
        if state == 'connecting' or state == 'down':
            light = YELLOW
    return light, info


def circuits_light(snap: dict, durations: dict) -> tuple[str, dict]:
    circuits = snap.get('circuits', [])
    hanging, pending, choked = 0, 0, 0
    limit = hang_sec(snap)
    for cir in circuits:
        key = (cir.get('index'), cir.get('my_id'))
        if cir.get('state') in ('Setup', 'DiscReq'):
            pending += 1
            if durations.get(key, 0) > limit:
                hanging += 1
        if cir.get('busy') or cir.get('peer_busy'):
            choked += 1
    info = dict(active=len(circuits), hanging=hanging, pending=pending, choked=choked)
    if not snap.get('status', {}).get('enabled'):
        return OFF, info
    if hanging:
        return RED, info
    if pending or choked:
        return YELLOW, info
    return GREEN, info


def bridge_light(snap: dict) -> tuple[str, dict]:
    status = snap.get('status', {})
    bridge = status.get('bridge', {})
    blocked = [f'{src}->{dst}' for src, targets in dict(bridge.get('cfg', {})).items()
               for dst, allowed in dict(targets).items() if not allowed]
    info = dict(blocked=blocked, announced=sum(dict(bridge.get('stats', {})).values()))
    if not status.get('enabled'):
        return OFF, info
    return GREEN, info


def ip_light(snap: dict, now: float | None = None) -> tuple[str, dict]:
    now = time.time() if now is None else now
    ip = snap.get('ip') or {}
    routes = ip.get('routes', [])
    announcements = ip.get('announcements', [])
    drops = [d for d in ip.get('drops', []) if now - d.get('time', 0) <= DROP_WINDOW]
    kernel = ip.get('kernel', {})
    info = dict(my_ip=ip.get('my_ip', ''), gateways=len({r['gateway'] for r in routes if r.get('gateway')}),
                routes=len(routes), auto=sum(1 for r in routes if r.get('auto')),
                rejected=sum(1 for a in announcements if not a.get('used')), drops=len(drops),
                kernel_error=kernel.get('error', ''), kernel_active=bool(kernel.get('active')))
    if not ip.get('my_ip'):
        return OFF, info
    if kernel.get('error') and kernel.get('error') != 'disabled' and not kernel.get('active'):
        return RED, info
    if drops:
        return YELLOW, info
    return GREEN, info


def overall(lights: list[str]) -> str:
    for light in (RED, YELLOW, GREEN):
        if light in lights:
            return light
    return OFF
