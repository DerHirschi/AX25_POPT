"""
PRIO 101 Netz-Lagebild (doc/protokolle/NETZ_LAGEBILD.md, SKIZZE_PRIO101.md, N177): the facade answers as the frames
draw them. Tk-free, read only, nothing here asks the core (the frames ask over query_async and hand the answer in).

    graph = parse_graph(answer)            net.graph (spec 7): stations [[call, alias, typ, lat, lon, pos_src, last,
                                           flags]], edges [[a, b, layer, cert, last, n, port, quality, rtt_ms, dir,
                                           kind]]; layer netrom -> its kind netrom_link / netrom_route, layer live ->
                                           the layer of its kind (Edge.live set)
    view = build_view(graph, ViewFilter(view='all', layers=..., port=-1, center='', depth=0))
                                           what the schema draws: filtered, own surroundings first, at most
                                           max_nodes, ring = hops from the own station(s)
    result = parse_route(answer)           net.route (spec 5.3): AX.25 ways with their connect text, nearest
    nr = parse_nr_route(answer)            net.nr_route (spec 6.4): chains of hand connects, ambiguous, nearest,
                                           nrr_hint - the GUI only shows them, nothing is sent
    NET/ROM frame (N177.2): point = area_point('JO62', graph); nodes = nearest_nodes(graph, point)
    fwd = parse_fwd_net(answer)            bbs.fwd_net (bbs_forward.md 3.20)

Every reader takes plain and frozen answers (Mapping / tuple) and skips rows it cannot read; nothing raises.
Python >= 3.8, standard library only (fnc.loc_fnc for locators).
"""
import math
from collections import deque
from collections.abc import Mapping
from dataclasses import dataclass, field, replace

from gui.netmap.styles import CERTS, DEFAULT_LAYERS, LAYERS

MAX_NODES = 300             # stations drawn in the schema (the rest in the list, 'truncated' in the status line)
OWN = 'own'
CERT_RANK = {c: i for i, c in enumerate(CERTS)}     # proven 0 < reported 1 < uncertain 2
VIEWS = {
    'all': frozenset(LAYERS),
    'ax25': frozenset(('ax25',)),
    'netrom': frozenset(('netrom_link', 'netrom_route')),
    'live': frozenset(LAYERS),          # only the edges of the live edge list (Edge.live)
}
# kind of a live edge (spec 4.1) -> the layer it is drawn in
LIVE_LAYER = {'digi': 'ax25', 'dest': 'ax25', 'node_ax25': 'ax25', 'netrom': 'netrom_link', 'uncertain': 'onward'}
NETROM_KINDS = ('netrom_link', 'netrom_route')
EARTH_KM = 6371.0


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


# ------------------------------------------------------------------------------------------------ kept filters
FILTER_CFG_KEY = 'gui_netmap_filters'       # POPT_CFG gui_main_parm (R72 list check #14)
FILTER_DEFAULT = {'view': 'all', 'mode': 'schema', 'uncertain': True, 'netrom': False, 'bbs': False,
                  'span': 24, 'port': -1, 'depth': '1', 'legend': False, 'rep': False}
FILTER_CHOICES = {'view': ('all', 'ax25', 'netrom', 'live'), 'mode': ('schema', 'map', 'list'),
                  'span': (24, 168, 720), 'depth': ('1', '2', '3')}


def normalize_filters(raw) -> dict:
    """ the kept filters of the Lagebild -> complete dict: unknown keys dropped, a wrong type or value the factory
    value. The surroundings of a call (a search) are not kept """
    out = dict(FILTER_DEFAULT)
    if not isinstance(raw, Mapping):
        return out
    for key, default in FILTER_DEFAULT.items():
        value = raw.get(key)
        if isinstance(default, bool):
            ok = isinstance(value, bool)
        elif isinstance(default, int):
            ok = isinstance(value, int) and not isinstance(value, bool)
        else:
            ok = isinstance(value, str)
        if ok and key in FILTER_CHOICES:
            ok = value in FILTER_CHOICES[key]
        if ok and key == 'port':
            ok = value >= -1
        if ok:
            out[key] = value
    return out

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
        return 'unproven' in self.flags or '?' in self.flags       # spec 3.3: call_unproven gets '?'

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
    kind: str = ''
    live: bool = False              # from the live edge list (layer live of net.graph)

    @property
    def key(self) -> tuple:
        return (min(self.a, self.b), max(self.a, self.b), self.layer, self.live)


@dataclass
class Graph:
    version: int = 0
    built: float = None
    truncated: int = 0
    stations: dict = field(default_factory=dict)     # call -> Station
    edges: list = field(default_factory=list)
    reported: dict = field(default_factory=dict)     # NETX 3.5.1: (call, call) sorted -> [Reported] (tooltips)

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
        flags = tuple(f for f in flags.replace(',', ' ').split() if f) if ' ' in flags or ',' in flags \
            else ((flags,) if flags else ())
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
    row = list(row) + [None] * (11 - len(row))
    a, b, layer, kind = norm_call(row[0]), norm_call(row[1]), str(row[2] or ''), str(row[10] or '')
    live = layer == 'live'
    if layer == 'netrom':
        layer = kind if kind in NETROM_KINDS else 'netrom_link'
    elif live:
        layer = LIVE_LAYER.get(kind, 'onward')
    if not a or not b or a == b or layer not in LAYERS:
        return None
    cert = str(row[3] or 'uncertain')
    if cert not in CERT_RANK:
        cert = 'uncertain'
    quality = _i(row[7], None) if row[7] is not None else None
    rtt = _i(row[8], None) if row[8] is not None else None
    direction = str(row[9] or 'both')
    return Edge(a, b, layer, cert, _f(row[4]), max(1, _i(row[5], 1)), _i(row[6], -1), quality, rtt,
                direction if direction in ('ab', 'ba', 'both') else 'both', kind, live)


REP_TEXT_MAX = 12          # a call of the net in a tooltip: short (fremder Text, GUI-2>CORE-8)
REP_ROWS_MAX = 5000        # SECURITY>CORE-178 KANN: reported rows read at most (data of the net), ...
REP_PER_PAIR_MAX = 3       # ... and per pair (the tooltip shows at most 3)
REP_STATES = ('ok', 'bad', 'unknown')


@dataclass
class Reported:
    """ NETX 3.5.1: one reported edge of net.graph 'reported' - who reported it and what; shown False: an own edge
        of the pair is drawn instead (the report only in its tooltip) """
    kind: str
    by: str
    asof: float = None
    signed: bool = False
    state: str = 'unknown'
    medium: str = ''
    ok_pct: int = None
    hops: int = None
    shown: bool = True


def _net_text(value, max_len: int = REP_TEXT_MAX) -> str:
    """ text from the net for a tooltip: printable only, short """
    text = ''.join(c for c in str(value if value is not None else '') if c.isprintable())
    return text[:max_len]


def parse_reported(row):
    """ [a, b, kind, by, asof, signed, state, medium, ok_pct, hops, key, shown] -> ((a, b) sorted, Reported) """
    if not isinstance(row, (list, tuple)) or len(row) < 4:
        return None
    row = list(row) + [None] * (12 - len(row))
    a, b = norm_call(row[0]), norm_call(row[1])
    if not a or not b or a == b:
        return None
    ok_pct, hops = _i(row[8], None), _i(row[9], None)
    rep = Reported(kind=_net_text(row[2], 8), by=_net_text(norm_call(row[3])), asof=_f(row[4]),
                   signed=row[5] is True, state=row[6] if row[6] in REP_STATES else 'unknown',
                   medium=row[7] if row[7] in ('R', 'I') else '',
                   ok_pct=ok_pct if ok_pct is not None and 0 <= ok_pct <= 100 else None,
                   hops=hops if hops is not None and 0 <= hops <= 255 else None, shown=row[11] is not False)
    return (min(a, b), max(a, b)), rep


def parse_graph(answer) -> Graph:
    """ net.graph -> Graph; unknown rows are skipped, a call of an edge without its station row gets one """
    ok = isinstance(answer, Mapping)
    cut = answer.get('truncated') if ok else 0
    if isinstance(cut, Mapping):                    # spec 7: {stations, edges}
        cut = _i(cut.get('stations')) + _i(cut.get('edges'))
    graph = Graph(version=_i(answer.get('version')) if ok else 0, built=_f(answer.get('built')) if ok else None,
                  truncated=_i(cut))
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
    for row in list(_rows(answer, 'reported'))[:REP_ROWS_MAX]:
        got = parse_reported(row)
        if got is not None:
            pair = graph.reported.setdefault(got[0], [])
            if len(pair) < REP_PER_PAIR_MAX:
                pair.append(got[1])
    return graph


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
    rings: dict = field(default_factory=dict)        # call -> hops from the center or the own station(s), None: not reached
    cut: int = 0                                      # stations left out (max_nodes)
    without_pos: int = 0
    center: str = ''
    no_hit: str = ''                                  # R83 (user): the surroundings asked for a call the picture lacks
    no_hit_port: int = -1                             # ... or one not seen on this port (port filter)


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
    if flt.view == 'live' and not edge.live:
        return False
    if flt.view == 'netrom':
        if edge.layer not in NETROM_KINDS:
            return False
    elif edge.layer not in VIEWS.get(flt.view, VIEWS['all']) or edge.layer not in flt.layers:
        return False
    if edge.cert == 'uncertain' and not flt.show_uncertain:
        return False
    return flt.port < 0 or edge.port in (-1, flt.port)


def on_port(result: 'RouteResult', port: int) -> 'RouteResult':
    """ R83 (user): the ways of net.route (over every port, the query has no port) that leave on port - the
    same port filter as the picture and the list; port < 0: all """
    if port < 0:
        return result
    return replace(result, paths=[p for p in result.paths if p.port == port])


def find_station(graph: Graph, name) -> str:
    """ the call of the station name stands for: the call itself (any case, -0 away) or a NET/ROM alias of a
    station; '' when the picture has none """
    call = norm_call(name)
    if not call:
        return ''
    if call in graph.stations:
        return call
    return next((c for c, st in sorted(graph.stations.items()) if _s(st.alias) == call), '')


def build_view(graph: Graph, flt: ViewFilter = None, now: float = None) -> View:
    """ the stations and edges to draw: filtered by view, layers, port and certainty; around center with depth;
    the own surroundings first, then the newest, at most max_nodes """
    flt = flt or ViewFilter()
    edges = []
    drawn = {}
    for e in graph.edges:               # a live edge and a source edge of the same hop: drawn once, the stronger
        if not _edge_shown(e, flt):
            continue
        pair = e.key[:3]
        old = drawn.get(pair)
        if old is None:
            drawn[pair] = len(edges)
            edges.append(e)
        elif CERT_RANK[e.cert] < CERT_RANK[edges[old].cert]:
            edges[old] = e
    own = [c for c in graph.own_calls()]
    center = find_station(graph, flt.center)
    if norm_call(flt.center) and not center:
        # R83 (user): no hit for the surroundings - nothing drawn and said so, never the own picture instead
        return View(no_hit=norm_call(flt.center))
    if center and flt.port >= 0 and not any(center in (e.a, e.b) and e.port == flt.port for e in graph.edges):
        # R83 (user): "the station was never seen on port 0, so nothing should show there" - the call alone, without
        # one edge on the port, is no surroundings on it (the core keeps the asked call in the part)
        return View(no_hit=center, no_hit_port=flt.port)
    if center and flt.depth > 0:
        near = hops_from([center], edges)
        keep = {c for c, d in near.items() if d <= flt.depth}
        edges = [e for e in edges if e.a in keep and e.b in keep]
    calls = {c for e in edges for c in (e.a, e.b)}
    if center:
        # R83 (user): the surroundings of a call count their hops from it (hop 0), the own station only when it is
        # in them - it was always added and the hops counted from it, the list looked like the own surroundings
        calls.add(center)
        rings = hops_from([center], edges)
    else:
        calls |= set(own)
        rings = hops_from(own, edges)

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
    cert: str
    cost: float = None
    reason: str = ''
    link: str = 'digi'              # PRIO 144 (spec 5.4): digi | node_connect | netrom


@dataclass
class Stage:
    """ PRIO 144 (spec 5.4): one connect of a chain, typed at 'at' (stage 1: the own call) """
    at: str
    kind: str = 'ax25'              # ax25 | node_connect | netrom
    to: str = ''
    via: list = field(default_factory=list)
    port: int = -1
    cert: str = 'uncertain'
    connect: str = ''


@dataclass
class Path:
    cost: float = None
    hops: list = field(default_factory=list)
    connect: str = ''
    mode: str = ''
    port: int = -1
    kind: str = 'ax25'              # PRIO 144: ax25 | mixed (over nodes)
    stages: list = field(default_factory=list)

    @property
    def digis(self) -> list:
        """ the digis of stage 1 (an AX.25 way: every call between the own station and the destination) """
        if self.stages:
            return list(self.stages[0].via)
        return self.calls[1:-1]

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
    nearest_reason: str = ''
    truncated: bool = False


def _cert(value) -> str:
    value = str(value or 'uncertain')
    return value if value in CERT_RANK else 'uncertain'


def _nearest(raw):
    if isinstance(raw, Mapping):
        return norm_call(raw.get('call')), str(raw.get('reason') or '')
    return norm_call(raw), ''


def parse_route(answer, dest: str = '') -> RouteResult:
    """ net.route (spec 5.3): paths [{mode, cost, hops: [[a, b, cert, cost, reason]], connect, port}] """
    out = RouteResult(dest=norm_call(dest))
    if not isinstance(answer, Mapping):
        return out
    out.dest = norm_call(answer.get('dest')) or out.dest
    out.dest_known = bool(answer.get('dest_known'))
    out.nearest, out.nearest_reason = _nearest(answer.get('nearest'))
    out.truncated = bool(answer.get('truncated'))
    for raw in _rows(answer, 'paths'):
        if not isinstance(raw, Mapping):
            continue
        hops = []
        for row in _rows(raw, 'hops'):
            if isinstance(row, (list, tuple)) and len(row) >= 2:
                row = list(row) + [None] * (6 - len(row))
                hops.append(Hop(norm_call(row[0]), norm_call(row[1]), _cert(row[2]), _f(row[3]), str(row[4] or ''),
                                str(row[5] or 'digi')))
        if hops:
            kind = str(raw.get('kind') or 'ax25')
            out.paths.append(Path(_f(raw.get('cost')), hops, str(raw.get('connect') or ''), str(raw.get('mode') or ''),
                                  _i(raw.get('port'), -1), kind if kind in ('ax25', 'mixed') else 'ax25',
                                  _stages(raw)))
    return out


def _stages(raw) -> list:
    out = []
    for st in _rows(raw, 'stages'):
        if not isinstance(st, Mapping):
            continue
        via = [norm_call(c) for c in (st.get('via') or ()) if norm_call(c)]
        out.append(Stage(norm_call(st.get('at')), str(st.get('kind') or 'ax25'), norm_call(st.get('to')), via,
                         _i(st.get('port'), -1), _cert(st.get('cert')), str(st.get('connect') or '')))
    return out


def connect_hint(path: Path) -> str:
    """ the core's connect text; without one (more than 8 digis: spec 5.3 too_many_digis) the way as calls """
    if path.connect or not path.hops:
        return path.connect
    return ' > '.join(path.calls)


# ---------------------------------------------------------------- NET/ROM route search (spec 6.4)
@dataclass
class NrLink:
    frm: str
    to: str
    alias: str = ''
    cert: str = 'uncertain'
    reason: str = ''
    args: dict = field(default_factory=dict)
    connect: str = ''
    port: int = -1


@dataclass
class NrChain:
    cost: float = None
    mode: str = ''
    links: list = field(default_factory=list)
    uncertain: bool = False

    @property
    def steps(self) -> list:
        return [link.connect for link in self.links]


@dataclass
class NrResult:
    dest: str = ''
    resolved: str = ''
    dest_kind: str = 'unknown'
    ambiguous: list = field(default_factory=list)
    chains: list = field(default_factory=list)
    nearest: str = ''
    nearest_reason: str = ''
    nrr_node: str = ''
    nrr_possible: bool = False
    truncated: bool = False


def parse_nr_route(answer, dest: str = '') -> NrResult:
    out = NrResult(dest=_s(dest))
    if not isinstance(answer, Mapping):
        return out
    out.dest = _s(answer.get('dest')) or out.dest
    out.resolved = norm_call(answer.get('dest_resolved'))
    out.dest_kind = str(answer.get('dest_kind') or 'unknown')
    out.ambiguous = [norm_call(c) for c in _rows(answer, 'ambiguous') if norm_call(c)]
    out.nearest, out.nearest_reason = _nearest(answer.get('nearest'))
    hint = answer.get('nrr_hint')
    if isinstance(hint, Mapping):
        out.nrr_node, out.nrr_possible = norm_call(hint.get('node')), bool(hint.get('possible'))
    out.truncated = bool(answer.get('truncated'))
    for raw in _rows(answer, 'chains'):
        if not isinstance(raw, Mapping):
            continue
        links = []
        for link in _rows(raw, 'links'):
            if not isinstance(link, Mapping) or not norm_call(link.get('to')):
                continue
            args = link.get('args')
            links.append(NrLink(norm_call(link.get('from')), norm_call(link.get('to')), str(link.get('alias') or ''),
                                _cert(link.get('cert')), str(link.get('reason') or ''),
                                dict(args) if isinstance(args, Mapping) else {},
                                str(link.get('connect') or '') or 'C ' + norm_call(link.get('to')),
                                _i(link.get('port'), -1)))
        if links:
            out.chains.append(NrChain(_f(raw.get('cost')), str(raw.get('mode') or ''), links,
                                      bool(raw.get('uncertain')) or any(lk.cert == 'uncertain' for lk in links)))
    return out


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


NODE_ROWS_MAX = 500
HORIZON_TT = 60000                      # NET/ROM transport time 'unreachable' (10 ms, core/netgraph/nr_route)


def _route_dest(edge, own_set):
    """ the node a NET/ROM edge tells the transport time of: the far end of an own link, the destination of a route
        (dir 'ab': added a -> b); None when the direction is not known """
    if edge.layer == 'netrom_link':
        far = [c for c in (edge.a, edge.b) if c not in own_set]
        return far[0] if len(far) == 1 else None
    return {'ab': edge.b, 'ba': edge.a}.get(edge.dir)


def node_rows(graph: Graph, point=None, first: str = '') -> list:
    """ PRIO 143 (user 28.12.): every known NET/ROM node as (call, alias, km, hops, transport ms), '-' for unknown.
        km from point, else from the own station's position. With point (a target): nearest first, else fewest hops
        first, then the best transport time; first (the target call) leads. At most NODE_ROWS_MAX """
    own = graph.own_calls()
    own_set = set(own)
    nr_edges = [e for e in graph.edges if e.layer in NETROM_KINDS]
    hops = hops_from(own, nr_edges)
    best = {}
    for e in nr_edges:
        dest = _route_dest(e, own_set)
        if dest is not None and isinstance(e.quality, int) and e.quality > 0:
            best[dest] = min(best.get(dest, e.quality), e.quality)
    base = point
    if base is None:
        base = next(((st.lat, st.lon) for st in (graph.stations.get(c) for c in own) if st is not None and st.has_pos),
                    None)
    rows = []
    for call in netrom_nodes(graph):
        st = graph.stations.get(call)
        km = round(distance_km(base, (st.lat, st.lon)), 1) if base is not None and st is not None and st.has_pos \
            else None
        rows.append((call, getattr(st, 'alias', '') or '', km, hops.get(call), best.get(call)))
    first = norm_call(first)

    def order(row):
        call, _alias, km, hop, tt = row
        lead = 0 if call == first else 1
        if point is not None:
            return lead, km is None, km or 0.0, hop if hop is not None else 99, call
        return lead, hop if hop is not None else 99, tt if tt is not None else HORIZON_TT, call
    rows.sort(key=order)
    return [(c, a, '-' if km is None else km, '-' if h is None else h, '-' if tt is None else tt * 10)
            for c, a, km, h, tt in rows[:NODE_ROWS_MAX]]



# ---------------------------------------------------------------- FWD frame (bbs.fwd_net, BBS sketch 4)
@dataclass
class FwdNet:
    graph: Graph = field(default_factory=Graph)
    partners: dict = field(default_factory=dict)    # call -> {bps, runs, aborts, down, fail_since, ...}
    origins: list = field(default_factory=list)     # [(origin, via, n, med_hops)]
    days: int = 0
    more: bool = False
    edge_rows: list = field(default_factory=list)   # [(src, dst, n, n_bl, med_s, last_day)] one per direction (R71 C1)
    med_s: dict = field(default_factory=dict)       # edge key -> run time (s), the n-weighted mean of both directions

    def kpi(self) -> dict:
        """ C1 (R71): boxes, edges, partners, median run time (s, None without), partners down """
        runs = sorted(r[4] for r in self.edge_rows if r[4] is not None)
        med = None
        if runs:
            mid = len(runs) // 2
            med = runs[mid] if len(runs) % 2 else (runs[mid - 1] + runs[mid]) / 2
        partners = set(self.partners) | {c for c, st in self.graph.stations.items() if 'partner' in st.flags}
        return {'boxes': len(self.graph.stations), 'edges': len(self.graph.edges), 'partners': len(partners),
                'med_s': med, 'down': sum(1 for p in self.partners.values() if p.get('down'))}

    def state(self, call: str) -> str:
        """ a partner's state for the schema: 'down', 'held' (DEV-BBS: partners[call].held) or '' """
        p = self.partners.get(call) or {}
        return 'down' if p.get('down') else 'held' if p.get('held') else ''


FWD_POS_SRC = ('userdb', 'aprs', 'locator')


def _fwd_pos(node) -> tuple:
    """ A18 (SKIZZE_PRIO101 3.2 'Karte'): the place of a box - lat/lon (+ pos_src) as DEV-BBS sends them, else its
    locator (field centre, approximate); (None, None, '') without one. The BBS has sent neither until now (BBS 4):
    then every box is counted 'without position' """
    lat, lon = _f(node.get('lat')), _f(node.get('lon'))
    if lat is not None and lon is not None and -90 <= lat <= 90 and -180 <= lon <= 180 and (lat or lon):
        src = str(node.get('pos_src') or 'userdb')
        return lat, lon, src if src in FWD_POS_SRC else 'userdb'
    loc = node.get('locator')
    if isinstance(loc, str) and 4 <= len(loc.strip()) <= 10:
        try:
            from fnc.loc_fnc import locator_to_coordinates
            lat, lon = locator_to_coordinates(loc.strip())
        except Exception:       # noqa: BLE001  a broken locator: no place
            lat = lon = 0
        if lat or lon:
            return float(lat), float(lon), 'locator'
    return None, None, ''


def partner_rows(net: 'FwdNet') -> list:
    """ A18 (SKIZZE_PRIO101 3.2 'Partner'): one row per own forward partner, read only - [call, bps, runs, aborts,
    down (bool), fail_since, last_good, balance_pn (bool), bl_group, held (bool), queue]; down first, then the
    slowest """
    rows = []
    for call, p in net.partners.items():
        bps = p.get('bps')
        rows.append([call, bps if isinstance(bps, (int, float)) and not isinstance(bps, bool) else None,
                     max(0, _i(p.get('runs'))), max(0, _i(p.get('aborts'))), p.get('down') is True,
                     _f(p.get('fail_since')), _f(p.get('last_good')), p.get('balance_pn') is True,
                     _net_text(p.get('bl_group'), 20), p.get('held') is True, p.get('queue')])
    rows.sort(key=lambda r: (not r[4], r[1] is None, r[1] or 0, r[0]))
    return rows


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
        st.alias = str(node.get('haddr') or node.get('region') or '')       # R71: 'haddr' (was 'address')
        st.last = _f(node.get('last'))
        st.flags = flags
        st.lat, st.lon, st.pos_src = _fwd_pos(node)
        g.stations[call] = st
    seen = {}
    weight = {}
    for raw in _rows(answer, 'edges'):
        if not isinstance(raw, Mapping):
            continue
        a, b = norm_call(raw.get('src')), norm_call(raw.get('dst'))
        if not a or not b or a == b:
            continue
        med = _f(raw.get('med_s'))
        out.edge_rows.append((a, b, max(0, _i(raw.get('n'), 0)), max(0, _i(raw.get('n_bl'), 0)), med,
                              _f(raw.get('last_day'))))
        edge = Edge(a, b, 'bbs', 'proven' if own in (a, b) else 'reported', _f(raw.get('last_day')),
                    max(1, _i(raw.get('n'), 1)), dir='ab')
        if med is not None:
            s_n, s_w = weight.get(edge.key, (0.0, 0))
            weight[edge.key] = (s_n + med * edge.n, s_w + edge.n)
        old = seen.get(edge.key)
        if old is not None:
            old.n += edge.n
            if old.a != edge.a:             # the other way round: both ways
                old.dir = 'both'
            continue
        seen[edge.key] = edge
        g.edges.append(edge)
        for call in (a, b):
            g.stations.setdefault(call, Station(call, typ='bbs'))
    out.med_s = {k: s_n / s_w for k, (s_n, s_w) in weight.items() if s_w}
    for raw in _rows(answer, 'origins'):
        if isinstance(raw, Mapping) and raw.get('origin'):
            out.origins.append((norm_call(raw.get('origin')), norm_call(raw.get('via')), _i(raw.get('n')),
                                _f(raw.get('med_hops'))))
    parts = answer.get('partners')
    if isinstance(parts, Mapping):
        out.partners = {norm_call(k): dict(v) for k, v in parts.items() if isinstance(v, Mapping)}
    return out
