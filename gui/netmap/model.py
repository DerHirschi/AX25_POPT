"""
PRIO 101 Netz-Lagebild (SKIZZE_PRIO101.md, N177): the facade answers as the frames draw them. Tk-free, read only,
nothing here asks the core (the frames ask over query_async and hand the answer in).

    graph = parse_graph(answer)            net.graph: {version, built, truncated, stations: [[call, alias, typ, lat,
                                           lon, pos_src, last, flags]], edges: [[a, b, layer, cert, last, n, port,
                                           quality, rtt_ms, dir]]}  (DEV-Core/berichte/SKIZZE_PRIO101_CORE.md 4)
    edges = parse_live_edges(snapshot)     livepath.edges: [[a, b, port, kind, first, last, n, proven]] (Core 2.4a)
    view = build_view(graph, ViewFilter(view='all', layers=..., port=-1, center='', depth=0), now)
                                           what the schema draws: filtered, own surroundings first, at most
                                           max_nodes, ring = hops from the own station(s)
    result = parse_route(answer)           net.route: {dest_known, paths: [{cost, hops: [[a, b, layer, cert, cost]],
                                           connect_hint}], nearest}
    NET/ROM frame (N177.2):
    point = area_point('JO62', graph)      a target point from a locator (2, 4, 6 chars) or a known call
    nodes = nearest_nodes(graph, point)    NET/ROM nodes nearest to it, with distance
    chain = netrom_chain(graph, own, dest) the node connects by hand from here to there (BFS over netrom_link,
                                           proven before reported, better quality first)
    chain_commands(chain)                  ['C MD3NOD', 'C MD5NOD', ...] - text only, never sent here

Every reader takes plain and frozen answers (Mapping / tuple) and skips rows it cannot read; nothing raises.
Python >= 3.8, standard library only (fnc.loc_fnc for locators).
"""
import heapq
import math
from collections import deque
from collections.abc import Mapping
from dataclasses import dataclass, field

from gui.netmap.styles import CERTS, DEFAULT_LAYERS, LAYERS

MAX_NODES = 300             # stations drawn in the schema (the rest in the list, 'truncated' in the status line)
OWN = 'own'
CERT_RANK = {c: i for i, c in enumerate(CERTS)}     # proven 0 < reported 1 < uncertain 2
VIEWS = {
    'all': frozenset(LAYERS),
    'ax25': frozenset(('ax25',)),
    'netrom': frozenset(('netrom_link', 'netrom_route')),
    'live': frozenset(LAYERS),          # the edges come from livepath.edges
}
# livepath.edges kind (Core D3) -> (layer, certainty when proven, when not)
LIVE_KINDS = {'digi': ('ax25', 'proven', 'reported'), 'node_ax25': ('ax25', 'reported', 'uncertain'),
              'netrom': ('netrom_link', 'reported', 'uncertain'), 'uncertain': ('onward', 'uncertain', 'uncertain')}
EARTH_KM = 6371.0
UNKNOWN_QUALITY = 0      # NET/ROM quality 0..255 (Core 4, higher = better) of a link without one: last


def _s(value) -> str:
    return str(value).strip().upper() if value is not None else ''


def _f(value):
    try:
        out = float(value)
    except (TypeError, ValueError):
        return None
    return out if math.isfinite(out) else None


def _i(value, default=0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _rows(answer, key) -> list:
    rows = answer.get(key) if isinstance(answer, Mapping) else None
    return list(rows) if isinstance(rows, (list, tuple)) else []


def norm_call(call) -> str:
    """ -0 away, SSID kept (Core 2.5) """
    call = _s(call)
    return call[:-2] if call.endswith('-0') else call


@dataclass
class Station:
    call: str
    alias: str = ''
    typ: str = 'unknown'
    lat: float = None
    lon: float = None
    pos_src: str = ''
    last: float = None
    flags: tuple = ()

    @property
    def unproven(self) -> bool:
        return 'unproven' in self.flags

    @property
    def has_pos(self) -> bool:
        return self.lat is not None and self.lon is not None

    @property
    def approx(self) -> bool:
        """ the position is the middle of a locator field: drawn as a hollow marker """
        return self.pos_src in ('loc', 'locator', 'mh_loc', 'userdb_loc') or 'approx' in self.flags


@dataclass
class Edge:
    a: str
    b: str
    layer: str
    cert: str = 'uncertain'
    last: float = None
    n: int = 1
    port: int = -1
    quality: int = None
    rtt_ms: int = None
    dir: str = 'both'

    @property
    def key(self) -> tuple:
        return (min(self.a, self.b), max(self.a, self.b), self.layer)


@dataclass
class Graph:
    version: int = 0
    built: float = None
    truncated: int = 0
    stations: dict = field(default_factory=dict)     # call -> Station
    edges: list = field(default_factory=list)

    def own_calls(self) -> list:
        return sorted(c for c, s in self.stations.items() if s.typ == OWN)


def parse_station(row):
    if not isinstance(row, (list, tuple)) or not row:
        return None
    row = list(row) + [None] * (8 - len(row))
    call = norm_call(row[0])
    if not call:
        return None
    flags = row[7]
    if isinstance(flags, str):
        flags = tuple(f for f in flags.replace(',', ' ').split() if f)
    elif isinstance(flags, (list, tuple, set, frozenset)):
        flags = tuple(str(f) for f in flags)
    else:
        flags = ()
    lat, lon = _f(row[3]), _f(row[4])
    if lat is not None and not -90 <= lat <= 90 or lon is not None and not -180 <= lon <= 180:
        lat = lon = None
    return Station(call, str(row[1] or ''), str(row[2] or 'unknown'), lat, lon, str(row[5] or ''), _f(row[6]),
                   flags)


def parse_edge(row):
    if not isinstance(row, (list, tuple)) or len(row) < 3:
        return None
    row = list(row) + [None] * (10 - len(row))
    a, b, layer = norm_call(row[0]), norm_call(row[1]), str(row[2] or '')
    if not a or not b or a == b or layer not in LAYERS:
        return None
    cert = str(row[3] or 'uncertain')
    if cert not in CERT_RANK:
        cert = 'uncertain'
    quality = _i(row[7], None) if row[7] is not None else None
    rtt = _i(row[8], None) if row[8] is not None else None
    direction = str(row[9] or 'both')
    return Edge(a, b, layer, cert, _f(row[4]), max(1, _i(row[5], 1)), _i(row[6], -1), quality, rtt,
                direction if direction in ('ab', 'ba', 'both') else 'both')


def parse_graph(answer) -> Graph:
    """ net.graph -> Graph; unknown rows are skipped, a call of an edge without its station row gets one """
    graph = Graph(version=_i(answer.get('version')) if isinstance(answer, Mapping) else 0,
                  built=_f(answer.get('built')) if isinstance(answer, Mapping) else None,
                  truncated=_i(answer.get('truncated')) if isinstance(answer, Mapping) else 0)
    for row in _rows(answer, 'stations'):
        st = parse_station(row)
        if st is not None:
            graph.stations[st.call] = st
    seen = {}
    for row in _rows(answer, 'edges'):
        edge = parse_edge(row)
        if edge is None:
            continue
        old = seen.get(edge.key)
        if old is not None:          # the same (a, b, layer) twice: the stronger certainty, n added (Core 2.5)
            if CERT_RANK[edge.cert] < CERT_RANK[old.cert]:
                old.cert = edge.cert
            old.n += edge.n
            old.last = max(x for x in (old.last, edge.last, 0.0) if x is not None) or None
            continue
        seen[edge.key] = edge
        graph.edges.append(edge)
        for call in (edge.a, edge.b):
            graph.stations.setdefault(call, Station(call))
    return graph


def parse_live_edges(snapshot) -> list:
    """ livepath.edges (Core 2.4a: a, b, port, kind, first, last, n, proven) as Edge """
    rows = snapshot.get('edges') if isinstance(snapshot, Mapping) else snapshot
    out = []
    for row in rows if isinstance(rows, (list, tuple)) else ():
        if not isinstance(row, (list, tuple)) or len(row) < 4:
            continue
        row = list(row) + [None] * (8 - len(row))
        a, b = norm_call(row[0]), norm_call(row[1])
        layer, yes, no = LIVE_KINDS.get(str(row[3] or ''), LIVE_KINDS['uncertain'])
        if a and b and a != b:
            out.append(Edge(a, b, layer, yes if row[7] else no, _f(row[5]), max(1, _i(row[6], 1)), _i(row[2], -1)))
    return out


# ---------------------------------------------------------------- the view
@dataclass
class ViewFilter:
    view: str = 'all'
    layers: frozenset = DEFAULT_LAYERS
    port: int = -1
    show_uncertain: bool = True
    center: str = ''            # surroundings of this call ('' = all)
    depth: int = 0              # hops around center (0 = all)
    max_nodes: int = MAX_NODES


@dataclass
class View:
    stations: dict = field(default_factory=dict)     # call -> Station (drawn)
    edges: list = field(default_factory=list)
    rings: dict = field(default_factory=dict)        # call -> hops from the own station(s), None: not reached
    cut: int = 0                                      # stations left out (max_nodes)
    without_pos: int = 0
    center: str = ''


def _adjacent(edges) -> dict:
    adj = {}
    for e in edges:
        adj.setdefault(e.a, set()).add(e.b)
        adj.setdefault(e.b, set()).add(e.a)
    return adj


def hops_from(starts, edges) -> dict:
    adj = _adjacent(edges)
    dist = {s: 0 for s in starts}
    todo = deque(starts)
    while todo:
        call = todo.popleft()
        for nxt in sorted(adj.get(call, ())):
            if nxt not in dist:
                dist[nxt] = dist[call] + 1
                todo.append(nxt)
    return dist


def _edge_shown(edge, flt) -> bool:
    if edge.layer not in VIEWS.get(flt.view, VIEWS['all']) or edge.layer not in flt.layers:
        return False
    if edge.cert == 'uncertain' and not flt.show_uncertain:
        return False
    return flt.port < 0 or edge.port in (-1, flt.port)


def build_view(graph: Graph, flt: ViewFilter = None, now: float = None) -> View:
    """ the stations and edges to draw: filtered by view, layers, port and certainty; around center with depth;
    the own surroundings first, then the newest, at most max_nodes """
    flt = flt or ViewFilter()
    edges = [e for e in graph.edges if _edge_shown(e, flt)]
    own = [c for c in graph.own_calls()]
    center = norm_call(flt.center)
    if center and center in graph.stations and flt.depth > 0:
        near = hops_from([center], edges)
        keep = {c for c, d in near.items() if d <= flt.depth}
        edges = [e for e in edges if e.a in keep and e.b in keep]
    calls = {c for e in edges for c in (e.a, e.b)} | set(own)
    if center in graph.stations:
        calls.add(center)
    rings = hops_from(own or ([center] if center else []), edges)

    def order(call):
        st = graph.stations.get(call) or Station(call)
        ring = rings.get(call)
        return (0 if st.typ == OWN or call == center else 1, ring if ring is not None else 99, -(st.last or 0), call)
    ordered = sorted(calls, key=order)
    limit = max(1, int(flt.max_nodes or MAX_NODES))
    shown = set(ordered[:limit])
    view = View(center=center if center in graph.stations else '')
    view.cut = max(0, len(ordered) - limit)
    for call in ordered[:limit]:
        st = graph.stations.get(call) or Station(call)
        view.stations[call] = st
        view.rings[call] = rings.get(call)
        if not st.has_pos:
            view.without_pos += 1
    view.edges = [e for e in edges if e.a in shown and e.b in shown]
    return view


# ---------------------------------------------------------------- route search
@dataclass
class Hop:
    a: str
    b: str
    layer: str
    cert: str
    cost: float = None


@dataclass
class Path:
    cost: float = None
    hops: list = field(default_factory=list)
    connect_hint: str = ''

    @property
    def uncertain(self) -> int:
        return sum(1 for h in self.hops if h.cert == 'uncertain')

    @property
    def calls(self) -> list:
        out = [self.hops[0].a] if self.hops else []
        return out + [h.b for h in self.hops]


@dataclass
class RouteResult:
    dest: str = ''
    dest_known: bool = False
    paths: list = field(default_factory=list)
    nearest: str = ''


def parse_route(answer, dest: str = '') -> RouteResult:
    out = RouteResult(dest=norm_call(dest))
    if not isinstance(answer, Mapping):
        return out
    out.dest_known = bool(answer.get('dest_known'))
    out.nearest = norm_call(answer.get('nearest'))
    for raw in _rows(answer, 'paths'):
        if not isinstance(raw, Mapping):
            continue
        hops = []
        for row in _rows(raw, 'hops'):
            if isinstance(row, (list, tuple)) and len(row) >= 3:
                row = list(row) + [None] * (5 - len(row))
                cert = str(row[3] or 'uncertain')
                hops.append(Hop(norm_call(row[0]), norm_call(row[1]), str(row[2]),
                                cert if cert in CERT_RANK else 'uncertain', _f(row[4])))
        if hops:
            out.paths.append(Path(_f(raw.get('cost')), hops, str(raw.get('connect_hint') or '')))
    return out


def connect_hint(path: Path) -> str:
    """ the connect proposal of a path when the core gave none: AX.25 digis 'C DEST via D1 D2', NET/ROM or
    onward hops as node connects one by one """
    if path.connect_hint or not path.hops:
        return path.connect_hint
    calls = path.calls
    if all(h.layer == 'ax25' for h in path.hops):
        digis = calls[1:-1]
        return f'C {calls[-1]}' + (' via ' + ' '.join(digis) if digis else '')
    return ' → '.join(f'C {c}' for c in calls[1:])


# ---------------------------------------------------------------- NET/ROM frame (N177.2)
def _field_point(text: str):
    """ a locator of 2, 4, 6 or 8 characters -> (lat, lon) of its middle; None if none """
    loc = _s(text)
    if len(loc) == 2 and 'A' <= loc[0] <= 'R' and 'A' <= loc[1] <= 'R':
        return (ord(loc[1]) - 65) * 10 - 90 + 5.0, (ord(loc[0]) - 65) * 20 - 180 + 10.0
    if len(loc) in (4, 6, 8):
        from fnc.loc_fnc import is_valid_locator, locator_to_coordinates
        if is_valid_locator(loc):
            lat, lon = locator_to_coordinates(loc)
            return float(lat), float(lon)
    return None


def area_point(text: str, graph: Graph = None):
    """ the target point: a known station with a position, else a locator field; None """
    call = norm_call(text)
    st = graph.stations.get(call) if graph is not None else None
    if st is not None and st.has_pos:
        return st.lat, st.lon
    return _field_point(text)


def distance_km(a, b) -> float:
    lat1, lon1, lat2, lon2 = map(math.radians, (a[0], a[1], b[0], b[1]))
    h = math.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    return 2 * EARTH_KM * math.asin(min(1.0, math.sqrt(h)))


def netrom_nodes(graph: Graph) -> set:
    return {c for e in graph.edges if e.layer.startswith('netrom') for c in (e.a, e.b)} - set(graph.own_calls())


def nearest_nodes(graph: Graph, point, count: int = 8) -> list:
    """ [(call, km)] of the NET/ROM nodes with a position, nearest to point first """
    if point is None:
        return []
    out = []
    for call in netrom_nodes(graph):
        st = graph.stations.get(call)
        if st is not None and st.has_pos:
            out.append((call, round(distance_km(point, (st.lat, st.lon)), 1)))
    return sorted(out, key=lambda x: (x[1], x[0]))[:max(0, count)]


def netrom_chain(graph: Graph, own: str, dest: str) -> list:
    """ [Edge] of the node connects from own to dest over netrom_link edges: fewest hops, among them proven before
    reported, then the better NET/ROM quality (0..255, summed as 255 - q); [] without a way. Uncertain links are
    not taken """
    own, dest = norm_call(own), norm_call(dest)
    links = [e for e in graph.edges if e.layer == 'netrom_link' and e.cert != 'uncertain']
    adj = {}
    for e in links:
        adj.setdefault(e.a, []).append((e.b, e))
        adj.setdefault(e.b, []).append((e.a, e))
    best = {own: (0, 0, 0)}
    via = {}
    heap = [((0, 0, 0), own)]
    while heap:
        cost, call = heapq.heappop(heap)
        if cost > best.get(call, cost):
            continue                # an older, worse entry
        for nxt, e in sorted(adj.get(call, ()), key=lambda x: x[0]):
            cand = (cost[0] + 1, cost[1] + CERT_RANK[e.cert],
                    cost[2] + 255 - (e.quality if e.quality is not None else UNKNOWN_QUALITY))
            if nxt not in best or cand < best[nxt]:
                best[nxt], via[nxt] = cand, (call, e)
                heapq.heappush(heap, (cand, nxt))
    if dest not in via:
        return []
    chain, call = [], dest
    while call != own:
        prev, e = via[call]
        chain.append(Edge(prev, call, e.layer, e.cert, e.last, e.n, e.port, e.quality, e.rtt_ms))
        call = prev
    return chain[::-1]


def chain_commands(chain: list) -> list:
    """ the connects to type by hand, one per node - text only """
    return [f'C {e.b}' for e in chain]


# ---------------------------------------------------------------- FWD frame (bbs.fwd_net, BBS sketch 4)
@dataclass
class FwdNet:
    graph: Graph = field(default_factory=Graph)
    partners: dict = field(default_factory=dict)    # call -> {bps, runs, aborts, down, fail_since, ...}
    origins: list = field(default_factory=list)     # [(origin, via, n, med_hops)]
    days: int = 0
    more: bool = False


def parse_fwd_net(answer) -> FwdNet:
    """ bbs.fwd_net -> FwdNet: the boxes as 'bbs' stations (the own one as own), the forward edges as layer bbs,
    proven when seen in the own forward (src or dst is the own box), else reported """
    out = FwdNet()
    if not isinstance(answer, Mapping):
        return out
    own = norm_call(answer.get('own'))
    out.days, out.more = _i(answer.get('days')), bool(answer.get('more'))
    g = out.graph
    if own:
        g.stations[own] = Station(own, typ=OWN)
    for node in _rows(answer, 'nodes'):
        if not isinstance(node, Mapping):
            continue
        call = norm_call(node.get('call'))
        if not call:
            continue
        flags = tuple(f for f in ('partner', 'passive') if node.get(f))
        st = g.stations.get(call) or Station(call, typ='bbs')
        st.alias = str(node.get('address') or node.get('region') or '')
        st.last = _f(node.get('last'))
        st.flags = flags
        g.stations[call] = st
    seen = {}
    for raw in _rows(answer, 'edges'):
        if not isinstance(raw, Mapping):
            continue
        a, b = norm_call(raw.get('src')), norm_call(raw.get('dst'))
        if not a or not b or a == b:
            continue
        edge = Edge(a, b, 'bbs', 'proven' if own in (a, b) else 'reported', _f(raw.get('last_day')),
                    max(1, _i(raw.get('n'), 1)), dir='ab')
        old = seen.get(edge.key)
        if old is not None:
            old.n += edge.n
            old.dir = 'both'
            continue
        seen[edge.key] = edge
        g.edges.append(edge)
        for call in (a, b):
            g.stations.setdefault(call, Station(call, typ='bbs'))
    for raw in _rows(answer, 'origins'):
        if isinstance(raw, Mapping) and raw.get('origin'):
            out.origins.append((norm_call(raw.get('origin')), norm_call(raw.get('via')), _i(raw.get('n')),
                                _f(raw.get('med_hops'))))
    parts = answer.get('partners')
    if isinstance(parts, Mapping):
        out.partners = {norm_call(k): dict(v) for k, v in parts.items() if isinstance(v, Mapping)}
    return out
