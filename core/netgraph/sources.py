"""
Copies of the sources of the network picture (doc/protokolle/NETZ_LAGEBILD.md §2), taken by the facade in its job
thread. Every source is read through an ALLOW LIST of fields (Security SHOULD 1, SECURITY>KOORDINATION-420): MH
entries carry axip_add (IP and port of an AXIP station) and peers axip - neither is ever read here. Each copy is
short: the MH through its own copy method, the routing tables under db.lock (with a timeout, never waiting long).
Read only: nothing is written, no entry is created (the user DB is read with add_new=False).
"""
import time
from datetime import datetime

from cfg.logger_config import logger
from core.netgraph.model import REP_KINDS, REP_STATES, Graph, norm_call, norm_name
from core.netgraph.nr_route import NrSources

ROUTING_LOCK_S = 0.5            # db.lock: at most this long, else the NET/ROM part is left out ('busy')
POS_MAX = 1500                  # user DB lookups per graph
REP_PAGES_MAX = 20              # NETX 3.5.1: pages of netrep graph data per build (each well below 256 KiB)
REP_KEY_MAX = 40                # the facade's edge key: a short text
REP_NODE_TYP = {'B': 'bbs', 'N': 'node', 'D': 'digi'}      # 'R' (a region) is no station


def _ts(value) -> float:
    if isinstance(value, datetime):
        return value.timestamp()
    try:
        return float(value or 0.0)
    except (TypeError, ValueError):
        return 0.0


def own_calls(core) -> set:
    """ the station calls and the node call: every own name (loop check, start) """
    out = set()
    try:
        from cfg.popt_config import POPT_CFG
        out.update(norm_call(c) for c in (POPT_CFG.get_stat_CFG_keys() or ()))
    except Exception as ex:     # noqa: BLE001  without the station list only the node call is own
        logger.debug(f'netgraph: station calls: {ex!r}')
    engine = _engine(core)
    if engine is not None:
        out.add(norm_call(getattr(engine, 'node_call', '')))
    return out - {''}


def anchor(core, own: set) -> str:
    """ the own station in the picture: the node call, else the first station call """
    engine = _engine(core)
    node = norm_call(getattr(engine, 'node_call', '')) if engine is not None else ''
    return node or (sorted(own)[0] if own else '')


def _engine(core):
    get = getattr(core, 'get_routing_engine', None)
    try:
        return get() if callable(get) else None
    except Exception:       # noqa: BLE001  no routing: the NET/ROM part stays empty
        return None


def _mh(core):
    get = getattr(core, 'get_mh', None)         # the method (tests/test_core_get_mh_usage.py)
    try:
        return get() if callable(get) else None
    except Exception:       # noqa: BLE001  no MH: the picture has no MH part
        return None


# ---- MH: station -> digis (repeated) -> us ----------------------------------------------------------------------
def mh_rows(core, since_s: float, now: float) -> list:
    """ [(call, port_id, last, [(digis tuple, first, last, frames)])] - allow list: own_call, port_id, last_seen,
    route, path_stats. Never axip_add, never to_calls """
    mh = _mh(core)
    if mh is None or not hasattr(mh, 'get_sort_mh_entry'):
        return []
    rows = []
    for ent in list((mh.get_sort_mh_entry(flag_str='last', reverse=False) or {}).values()):
        call = norm_call(getattr(ent, 'own_call', ''))
        last = _ts(getattr(ent, 'last_seen', 0))
        if not call or now - last > since_s:
            continue
        try:
            port_id = int(getattr(ent, 'port_id', -1))
        except (TypeError, ValueError):
            port_id = -1
        paths = []
        for key, stat in dict(getattr(ent, 'path_stats', None) or {}).items():
            digis = tuple(d for d in (norm_call(x) for x in str(key or '').split(',')) if d) if key else ()
            try:
                first, p_last, frames = stat[0], stat[1], stat[2]
            except (TypeError, IndexError, KeyError):
                continue
            if now - _ts(p_last) <= since_s:
                paths.append((digis, _ts(first), _ts(p_last), int(frames or 0)))
        if not paths:
            route = tuple(d for d in (norm_call(x) for x in getattr(ent, 'route', None) or ()) if d)
            paths.append((route, last, last, 1))
        rows.append((call, port_id, last, paths))
    return rows


def add_mh(graph: Graph, rows: list, own: str):
    for call, port_id, last, paths in rows:
        graph.add_station(call, 'mh', typ='user', last=last)
        for digis, first, p_last, frames in paths:
            chain = [call] + list(digis) + [own]
            for i, (a, b) in enumerate(zip(chain, chain[1:])):
                if b != own:
                    graph.add_station(b, 'mh', typ='digi', last=p_last)
                # every hop up to the last repeated digi was heard with its H bit: proven (§3.4)
                graph.add_edge(a, b, 'ax25', 'proven', 'mh', last=p_last, first=first, n=frames, port=port_id)


# ---- own connections --------------------------------------------------------------------------------------------
def conn_rows(core) -> list:
    """ [(own call, digis, station, port_id, unproven)] of the open AX.25 connections - allow list: my_call_str,
    via_calls (our side first, also for an incoming one), to_call_str, port_id, call_unproven. Never axip_add """
    get = getattr(core, 'get_all_connections', None)
    try:
        conns = get() if callable(get) else {}
    except Exception:       # noqa: BLE001  no connection list: no own connections in the picture
        return []
    out = []
    for conn in list((conns or {}).values() if isinstance(conns, dict) else conns or ()):
        if getattr(conn, 'net_label', '') == 'NET/ROM':
            continue        # an L4 session: the station is reached over NET/ROM, no AX.25 hop to it
        station = norm_call(getattr(conn, 'to_call_str', ''))
        mine = norm_call(getattr(conn, 'my_call_str', ''))
        if not station or not mine:
            continue
        digis = tuple(d for d in (norm_call(x) for x in getattr(conn, 'via_calls', None) or ()) if d)
        try:
            port_id = int(getattr(conn, 'port_id', -1))
        except (TypeError, ValueError):
            port_id = -1
        out.append((mine, digis, station, port_id, bool(getattr(conn, 'call_unproven', False))))
    return out


def add_conns(graph: Graph, rows: list, own: str, now: float):
    for _mine, digis, station, port_id, unproven in rows:
        graph.add_station(station, 'conn', typ='user', last=now, unproven=unproven)
        chain = [own] + list(digis) + [station]
        for a, b in zip(chain, chain[1:]):
            if b in digis:
                graph.add_station(b, 'conn', typ='digi', last=now)
            if b == station and unproven:
                graph.add_edge(a, b, 'onward', 'uncertain', 'conn', last=now, port=port_id)    # §3.3: claimed
            else:
                graph.add_edge(a, b, 'ax25', 'proven', 'conn', last=now, port=port_id)


# ---- NET/ROM (under db.lock, short) -----------------------------------------------------------------------------
def routing_copy(core):
    """ dict(peers, routes, nodes, heard, nrr) or None (no routing, busy). Allow list: peer call, alias, port_id,
    is_up, quality, digis, internal (never axip); route quality per destination; node call and alias; heard NODES
    call, alias, port_id, digis_h, last; NRR dest, status, hops (calls), finished, rtt """
    engine = _engine(core)
    db = getattr(engine, 'db', None)
    lock = getattr(db, 'lock', None)
    if db is None or lock is None:
        return None
    if not lock.acquire(timeout=ROUTING_LOCK_S):
        logger.info('netgraph: routing busy, NET/ROM part left out')
        return None
    try:
        peers, routes = [], {}
        for p in list(db.peers):
            call = norm_call(getattr(p, 'call', ''))
            if not call:
                continue
            peers.append({'call': call, 'alias': str(getattr(p, 'alias', '') or '')[:6],
                          'port': int(getattr(p, 'port_id', -1)), 'up': bool(p.is_up),
                          'quality': int(getattr(p, 'quality', 0) or 0),
                          'digis': [norm_call(d) for d in getattr(p, 'digis', ()) or () if norm_call(d)],
                          'internal': bool(getattr(p, 'internal', False))})
            routes[call] = {norm_call(dest): int(getattr(ent, 'quality', 0) or 0)
                            for dest, ent in list(getattr(p, 'routes', {}).items()) if norm_call(dest)}
        nodes = {norm_call(c): str(getattr(n, 'alias', '') or '')[:6] for c, n in list(db.nodes.items())
                 if norm_call(c)}
        heard = [{'call': norm_call(h.get('call')), 'alias': str(h.get('alias', '') or '')[:6],
                  'port_id': int(h.get('port_id', -1)), 'digis_h': [norm_call(d) for d in h.get('digis_h') or ()],
                  'last': _ts(h.get('last'))}
                 for h in list(getattr(engine, 'heard_nodes', {}).values())]
    finally:
        lock.release()
    nrr = []
    get_results = getattr(getattr(engine, 'nrr', None), 'get_results', None)
    for r in (get_results(0) if callable(get_results) else ()) or ():
        hops = []
        for h in r.get('hops') or ():
            if isinstance(h, dict):
                hops.append({'call': norm_call(h.get('call')), 'missing': bool(h.get('missing'))})
            else:
                hops.append(norm_call(h))
        nrr.append({'dest': norm_call(r.get('dest')), 'status': str(r.get('status', '')), 'hops': hops,
                    'finished': _ts(r.get('finished')), 'rtt': float(r.get('rtt') or 0.0)})
    return {'peers': peers, 'routes': routes, 'nodes': nodes, 'heard': heard, 'nrr': nrr}


def add_netrom(graph: Graph, rc: dict, own: str, now: float):
    """ the NET/ROM layer (off by default, §3.2): own links and reported routes """
    for p in rc['peers']:
        if p['internal']:
            continue
        graph.add_station(p['call'], 'nr', typ='node', alias=p['alias'], last=now)
        graph.add_edge(own, p['call'], 'netrom', 'proven' if p['up'] else 'uncertain', 'nr', last=now,
                       port=p['port'], quality=p.get('quality') or None, kind='netrom_link')
        if not p['up']:
            continue
        for dest, tt in rc['routes'].get(p['call'], {}).items():
            if 0 < tt < 60000:
                graph.add_station(dest, 'nr', typ='node', alias=rc['nodes'].get(dest, ''), last=now)
                # PRIO 143 (user 28.12.): a reported route goes over the port of the neighbour that reports it -
                # without it the port filter of net.graph (_view) left every NET/ROM route out of a chosen port
                graph.add_edge(p['call'], dest, 'netrom', 'reported', 'nr', last=now, port=p['port'],
                               quality=tt, kind='netrom_route')     # quality: transport time (10 ms)


def add_heard_nodes(graph: Graph, rc: dict, own: str, since_s: float, now: float):
    """ a heard NODES broadcast: the sender is heard over its digis (AX.25, reported) """
    for h in rc['heard']:
        if not h['call'] or now - h['last'] > since_s:
            continue
        graph.add_station(h['call'], 'nr', typ='node', alias=h['alias'], last=h['last'])
        chain = [h['call']] + [d for d in h['digis_h'] if d] + [own]
        for a, b in zip(chain, chain[1:]):
            graph.add_edge(a, b, 'ax25', 'reported', 'nodes', last=h['last'], port=h['port_id'])


# ---- positions (user DB, read only) -----------------------------------------------------------------------------
def add_positions(graph: Graph, limit: int = POS_MAX):
    try:
        from UserDB.UserDBmain import USER_DB
        from fnc.loc_fnc import locator_to_coordinates
    except Exception:       # noqa: BLE001  no user DB: no positions
        return
    for n, st in enumerate(list(graph.stations.values())):
        if n >= limit:
            break
        try:
            ent = USER_DB.get_entry(st.call, add_new=False)
        except Exception:       # noqa: BLE001  one entry the user DB cannot give: no position for it
            continue
        if not ent:
            continue
        lat, lon, loc = getattr(ent, 'Lat', 0) or 0, getattr(ent, 'Lon', 0) or 0, str(getattr(ent, 'LOC', '') or '')
        approx = False
        if not (lat or lon) and loc:
            try:
                lat, lon = locator_to_coordinates(loc)
                approx = True
            except Exception:       # noqa: BLE001  a broken locator: no position
                continue
        if lat or lon:
            st.pos = (round(float(lat), 4), round(float(lon), 4), 'userdb' if not approx else 'locator', approx)


# ---- the two products -------------------------------------------------------------------------------------------
LIVE_CERT = {'netrom': 'reported', 'node_ax25': 'reported', 'uncertain': 'uncertain'}


def live_rows(core) -> list:
    """ the live edges of the core (D4): [a, b, port, kind, first, last, n, proven] - calls, ports, times only """
    store = getattr(core, 'net_live', None)
    try:
        return store.rows() if store is not None else []
    except Exception:       # noqa: BLE001  no live edges: the picture has no live layer
        return []


def add_live(graph: Graph, rows: list, since_s: float, now: float):
    """ the live layer (§3.2): proven when an own connection proved it, else by kind (§3.4) """
    for a, b, port, kind, first, last, n, proven in rows:
        if now - last > since_s:
            continue
        cert = 'proven' if proven else LIVE_CERT.get(kind, 'uncertain')
        for call in (a, b):
            graph.add_station(call, 'live', typ='unknown', last=last)
        graph.add_edge(a, b, 'live', cert, 'live', last=last, first=first, n=n, port=port, kind=kind)


# ---- NETX 3.5.1: what other boxes reported (layer 'rep') --------------------------------------------------------
def rep_rows(core=None) -> dict:
    """ the reported network data of DEV-BBS's store, read through its graph(since, page) - the shape of the facade
        netrep.graph: {run, nodes, edges, next_page}; expiry (netrep_show_days) is the store's, nothing filtered
        again. No store or no reader yet: nothing (the layer stays empty) """
    out = {'nodes': [], 'edges': []}
    try:
        from core.netrep.store import get_store
        reader = getattr(get_store(), 'graph', None)
    except Exception as ex:     # noqa: BLE001  no store: no reported layer
        logger.debug(f'net graph: reported data not read: {ex!r}')
        return out
    if not callable(reader):
        return out
    page = 0
    for _ in range(REP_PAGES_MAX):
        try:
            ans = reader(since=None, page=page)
        except Exception as ex:     # noqa: BLE001  the pages so far count
            logger.warning(f'net graph: reported data page {page} not read: {ex!r}')
            break
        if not isinstance(ans, dict):
            break
        out['nodes'] += [n for n in ans.get('nodes') or () if isinstance(n, dict)]
        out['edges'] += [e for e in ans.get('edges') or () if isinstance(e, dict)]
        nxt = ans.get('next_page')
        if type(nxt) is not int or nxt <= page:
            break
        page = nxt
    return out


def _int_or_none(value, low: int, high: int):
    return value if type(value) is int and low <= value <= high else None


def rep_info(row: dict) -> dict:
    """ one reported edge through an ALLOW LIST (Security SHOULD 1): calls, a fixed state, R/I, numbers - never an
        address (the medium I shows as 'IP link' without one) """
    key = str(row.get('key') or '')
    return {'by': norm_call(row.get('by')), 'asof': row.get('asof') if type(row.get('asof')) is int else 0,
            'signed': row.get('signed') is True,
            'state': row.get('state') if row.get('state') in REP_STATES else 'unknown',
            'medium': row.get('medium') if row.get('medium') in ('R', 'I') else '',
            'ok_pct': _int_or_none(row.get('ok_pct'), 0, 100), 'hops': _int_or_none(row.get('hops'), 0, 255),
            'key': key if len(key) <= REP_KEY_MAX and key.isprintable() else ''}


def add_reported(graph: Graph, data: dict):
    """ the layer 'rep': its edges as facts of their own (Graph.add_reported); a reported node only as a NEW
        station - it never changes the kind, alias or time of a station an own source knows """
    for node in data.get('nodes') or ():
        call = norm_call(node.get('call'))
        typ = REP_NODE_TYP.get(node.get('kind'))
        if call and typ and graph.station(call) is None:
            asof = node.get('asof')
            graph.add_station(call, 'rep', typ=typ, last=asof if type(asof) is int else 0)
    for row in data.get('edges') or ():
        a, b = norm_call(row.get('a')), norm_call(row.get('b'))
        if not a or not b or row.get('kind') not in REP_KINDS:
            graph.refused += 1
            continue
        info = rep_info(row)
        for call in (a, b):
            if graph.station(call) is None:
                graph.add_station(call, 'rep', last=info['asof'])
        graph.add_reported(a, b, row['kind'], info)


def build_graph(core, since_s: float, layers, now: float = None, rc=None) -> tuple:
    """ (Graph, own anchor, own calls, routing copy or None) """
    now = time.time() if now is None else now
    own_set = own_calls(core)
    own = anchor(core, own_set)
    g = Graph()
    if own:
        g.add_station(own, 'own', typ='own', last=now)
    add_mh(g, mh_rows(core, since_s, now), own)
    add_conns(g, conn_rows(core), own, now)
    if 'live' in layers:
        add_live(g, live_rows(core), since_s, now)
    rc = routing_copy(core) if rc is None else rc
    if rc is not None:
        add_heard_nodes(g, rc, own, since_s, now)
        if 'netrom' in layers:
            add_netrom(g, rc, own, now)
    if 'rep' in layers:
        add_reported(g, rep_rows(core))     # last: own sources made their stations first (never mixed)
    add_positions(g)
    return g, own, own_set, rc


def nr_sources(core, rc=None) -> NrSources:
    rc = routing_copy(core) if rc is None else rc
    own = own_calls(core)
    if rc is None:
        return NrSources(own=own, live=[tuple(r) for r in live_rows(core)])
    return NrSources(own=own, peers=rc['peers'], routes=rc['routes'], nodes=rc['nodes'], heard=rc['heard'],
                     nrr=rc['nrr'], live=[tuple(r) for r in live_rows(core)])

