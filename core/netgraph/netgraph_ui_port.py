"""
Facade of the network picture (doc/protokolle/NETZ_LAGEBILD.md §7), read only:

    net.graph     query, slow   operator, local_only   the picture (stations, edges) of the own sources
    net.route     query, slow   operator, local_only   AX.25 way, 'C DEST via D1 D2' (§5)
    net.nr_route  query, slow   operator, local_only   NET/ROM chain of hand connects (§6)
    net.station   query         operator, local_only   one station: sources, position, its edges
    net.version   snapshot      viewer, local_only     a counter: ask net.graph again only when it changed

The sources are copied in the job thread through the allow lists of core/netgraph/sources.py (never an IP or a
UDP/TCP port), then built and searched without a lock. A built graph is kept GRAPH_CACHE_S per set of arguments.
Nothing here sends a frame or changes a table; the NRR check is routing.trace on a click (§6.6).
Stage 1: local_only (Security SECURITY>KOORDINATION-420: remote operator acceptable, remote admin full view later).
"""
import threading
import time

from core.netgraph import ax25_route, nr_route, sources
from core.netgraph.limits import (AX25_HOPS_MAX, EDGES_MAX, GRAPH_CACHE_MAX, GRAPH_CACHE_S, GRAPH_EDGES_MAX, GRAPH_NODES_MAX,
                                  NR_CHAIN_MAX, SINCE_H_DEFAULT, SINCE_H_MAX, STATION_EDGES_MAX)
from core.netgraph.model import DEFAULT_LAYERS, LAYERS, OWN_LAYERS, norm_name
from core.ui_port.queries import RESULT_MAX_BYTES, query, snapshot

ROUTE_LAYERS = OWN_LAYERS          # net.route (PRIO 144, §5.4): mixed chains need onward, live and NET/ROM links;
#                                   never what others reported (NETX 3.5.1: no own table, no way from it)
REP_ROLE = 'admin'                  # the layer 'rep' (NETX 3.5.1): as netrep.graph / netrep.list

VERSION_REFRESH_S = 10.0
FIT_BYTES = RESULT_MAX_BYTES - 4096        # room for version, built and the job frame
_cache = {'lock': threading.Lock(), 'graphs': {}}     # key -> (monotonic time, version, (graph, own, own_set, rc))
_build_lock = threading.Lock()                         # one build at a time (§8: CPU)


def _since_h(value) -> int:
    if not 1 <= int(value) <= SINCE_H_MAX:
        raise ValueError(f'since_h: 1..{SINCE_H_MAX}')
    return int(value)


def _layers(value) -> tuple:
    if not value:
        return DEFAULT_LAYERS
    if not isinstance(value, (list, tuple)) or len(value) > len(LAYERS):
        raise ValueError(f"layers: a list of {', '.join(LAYERS)}")
    bad = [str(v)[:12] for v in value if v not in LAYERS]
    if bad:
        raise ValueError(f"layers: unknown {', '.join(bad)} (known: {', '.join(LAYERS)})")
    return tuple(sorted(set(value), key=LAYERS.index))


def _call_arg(value, what='dest') -> str:
    text = str(value or '').strip()
    if not text or len(text) > 9 or not norm_name(text):
        raise ValueError(f'{what}: a call or an alias')
    return text


def _version(core) -> int:
    snaps = getattr(core, 'ui_snapshots', None)
    try:
        return int(snaps.get('net.version')[0]) if snaps is not None else 0
    except Exception:       # noqa: BLE001  no snapshot yet: version 0, the cache rebuilds
        return 0


def _graph(core, since_h: int, layers: tuple):
    """ (graph, own, own_set, rc) - from the cache when young and the version is the same """
    return _graph_built(core, since_h, layers)[0]


def _graph_built(core, since_h: int, layers: tuple):
    """ ((graph, own, own_set, rc), built): built - the wall time the graph was built (rounded to 0.1 s), the same
    for every answer from one cache entry (GUI-2-211 c: not the time of the answer) """
    key = (since_h, layers)
    version = _version(core)
    now = time.monotonic()
    with _cache['lock']:
        for old in [k for k, v in _cache['graphs'].items() if now - v[0] > GRAPH_CACHE_S]:
            del _cache['graphs'][old]
        hit = _cache['graphs'].get(key)
        if hit is not None and hit[1] == version:
            return hit[2], hit[3]
    with _build_lock:
        built = sources.build_graph(core, since_h * 3600.0, layers)
    wall = round(time.time(), 1)
    with _cache['lock']:
        graphs = _cache['graphs']
        if key not in graphs and len(graphs) >= GRAPH_CACHE_MAX:
            del graphs[min(graphs, key=lambda k: graphs[k][0])]
        graphs[key] = (time.monotonic(), version, built, wall)
    return built, wall


def cache_clear():
    with _cache['lock']:
        _cache['graphs'].clear()


def _surroundings(graph, call: str, depth: int, layers):
    """ the stations within depth hops of call (net.graph with call) """
    keep, edge = {call}, {call}
    adj = graph.adjacency(layers=layers)
    for _ in range(depth):
        edge = {o for c in edge for o, _e in adj.get(c, ())} - keep
        keep |= edge
    return keep


def _rep_allowed(core, client) -> bool:
    """ the layer 'rep' only for an admin client (fail closed: an unknown client or an error is no admin) """
    try:
        from core.ui_port import net_chan
        rec = net_chan.client_rec(core, client)
        return rec is not None and getattr(rec, 'role', '') == REP_ROLE
    except Exception:       # noqa: BLE001  fail closed
        return False


@query('net.graph', role='operator', slow=True, local_only=True, with_client=True,
       args={'since_h': (int, SINCE_H_DEFAULT), 'layers': (list, []), 'port_id': (int, -1), 'call': (str, ''),
             'depth': (int, 1), 'limit_nodes': (int, GRAPH_NODES_MAX), 'limit_edges': (int, GRAPH_EDGES_MAX)})
def _net_graph(core, since_h, layers, port_id, call, depth, limit_nodes, limit_edges, client=None):
    """ the picture (§7): {version, built, truncated, stations, edges}; NET/ROM only with layers ['netrom', ...];
        layer 'rep' (NETX 3.5.1, admin only): also 'reported' with the details of the reported edges """
    since_h, layers = _since_h(since_h), _layers(layers)
    if 'rep' in layers and not _rep_allowed(core, client):
        raise ValueError(f"layers: 'rep' (reported by other stations) needs the role {REP_ROLE}")
    if not -1 <= port_id <= 255:
        raise ValueError('port_id: -1 (all) or 0..255')
    if not 0 <= depth <= 3:
        raise ValueError('depth: 0..3')
    if not 1 <= limit_nodes <= GRAPH_NODES_MAX or not 1 <= limit_edges <= GRAPH_EDGES_MAX:
        raise ValueError(f'limit_nodes 1..{GRAPH_NODES_MAX}, limit_edges 1..{GRAPH_EDGES_MAX}')
    (graph, own, _own_set, _rc), built = _graph_built(core, since_h, layers)
    if port_id >= 0 or call:
        graph = _view(graph, port_id, _call_arg(call, 'call') if call else '', depth, layers)
    ans = fit(graph, own, layers, limit_nodes, limit_edges)
    return dict({'version': _version(core), 'built': built}, **ans)


def fit(graph, own, layers, limit_nodes, limit_edges, max_bytes: int = FIT_BYTES) -> dict:
    """ graph.answer within max_bytes of the wire form (§7: at most RESULT_MAX_BYTES, the job fails above): the
    limits shrink by the measured size until it fits; truncated counts what is left out """
    from core.ui_port.wire import dumps
    for _ in range(8):
        ans = graph.answer(own={own}, layers=layers, limit_nodes=limit_nodes, limit_edges=limit_edges)
        size = len(dumps(ans).encode('utf-8'))
        if size <= max_bytes or (limit_nodes <= 1 and limit_edges <= 1):
            return ans
        share = max_bytes / size * 0.95
        limit_nodes = max(1, min(int(limit_nodes * share), len(ans['stations']) - 1))
        limit_edges = max(1, min(int(limit_edges * share), len(ans['edges']) - 1))
    return ans


def _view(graph, port_id, call, depth, layers):
    """ a part of the graph: one port, and/or the surroundings of one call """
    from core.netgraph.model import Graph
    keep = _surroundings(graph, norm_name(call), depth, layers) if call else None
    part = Graph()
    for k, e in graph.edges.items():
        if port_id >= 0 and e.port != port_id:
            continue
        if keep is not None and not (e.a in keep and e.b in keep):
            continue
        part.edges[k] = e
    used = {c for e in part.edges.values() for c in (e.a, e.b)} | ({norm_name(call)} if call else set())
    part.stations = {c: st for c, st in graph.stations.items() if c in used}
    return part


@query('net.route', role='operator', slow=True, local_only=True,
       args={'dest': str, 'mode': (str, 'all'), 'since_h': (int, SINCE_H_DEFAULT), 'max_hops': (int, AX25_HOPS_MAX)})
def _net_route(core, dest, mode, since_h, max_hops):
    """ AX.25 way to dest (§5): {dest, dest_known, paths: [{mode, kind, cost, hops, port, connect, reason, stages}],
    nearest}; PRIO 144 (§5.4): also mixed chains over nodes, so the graph carries the NET/ROM layer here """
    dest, since_h = _call_arg(dest), _since_h(since_h)
    if mode not in ax25_route.MODES:
        raise ValueError(f"mode: {', '.join(ax25_route.MODES)}")
    if not 1 <= max_hops <= AX25_HOPS_MAX:
        raise ValueError(f'max_hops: 1..{AX25_HOPS_MAX}')
    graph, own, own_set, _rc = _graph(core, since_h, ROUTE_LAYERS)
    return ax25_route.search(graph, [own] + sorted(own_set), dest, mode=mode, max_hops=max_hops)


@query('net.nr_route', role='operator', slow=True, local_only=True,
       args={'dest': str, 'mode': (str, 'all'), 'since_h': (int, SINCE_H_DEFAULT), 'max_links': (int, NR_CHAIN_MAX)})
def _net_nr_route(core, dest, mode, since_h, max_links):
    """ NET/ROM chain of hand connects to dest (§6): {dest_resolved, dest_kind, ambiguous, chains, nearest,
    nrr_hint}; never connects, never sends (the NRR check is routing.trace on a click) """
    dest, since_h = _call_arg(dest), _since_h(since_h)
    if mode not in nr_route.MODES:
        raise ValueError(f"mode: {', '.join(nr_route.MODES)}")
    if not 1 <= max_links <= NR_CHAIN_MAX:
        raise ValueError(f'max_links: 1..{NR_CHAIN_MAX}')
    src = sources.nr_sources(core)
    return nr_route.search(src, dest, mode=mode, max_links=max_links, since_s=since_h * 3600.0)


@query('net.station', role='operator', local_only=True, args={'call': str})
def _net_station(core, call):
    """ one station of the picture (last 24 h, NET/ROM included): {call, known, alias, typ, sources, last, pos, flags,
    edges (<= 200), edges_total, nrr (the last NRR result to it or None)} """
    name = norm_name(_call_arg(call, 'call'))
    graph, _own, _own_set, rc = _graph(core, SINCE_H_DEFAULT, DEFAULT_LAYERS + ('netrom',))
    st = graph.station(name)
    if st is None:
        return {'call': name, 'known': False}
    nrr = [r for r in (rc or {}).get('nrr', ()) if r['dest'] == name]
    last_nrr = None
    if nrr:
        r = max(nrr, key=lambda x: x['finished'])
        last_nrr = {'status': r['status'], 'finished': round(r['finished'], 1), 'rtt_ms': int(r['rtt'] * 1000),
                    'hops': [h['call'] if isinstance(h, dict) else h for h in r['hops']]}
    edges = sorted((e for _o, e in graph.neighbours(name)), key=lambda e: -e.last)
    row = st.row()
    return {'call': name, 'known': True, 'alias': st.alias, 'typ': st.typ, 'sources': sorted(st.sources),
            'last': row[6], 'pos': row[3:6], 'flags': row[7],
            'edges': [e.row() for e in edges[:STATION_EDGES_MAX]], 'edges_total': len(edges), 'nrr': last_nrr}


@snapshot('net.live_edges', role='viewer', local_only=True, dirty_on=('livepath',))
def _livepath_edges(core):
    """ the live edge list of the core (NETZ_LAGEBILD 4.6): {edges: [[a, b, port, kind, first, last, n, proven]]
    newest first (<= EDGES_MAX), total} """
    store = getattr(core, 'net_live', None)
    if store is None:
        return {'edges': [], 'total': 0}
    return {'edges': store.rows(EDGES_MAX), 'total': len(store)}


@snapshot('net.version', role='viewer', local_only=True, refresh_s=VERSION_REFRESH_S)
def _net_version(core):
    """ a fingerprint of the sources (counts and times, no content): its snapshot version goes up when it changes """
    mh = sources._mh(core)
    engine = sources._engine(core)
    db = getattr(engine, 'db', None)
    try:
        n_mh = len(mh.get_sort_mh_entry(flag_str='last', reverse=False) or {}) if mh is not None else 0
    except Exception:       # noqa: BLE001  an MH that cannot count: -1 still marks a change
        n_mh = -1
    get = getattr(core, 'get_all_connections', None)
    try:
        n_conn = len(get() or ()) if callable(get) else 0
    except Exception:       # noqa: BLE001  no connection list: -1 still marks a change
        n_conn = -1
    changes = getattr(db, 'changes', None)
    last_change = round(float(changes[-1][0]), 1) if changes else 0.0
    nrr = getattr(getattr(engine, 'nrr', None), '_seq', 0)
    minute = int(time.time() // 60)        # live sources age: at least once a minute a new picture
    live = int(getattr(getattr(core, 'net_live', None), 'version', 0) or 0)
    return [n_mh, n_conn, len(getattr(db, 'nodes', ()) or ()), last_change, int(nrr or 0), minute, live]
