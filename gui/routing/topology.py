"""
Network model for the network views (list, schematic, map) – no Tk, unit tested.

build_network(snap, nrr, flt) turns the published engine snapshot into nodes and
edges. Only what the engine knows is shown (ROADMAP 6.5):
    own node, direct links (peers) with their state,
    destinations with best route and alternative routes (one edge per known way),
    reachable / unreachable, IP address of the destination,
    paths measured by NRR (route trace) results.

layout_ring() places them deterministically (sorted by call), so the picture does not
move between refreshes: own node in the centre, links on the inner ring, destinations on
the outer ring as one group per link (best route, else the last known one) with a gap
between the groups; each link stands in front of its group, with one anchor per group.
LabelPlacer is the collision check for the labels of the schematic.
"""
from __future__ import annotations
import math
from dataclasses import dataclass, field

from gui.routing.status_model import link_state

CHECK_EDGE = {'dead': 'down', 'suspect': 'wait', 'probation': 'probation'}


@dataclass
class NetFilter:
    link: str = ''                  # only destinations whose best route runs over this link
    reachable: str = 'all'          # 'all' | 'yes' | 'no'
    max_hops: int = 0               # 0 = any
    protocol: str = ''              # '' | type code of the link (I, N+, N, N-, F, L, L+)
    ip_only: bool = False           # only destinations with an IP address
    text: str = ''                  # call/alias contains
    alternatives: bool = True       # show alternative ways


@dataclass
class NetNode:
    call: str
    alias: str = ''
    kind: str = 'dest'              # 'own' | 'link' | 'dest'
    state: str = ''                 # state tag (common.STATE_COLORS)
    best_peer: str = ''
    hops: int = 0
    quality: int = 0                # transport time (10 ms units)
    ip: str = ''
    typ: str = ''
    routes: int = 0
    last_peer: str = ''             # unreachable destination: link of a known (dead) way, for its ring group


@dataclass
class NetEdge:
    a: str
    b: str
    kind: str                       # 'link' | 'best' | 'alt' | 'nrr' | 'check' (suspect/dead way)
    state: str = ''
    label: str = ''
    lock: str = ''                  # PRIO 10 (P10-3), only 'link' edges: lock marks of the link ('E< E> T')


@dataclass
class Network:
    own: str
    nodes: dict = field(default_factory=dict)       # call -> NetNode
    edges: list = field(default_factory=list)


def _peer_state(peer: dict) -> str:
    if not peer.get('enabled', True):
        return 'off'
    return {'up': 'up', 'static': 'static', 'connecting': 'wait'}.get(link_state(peer), 'down')


def node_matches(node: dict, flt: NetFilter, peer_types: dict) -> bool:
    reachable = bool(node.get('best_quality'))
    if flt.reachable == 'yes' and not reachable:
        return False
    if flt.reachable == 'no' and reachable:
        return False
    if flt.link and node.get('best_peer') != flt.link:
        return False
    if flt.max_hops and node.get('hops', 0) > flt.max_hops:
        return False
    if flt.protocol and peer_types.get(node.get('best_peer', '')) != flt.protocol:
        return False
    if flt.ip_only and not node.get('ip'):
        return False
    if flt.text:
        text = flt.text.upper()
        if text not in node.get('call', '').upper() and text not in str(node.get('alias', '')).upper():
            return False
    return True


def _hop_calls(hops: list) -> list:
    calls = []
    for hop in hops:
        call = hop.get('call') if isinstance(hop, dict) else str(hop)
        call = str(call or '').rstrip('*')
        if call and call != '?':
            calls.append(call)
    return calls


def build_network(snap: dict, nrr: list | None = None, flt: NetFilter | None = None) -> Network:
    flt = flt or NetFilter()
    status = snap.get('status', {})
    own = status.get('node_call', '') or '?'
    net = Network(own=own)
    net.nodes[own] = NetNode(call=own, alias=status.get('alias', ''), kind='own', state='own')
    peer_types = {}
    # route check (Phase 7): suspect -> 'wait', dead or manually blocked -> 'down',
    # probation (released with penalty) -> 'probation'
    checked = {(p['dest'], p['nbr']): CHECK_EDGE.get(p['state'], 'wait')
               for p in (snap.get('check') or {}).get('pairs', []) if p['state'] != 'ok'}
    for dest, nbr in (snap.get('check') or {}).get('manual', []):
        checked[(dest, nbr)] = 'down'
    for peer in snap.get('peers', []):
        call = peer['call']
        peer_types[call] = peer.get('typ', '')
        state = _peer_state(peer)
        net.nodes[call] = NetNode(call=call, alias=peer.get('alias', ''), kind='link', state=state,
                                  typ=peer.get('typ', ''), quality=peer.get('quality', 0))
        net.edges.append(NetEdge(own, call, 'link', state, peer.get('typ', '')))
    for node in snap.get('nodes', []):
        call = node['call']
        if call == own:
            continue
        if not node_matches(node, flt, peer_types):
            continue
        reachable = bool(node.get('best_quality'))
        if call in net.nodes:                       # destination that is also a link
            item = net.nodes[call]
            item.ip, item.hops, item.best_peer = node.get('ip', ''), node.get('hops', 0), node.get('best_peer', '')
            item.routes = len(node.get('routes', []))
            continue
        net.nodes[call] = NetNode(
            call=call, alias=node.get('alias', ''), kind='dest',
            state=('hidden' if node.get('hidden') else 'up') if reachable else 'down',
            best_peer=node.get('best_peer', ''), hops=node.get('hops', 0), quality=node.get('best_quality', 0),
            ip=node.get('ip', ''), routes=len(node.get('routes', [])))
        if not reachable:
            net.nodes[call].last_peer = next((r['peer'] for r in node.get('routes', [])
                                              if getattr(net.nodes.get(r['peer']), 'kind', '') == 'link'), '')
        for route in node.get('routes', []):
            if route['peer'] not in net.nodes:
                continue
            if (call, route['peer']) in checked:
                net.edges.append(NetEdge(route['peer'], call, 'check', checked[(call, route['peer'])]))
                continue
            if route['peer'] == node.get('best_peer'):
                net.edges.append(NetEdge(route['peer'], call, 'best', 'up', str(route.get('lt', ''))))
            elif flt.alternatives:
                net.edges.append(NetEdge(route['peer'], call, 'alt', 'up' if route.get('quality') else 'off',
                                         str(route.get('lt', ''))))
    for result in nrr or []:
        if result.get('status') != 'ok':
            continue
        calls = _hop_calls(result.get('hops', []))
        for index in range(len(calls) - 1):
            a, b = calls[index], calls[index + 1]
            if a in net.nodes and b in net.nodes and a != b:
                net.edges.append(NetEdge(a, b, 'nrr', 'own'))
    return net


VIEW_CFG_KEY = 'gui_routing_net_view'          # POPT_CFG gui_main_parm
VIEW_CFG_DEFAULT = {'measured_only': False, 'hide_no_route': False}     # as before the options existed


def normalize_view_cfg(raw) -> dict:
    """Stored options of schema and map -> complete dict (unknown keys dropped, wrong types: default)."""
    out = dict(VIEW_CFG_DEFAULT)
    if isinstance(raw, dict):
        for key in out:
            if isinstance(raw.get(key), bool):
                out[key] = raw[key]
    return out


MEASURED_TYPES = ('I', 'N+', 'N', 'F')     # L3RTT / FlexNet run time -> peer my_quality (DEV-NetRom, NETROM>GUI-15)
ROUTE_LEARN = 59999                         # route_quality of a quickly learnt route, not yet reported


def link_measured(peer: dict) -> bool:
    """the run time of this link is measured: I, N+, N, F by L3RTT / FlexNet (my_quality > 0), L+ by the local
    measurement (last_rtt > 0). Never N- and L (fixed quality)."""
    typ = peer.get('typ', '')
    if typ in MEASURED_TYPES:
        return bool(peer.get('my_quality'))
    return typ == 'L+' and bool(peer.get('last_rtt'))


def measured_routes(snap: dict) -> dict:
    """dest call -> set of links whose route to it is measured (DEV-NetRom, NETROM>GUI-15): total time > 0
    (quality; not route_quality, that can be > 0 over a dead link), not only learnt (route_quality LEARN), over a
    measured link. Only the first hop is measured; the rest comes from the neighbour's reports."""
    measured_links = {p['call'] for p in snap.get('peers', []) if link_measured(p)}
    out = {}
    for node in snap.get('nodes', []):
        out[node['call']] = {r['peer'] for r in node.get('routes', [])
                             if r.get('quality') and r.get('route_quality') != ROUTE_LEARN
                             and r.get('peer') in measured_links}
    return out


def view_prune(net: Network, snap: dict, measured_only: bool = False, hide_no_route: bool = False) -> Network:
    """Options of schema and map (the list shows every destination of the filter):
    measured_only: only measured routes (measured_routes()); a destination without one is hidden.
    hide_no_route: destinations without a known route (no best link) are hidden - they would lie on top of each
    other on the outer ring. Own node and links always stay. Changes net in place and returns it."""
    if not measured_only and not hide_no_route:
        return net
    measured = measured_routes(snap) if measured_only else {}
    gone = set()
    for call, node in net.nodes.items():
        if node.kind != 'dest':
            continue
        if hide_no_route and not node.best_peer:
            gone.add(call)
        elif measured_only and not measured.get(call):
            gone.add(call)
    for call in gone:
        del net.nodes[call]
    edges = []
    for e in net.edges:
        if e.a in gone or e.b in gone:
            continue
        if measured_only and e.kind in ('best', 'alt', 'check') and e.a not in measured.get(e.b, ()):
            continue
        edges.append(e)
    net.edges = edges
    return net


EDGE_LOCK_MARKS = ('E<', 'E>', 'T')          # the marks of a link that belong on its edge; R/P are per destination


def mark_link_locks(net: Network, locks) -> Network:
    """PRIO 10 (P10-3): put the export/transit marks of the core (snapshot part 'locks', the same short marks as
    in the tab Links) on the edge own node -> link. Blocked ways (R) and probation (P) are already drawn as
    'check' edges of their destination. Changes net in place and returns it."""
    links = ((locks or {}).get('links') or {}) if isinstance(locks, dict) else {}
    for edge in net.edges:
        if edge.kind != 'link':
            continue
        codes = str((links.get(edge.b) or {}).get('codes', '') or '').split()
        edge.lock = ' '.join(c for c in codes if c in EDGE_LOCK_MARKS)
    return net


RING_LINK, RING_ANCHOR, RING_DEST = 0.38, 0.64, 0.82     # radii in the unit square
RING_ALTERNATE = 0.08           # many destinations: every second one this much further in
RING_DENSE = 60                 # from this many destinations on the ring
RING_GAP = 0.035                # share of the circle between two groups ...
RING_GAPS_MAX = 0.25            # ... but all gaps together at most this share
RING_GROUP_MIN = 3              # a group takes at least the room of this many destinations


@dataclass
class RingLayout:
    pos: dict = field(default_factory=dict)         # call -> (x, y) in [-1, 1]
    anchors: dict = field(default_factory=dict)     # link call -> (x, y) of its group anchor
    group: dict = field(default_factory=dict)       # destination call -> link call ('' = no link known)


def layout_ring(net: Network, last_peer: dict | None = None) -> RingLayout:
    """Deterministic schematic layout; last_peer (call -> link call) is what the GUI remembers
    of earlier best routes, so that a destination that lost its way stays in its group."""
    last_peer = last_peer or {}
    out = RingLayout(pos={net.own: (0.0, 0.0)})
    links = sorted(c for c, n in net.nodes.items() if n.kind == 'link')
    groups = {call: [] for call in links}
    rest = []
    for node in net.nodes.values():
        if node.kind != 'dest':
            continue
        key = next((k for k in (node.best_peer, last_peer.get(node.call, ''), node.last_peer) if k in groups), '')
        (groups[key] if key else rest).append(node.call)
        out.group[node.call] = key
    order = [(call, sorted(groups[call])) for call in links] + ([('', sorted(rest))] if rest else [])
    if not order:
        return out
    dests = sum(len(members) for _key, members in order)
    gap = min(RING_GAP, RING_GAPS_MAX / len(order)) if len(order) > 1 else 0.0
    span = 2 * math.pi * (1 - gap * len(order))
    room = sum(max(RING_GROUP_MIN, len(members)) for _key, members in order)
    angle = -math.pi / 2
    for key, members in order:
        width = span * max(RING_GROUP_MIN, len(members)) / room
        mid = angle + width / 2
        if key:
            out.pos[key] = (RING_LINK * math.cos(mid), RING_LINK * math.sin(mid))
            out.anchors[key] = (RING_ANCHOR * math.cos(mid), RING_ANCHOR * math.sin(mid))
        for index, call in enumerate(members):
            at = angle + width * (index + 0.5) / len(members)
            ring = RING_DEST - (RING_ALTERNATE * (index % 2) if dests > RING_DENSE else 0.0)
            out.pos[call] = (ring * math.cos(at), ring * math.sin(at))
        angle += width + 2 * math.pi * gap
    return out


def layout_schematic(net: Network) -> dict:
    """call -> (x, y) in the unit square [-1, 1]; deterministic (positions of layout_ring)."""
    return layout_ring(net).pos


class LabelPlacer:
    """Collision check for labels: a box (x0, y0, x1, y1) is taken only where it overlaps
    no box taken before; forced boxes (own node, links, selection) are always taken."""

    def __init__(self, pad: float = 1.0):
        self.pad = pad
        self.boxes = []

    def free(self, box) -> bool:
        x0, y0, x1, y1 = box
        return not any(x0 < b[2] and b[0] < x1 and y0 < b[3] and b[1] < y1 for b in self.boxes)

    def take(self, box, force: bool = False) -> bool:
        box = (box[0] - self.pad, box[1] - self.pad, box[2] + self.pad, box[3] + self.pad)
        if not force and not self.free(box):
            return False
        self.boxes.append(box)
        return True


def node_label(node: NetNode) -> str:
    return f'{node.alias}:{node.call}' if node.alias else node.call
