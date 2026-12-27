"""
APRS messages: route of one message (PRIO 32 M4, BESTAND_APRS_MSG §2.1/§2.3, user decision Q9). Core, no tkinter.

A route is a list of hops, sender first, us (or the addressee) last:
    sender -> used digis (H-bit '*') -> unused path rest (grey) -> RF port (us)
    sender -> used digis -> IGate (q-construct qAR/qAr/qAO/qAo) -> 'APRS-IS' -> us        (Q9)
A used generic alias (WIDE2*) right after a digi call is that digi's trace mark and is left out; one
without a call before it (old digis without tracing) stays as hop kind 'alias'.
Own sent messages (own_route): the planned path; a digi hop counts as used once our own packet was
heard back via that digi (heard).
route_graph() merges several received copies (RF and IS, different digis) into nodes and edges for
the schema and the map; the first route is the primary one. Positions come from a lookup function
(node table, user DB); hops without a position are left off the map.
Received data only: nothing here sends anything.
"""
import re

HOP_KINDS = ('sender', 'digi', 'alias', 'unused', 'igate', 'aprs-is', 'own', 'dest')
APRS_IS_NODE = 'APRS-IS'
ROUTE_MAX_HOPS = 12             # path (8) + sender, IGate, APRS-IS, us
ROUTES_MAX = 8                  # received copies of one message in one graph

_Q_CONSTRUCT = re.compile(r'^q[A-Z][A-Za-z]\Z')
_IGATE_Q = ('qAR', 'qAr', 'qAO', 'qAo')
_IS_MARKS = ('TCPIP', 'TCPXX')
_ALIAS = re.compile(r'^(WIDE|TRACE|RELAY|TEMP|ECHO|GATE|HOP|RFONLY|NOGATE)\d*(-\d{1,2})?\Z')
INET_PORT_IDS = ('I-NET',)


def is_alias(call: str) -> bool:
    return bool(_ALIAS.match(str(call or '').upper().rstrip('*')))


def _hop(call, kind, used=True, pos=None, port=None) -> dict:
    return {'call': str(call or '').upper(), 'kind': kind, 'used': bool(used), 'pos': pos, 'port': port}


def _lookup(positions, call):
    if positions is None:
        return None
    try:
        pos = positions(call) if callable(positions) else positions.get(call)
    except Exception:           # a broken lookup must never break the route
        return None
    if not pos:
        return None
    try:
        lat, lon = float(pos[0]), float(pos[1])
    except (TypeError, ValueError, IndexError):
        return None
    if not (-90.0 <= lat <= 90.0 and -180.0 <= lon <= 180.0) or (lat, lon) == (0.0, 0.0):
        return None
    return lat, lon


def _path_list(path) -> list:
    if isinstance(path, str):
        path = path.split(',')
    out = []
    for elm in path or []:
        elm = str(elm).strip()
        if elm:                             # q-constructs keep their case (qAR vs. qAr)
            out.append(elm if _Q_CONSTRUCT.match(elm) else elm.upper())
    return out


def message_route(pack: dict, own_call: str = '', positions=None) -> list:
    """ route of a received message (aprslib packet dict: from, path, via, port_id) """
    pack = pack if isinstance(pack, dict) else {}
    path = _path_list(pack.get('path'))
    port_id = str(pack.get('port_id', '') or '')
    hops = [_hop(pack.get('from', ''), 'sender')]
    q_idx = next((i for i, p in enumerate(path) if _Q_CONSTRUCT.match(p)), None)
    rf_part = path if q_idx is None else path[:q_idx]
    used_upto = max((i for i, p in enumerate(rf_part) if p.endswith('*')), default=-1)
    via_is = q_idx is not None or port_id in INET_PORT_IDS or any(p.rstrip('*') in _IS_MARKS for p in path)
    for i, elm in enumerate(rf_part):
        call = elm.rstrip('*')
        if call in _IS_MARKS:
            continue
        used = i <= used_upto
        if used and is_alias(call):
            if hops and hops[-1]['kind'] == 'digi':
                continue                    # trace mark of the digi before
            hops.append(_hop(call, 'alias'))
            continue
        if used:
            hops.append(_hop(call, 'digi'))
        elif not via_is:                    # over APRS-IS the unused rest was never on air here
            hops.append(_hop(call, 'unused', used=False))
    if via_is:
        q = path[q_idx] if q_idx is not None else ''
        igate = pack.get('via') or (path[q_idx + 1] if q_idx is not None and q_idx + 1 < len(path) else '')
        if q in _IGATE_Q and igate:
            hops.append(_hop(igate, 'igate'))
        hops.append(_hop(APRS_IS_NODE, 'aprs-is'))
    hops.append(_hop(own_call or '?', 'own', port=None if via_is else port_id))
    hops = hops[:ROUTE_MAX_HOPS - 1] + hops[-1:] if len(hops) > ROUTE_MAX_HOPS else hops
    for hop in hops:
        if hop['kind'] != 'aprs-is':
            hop['pos'] = _lookup(positions, hop['call'])
    return hops


def own_route(own_call: str, addressee: str, path, port_id, heard=(), positions=None) -> list:
    """ route of our own message: planned path; a digi hop is used once we heard our packet via it """
    heard = {str(c).upper().rstrip('*') for c in (heard or ())}
    hops = [_hop(own_call, 'own', port=str(port_id))]
    if str(port_id) in INET_PORT_IDS:
        hops.append(_hop(APRS_IS_NODE, 'aprs-is'))
    else:
        for elm in _path_list(path)[:ROUTE_MAX_HOPS - 2]:
            call = elm.rstrip('*')
            kind = 'alias' if is_alias(call) else 'digi'
            hops.append(_hop(call, kind, used=call in heard))
    hops.append(_hop(addressee, 'dest', used=False))
    for hop in hops:
        if hop['kind'] != 'aprs-is':
            hop['pos'] = _lookup(positions, hop['call'])
    return hops


def node_key(hop: dict) -> str:
    """ one node per station; unused path rests and aliases are no stations: own key per kind """
    if hop['kind'] in ('unused', 'alias'):
        return f"{hop['kind']}:{hop['call']}"
    return hop['call']


def route_graph(routes: list) -> tuple:
    """ several routes -> (nodes {key: hop}, edges [{'a', 'b', 'used', 'primary'}]); first route = primary.
        A node keeps the strongest kind it had (a digi heard once as 'unused' stays a digi). """
    nodes, edges, seen = {}, [], {}
    rank = {k: i for i, k in enumerate(('unused', 'alias', 'dest', 'digi', 'igate', 'aprs-is', 'sender', 'own'))}
    for r_idx, hops in enumerate(list(routes or [])[:ROUTES_MAX]):
        prev = None
        for hop in hops:
            key = node_key(hop)
            old = nodes.get(key)
            if old is None or rank.get(hop['kind'], 0) > rank.get(old['kind'], 0):
                nodes[key] = dict(hop, pos=hop.get('pos') or (old or {}).get('pos'))
            if prev is not None:
                ekey = (prev, key)
                used = bool(hop['used'])
                if ekey in seen:
                    edge = seen[ekey]
                    edge['used'] = edge['used'] or used
                    edge['primary'] = edge['primary'] or r_idx == 0
                else:
                    edge = {'a': prev, 'b': key, 'used': used, 'primary': r_idx == 0}
                    seen[ekey] = edge
                    edges.append(edge)
            prev = key
    return nodes, edges


def layout_routes(routes: list) -> dict:
    """ schema layout: key -> (column, row); column = hop index, row = route index of the first copy
        that has the node (shared nodes stay where they first appeared) """
    routes = list(routes or [])[:ROUTES_MAX]
    last = max((len(hops) for hops in routes), default=1) - 1
    pos = {}
    for r_idx, hops in enumerate(routes):
        for c_idx, hop in enumerate(hops):
            # the end of a route (us / the addressee) always stands in the last column, so that all ways
            # of a message run left to right into one node
            col = last if hop['kind'] in ('own', 'dest') and c_idx == len(hops) - 1 else c_idx
            pos.setdefault(node_key(hop), (col, r_idx))
    return pos
