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
    protocol: str = ''              # '' | type code of the link (I, N+, N, N-, F, L, L+, L-)
    ip_only: bool = False           # only destinations with an IP address
    text: str = ''                  # call/alias contains
    alternatives: bool = True       # show alternative ways
    suspects: frozenset = None      # PRIO 96 9.2 'suspect only': ways over these neighbours only (None = off)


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
    hidden: dict = field(default_factory=dict)      # view_prune measured_only: {'dests': n, 'routes': n} it hid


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
    if flt.suspects is not None and not any(r.get('peer') in flt.suspects for r in node.get('routes', []) or ()):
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


def num_routes(node: dict) -> int:
    """ the node's number of ways; a remote GUI's slim row carries only some routes and says how many (P131) """
    count = node.get('num_routes')
    return count if isinstance(count, int) and not isinstance(count, bool) else len(node.get('routes', []) or [])


def ways_count(node: dict) -> int:
    """ the 'ways' column: routes with a transport time; a slim row (P131, remote GUI) counts all its ways, the
    left-out routes' times are not known """
    if node.get('routes_cut'):
        return num_routes(node)
    return sum(1 for r in node.get('routes', []) or [] if r.get('quality'))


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
            item.routes = num_routes(node)
            continue
        net.nodes[call] = NetNode(
            call=call, alias=node.get('alias', ''), kind='dest',
            state=('hidden' if node.get('hidden') else 'up') if reachable else 'down',
            best_peer=node.get('best_peer', ''), hops=node.get('hops', 0), quality=node.get('best_quality', 0),
            ip=node.get('ip', ''), routes=num_routes(node))
        if not reachable:
            net.nodes[call].last_peer = next((r['peer'] for r in node.get('routes', [])
                                              if getattr(net.nodes.get(r['peer']), 'kind', '') == 'link'), '')
        for route in node.get('routes', []):
            if route['peer'] not in net.nodes:
                continue
            if flt.suspects is not None and route['peer'] not in flt.suspects:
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


MEASURED_TYPES = ('I', 'N+', 'N', 'F')
LOCAL_MEASURED = ('L+', 'L-')                # local measurement (last_rtt); L- with data probe (PRIO 112)     # L3RTT / FlexNet run time -> peer my_quality (DEV-NetRom, NETROM>GUI-15)
ROUTE_LEARN = 59999                         # route_quality of a quickly learnt route, not yet reported


def link_measured(peer: dict) -> bool:
    """the run time of this link is measured: I, N+, N, F by L3RTT / FlexNet (my_quality > 0), L+ and L- (PRIO 112,
    quiet measurement with data probe) by the local measurement (last_rtt > 0). Never N- and L (fixed quality)."""
    typ = peer.get('typ', '')
    if typ in MEASURED_TYPES:
        return bool(peer.get('my_quality'))
    return typ in LOCAL_MEASURED and bool(peer.get('last_rtt'))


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
    gone, unmeasured = set(), set()
    for call, node in net.nodes.items():
        if node.kind != 'dest':
            continue
        if hide_no_route and not node.best_peer:
            gone.add(call)
        elif measured_only and not measured.get(call):
            gone.add(call)
            unmeasured.add(call)
    for call in gone:
        del net.nodes[call]
    edges, routes_hidden = [], 0
    for e in net.edges:
        way = e.kind in ('best', 'alt', 'check')
        if e.a in gone or e.b in gone:
            routes_hidden += way and e.b in unmeasured
            continue
        if measured_only and way and e.a not in measured.get(e.b, ()):
            routes_hidden += 1
            continue
        edges.append(e)
    net.edges = edges
    if measured_only:       # user find R83: the switch said nothing when every route was measured
        net.hidden = {'dests': len(unmeasured), 'routes': routes_hidden}
    return net


def measured_note(hidden: dict, tr) -> str:
    """ the count line's tail with 'only measured routes' on (user find R83): what it hid, or that every route
    already runs over measured links - before the switch seemed to do nothing """
    dests, routes = int((hidden or {}).get('dests', 0)), int((hidden or {}).get('routes', 0))
    if not dests and not routes:
        return tr('rt_net_measured_all')
    return tr('rt_net_measured_hidden').format(dests=dests, routes=routes)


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
RING_GAP = 0.02                 # share of the circle between two groups ...
RING_GAPS_MAX = 0.12            # ... but all gaps together at most this share
RING_GROUP_MIN = 3              # a group takes at least the room of this many destinations
RING_LINK_MIN = 2 * math.pi / 18   # every link group at least this wide: link names do not overlap (NETROM-86)
RING_PIECE = math.pi / 3        # a group wider than this gets one anchor per piece of at most this width
RING_ARC_STEP = math.pi / 36    # arcs along the anchor circle are drawn in steps of at most 5 degrees


@dataclass
class RingLayout:
    pos: dict = field(default_factory=dict)         # call -> (x, y) in [-1, 1]
    anchors: dict = field(default_factory=dict)     # link call -> (x, y) of its group anchor (middle of the group)
    group: dict = field(default_factory=dict)       # destination call -> link call ('' = no link known)
    anchor_of: dict = field(default_factory=dict)   # destination call -> (x, y) of its (piece) anchor
    buses: dict = field(default_factory=dict)       # link call -> points along the anchor circle over its group
    angle: dict = field(default_factory=dict)       # call -> angle on the ring (links: middle of the group;
                                                    # unwrapped, increasing along the ring from -pi/2)
    anchor_angle: dict = field(default_factory=dict)    # destination call -> angle of its anchor (unwrapped)


def _on_circle(radius: float, at: float) -> tuple:
    return radius * math.cos(at), radius * math.sin(at)


def _arc(start: float, end: float, radius: float = RING_ANCHOR) -> list:
    """points on the circle from angle start to angle end (both included), steps <= RING_ARC_STEP"""
    steps = max(1, int(math.ceil(abs(end - start) / RING_ARC_STEP)))
    return [_on_circle(radius, start + (end - start) * i / steps) for i in range(steps + 1)]


def ring_path(ring: 'RingLayout', a: str, b: str) -> list:
    """Points of a way a -> b in the schema without chords across the ring (user 22.12., NETROM-86):
    radially in to the anchor circle, along it, radially out. A link to a destination of its own group follows
    the group's bus (same direction as the group), other pairs take the shorter way round. The own node (centre)
    is joined straight."""
    if a not in ring.pos or b not in ring.pos:
        return []
    pa, pb = ring.pos[a], ring.pos[b]
    if a not in ring.angle or b not in ring.angle:
        return [pa, pb]
    start = ring.angle[a]
    if ring.group.get(b) == a and b in ring.anchor_angle:
        end = ring.anchor_angle[b]
    else:
        end = ring.anchor_angle.get(b, ring.angle[b])
        start = ring.anchor_angle.get(a, start)
        diff = (end - start + math.pi) % (2 * math.pi) - math.pi
        end = start + diff
    return [pa] + _arc(start, end) + [pb]


def _group_widths(weights: list, span: float, floor: list) -> list:
    """share span by the weights, but every group with floor[i] at least RING_LINK_MIN (at most an equal share
    of span); the group without a link has no floor"""
    least = min(RING_LINK_MIN, span / len(weights))
    small = set()
    while True:
        rest = span - least * len(small)
        total = sum(w for i, w in enumerate(weights) if i not in small) or 1
        grown = {i for i, w in enumerate(weights) if i not in small and floor[i] and rest * w / total < least}
        if not grown:
            return [least if i in small else rest * w / total for i, w in enumerate(weights)]
        small |= grown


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
    widths = _group_widths([max(RING_GROUP_MIN, len(members)) for _key, members in order], span,
                           [bool(key) for key, _members in order])
    angle = -math.pi / 2
    for (key, members), width in zip(order, widths):
        mid = angle + width / 2
        pieces = max(1, int(math.ceil(width / RING_PIECE - 1e-9)))
        piece_at = [angle + width * (j + 0.5) / pieces for j in range(pieces)]
        if key:
            out.pos[key] = _on_circle(RING_LINK, mid)
            out.anchors[key] = _on_circle(RING_ANCHOR, mid)
            out.angle[key] = mid
            out.buses[key] = _arc(piece_at[0], piece_at[-1]) if pieces > 1 else [out.anchors[key]]
        for index, call in enumerate(members):
            at = angle + width * (index + 0.5) / len(members)
            ring = RING_DEST - (RING_ALTERNATE * (index % 2) if dests > RING_DENSE else 0.0)
            out.pos[call] = _on_circle(ring, at)
            out.angle[call] = at
            if key:
                # one anchor per piece of the group; a small group has one anchor in front of its link
                piece = piece_at[min(pieces - 1, index * pieces // len(members))] if pieces > 1 else mid
                out.anchor_angle[call] = piece
                out.anchor_of[call] = _on_circle(RING_ANCHOR, piece)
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


def mark_spots(x1: float, y1: float, x2: float, y2: float, offset: float = 12.0) -> list:
    """Candidate centres for the lock marks of the edge (x1, y1) -> (x2, y2) (own node -> link), best first: beside
    the line (not on it, not on a name), at several places between the ends, then beyond the link on its spoke
    (a crowded core); on the line only as last resort."""
    length = math.hypot(x2 - x1, y2 - y1) or 1.0
    nx, ny = -(y2 - y1) / length, (x2 - x1) / length
    spots = []
    for share in (0.55, 0.4, 0.7, 0.3, 0.8, 1.35, 1.6):
        px, py = x1 + (x2 - x1) * share, y1 + (y2 - y1) * share
        for side in (1, -1, 2, -2):
            spots.append((px + nx * offset * side, py + ny * offset * side))
    spots.append((x1 + (x2 - x1) * 0.55, y1 + (y2 - y1) * 0.55))
    return spots


def node_label(node: NetNode) -> str:
    return f'{node.alias}:{node.call}' if node.alias else node.call
