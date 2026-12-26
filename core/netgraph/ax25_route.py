"""
net.route (doc/protokolle/NETZ_LAGEBILD.md §5): an AX.25 way from the own station to a destination on the graph of
model.py - layers 'ax25' and 'live' with kind 'digi' only (onward connects and NET/ROM are no AX.25 hops).
Read only: the result is text for the user ('C MD7USR via MD9DIG'), never executed.
"""
import heapq
import itertools
import time
from collections import deque

from core.netgraph.limits import AX25_DIGIS_MAX, AX25_HOPS_MAX, SEARCH_NODES_MAX
from core.netgraph.model import norm_name

MODES = ('short', 'best', 'safe', 'all')
AX25_HOP_COST = 100
CERT_FACTOR = {'proven': 1.0, 'reported': 1.5, 'uncertain': 3.0}


def hop_cost(e, now: float) -> int:
    """ §5.2: fixed cost per hop, charges for age and little traffic, times the certainty factor """
    cost = AX25_HOP_COST
    age = now - (e.last or 0.0)
    if age > 24 * 3600:
        cost += 100
    elif age > 6 * 3600:
        cost += 50
    if (e.n or 0) < 3:
        cost += 50
    return int(round(cost * CERT_FACTOR.get(e.cert, 3.0)))


def _ax25_adj(graph, safe: bool):
    adj = {}
    for e in graph.edges.values():
        if not (e.layer == 'ax25' or (e.layer == 'live' and e.kind == 'digi')):
            continue
        if safe and e.cert != 'proven':
            continue
        adj.setdefault(e.a, []).append((e.b, e))
        adj.setdefault(e.b, []).append((e.a, e))
    return adj


def _short(adj, start, dest, max_hops):
    prev = {start: None}
    q = deque([(start, 0)])
    truncated = False
    while q:
        node, depth = q.popleft()
        if node == dest:
            break
        if depth >= max_hops:
            continue
        for other, e in sorted(adj.get(node, ()), key=lambda x: x[0]):
            if other in prev:
                continue
            if len(prev) >= SEARCH_NODES_MAX:
                truncated = True
                break
            prev[other] = (node, e)
            q.append((other, depth + 1))
    return prev, truncated


def _best(adj, start, dest, max_hops, now):
    dist = {start: (0, 0)}
    prev = {start: None}
    tie = itertools.count()
    heap = [(0, 0, next(tie), start)]
    truncated = False
    while heap:
        cost, hops, _t, node = heapq.heappop(heap)
        if (cost, hops) != dist.get(node):
            continue
        if node == dest:
            break
        if hops >= max_hops:
            continue
        for other, e in adj.get(node, ()):
            new = (cost + hop_cost(e, now), hops + 1)
            old = dist.get(other)
            if old is None and len(dist) >= SEARCH_NODES_MAX:
                truncated = True
                continue
            if old is None or new < old:
                dist[other] = new
                prev[other] = (node, e)
                heapq.heappush(heap, (new[0], new[1], next(tie), other))
    return prev, truncated


def _walk(prev, dest):
    if dest not in prev:
        return None
    hops = []
    node = dest
    while prev[node] is not None:
        before, e = prev[node]
        hops.append((before, node, e))
        node = before
    hops.reverse()
    return hops


def _path(mode, hops, now):
    out, total = [], 0
    for a, b, e in hops:
        c = hop_cost(e, now)
        total += c
        out.append([a, b, e.cert, c, ','.join(sorted(e.sources))])
    digis = [b for _a, b, _e in hops[:-1]]
    port = hops[0][2].port if hops else -1
    path = {'mode': mode, 'cost': total, 'hops': out, 'port': port, 'connect': '', 'reason': ''}
    if len(digis) > AX25_DIGIS_MAX:
        path['reason'] = 'too_many_digis'
    elif hops:
        dest = hops[-1][1]
        path['connect'] = f'C {dest}' + (f" via {' '.join(digis)}" if digis else '')
    return path


def search(graph, own, dest, mode: str = 'all', max_hops: int = AX25_HOPS_MAX, now: float = None) -> dict:
    """ §5.3. own: the own call(s); the first one in the graph is the start """
    if mode not in MODES:
        raise ValueError(f'mode {mode!r}')
    now = time.time() if now is None else now
    max_hops = max(1, min(int(max_hops), AX25_HOPS_MAX))
    target = norm_name(dest)
    result = {'dest': target, 'dest_known': target in graph.stations, 'paths': [], 'nearest': None,
              'truncated': False}
    start = next((norm_name(c) for c in own if norm_name(c) in graph.stations), '')
    if not target or not start or target == start:
        result['nearest'] = {'call': start, 'reason': 'no_start' if not start else 'no_dest'}
        return result
    seen = set()
    wanted = ('short', 'best', 'safe') if mode == 'all' else (mode,)
    for m in wanted:
        adj = _ax25_adj(graph, safe=(m == 'safe'))
        prev, trunc = (_short(adj, start, target, max_hops) if m == 'short'
                       else _best(adj, start, target, max_hops, now))
        result['truncated'] |= trunc
        hops = _walk(prev, target)
        if not hops:
            continue
        key = tuple((a, b) for a, b, _e in hops)
        if key in seen:
            continue
        seen.add(key)
        result['paths'].append(_path(m, hops, now))
    if not result['paths']:
        result['nearest'] = {'call': start, 'reason': 'limit' if result['truncated'] else 'no_route'}
    return result
