"""
net.route (doc/protokolle/NETZ_LAGEBILD.md §5): an AX.25 way from the own station to a destination on the graph of
model.py - layers 'ax25' and 'live' with kind 'digi' only (onward connects and NET/ROM are no AX.25 hops).
PRIO 144 (§5.4): also mixed chains - AX.25 (over digis) to a node, there 'C' onward, over several nodes; one stage
per thing the user types, with the text he would type.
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
STAGE_COST = 50                 # §5.4: each stage after the first - an equal AX.25 way wins
LINK_DIGI, LINK_NODE, LINK_NETROM = 'digi', 'node_connect', 'netrom'
_PHASE_NODE = -1                # search state: past the AX.25 stage (only node links from here)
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


def _best(adj, start, dest, max_hops, now, costs=None):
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
            new = (cost + (costs[id(e)] if costs is not None else hop_cost(e, now)), hops + 1)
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


def link_kind(e) -> str:
    """ §5.4: the kind of a link - an AX.25 hop ('digi', also the last one), a connect at a node ('node_connect':
    onward, live node_ax25 / uncertain) or NET/ROM at a node ('netrom': netrom layer, live netrom); '' = none """
    if e.layer == 'ax25' or (e.layer == 'live' and e.kind == 'digi'):
        return LINK_DIGI
    if e.layer == 'onward' or (e.layer == 'live' and e.kind in ('node_ax25', 'uncertain')):
        return LINK_NODE
    if e.layer == 'netrom' or (e.layer == 'live' and e.kind == 'netrom'):
        return LINK_NETROM
    return ''


def _weakest(certs) -> str:
    rank = {c: i for i, c in enumerate(('uncertain', 'reported', 'proven'))}
    return min(certs, key=lambda c: rank.get(c, 0)) if certs else 'uncertain'


def _ax25_stage(start, hops, out, span):
    digis = [b for _a, b, _e in hops[:-1]]
    stage = {'at': start, 'kind': 'ax25', 'to': hops[-1][1] if hops else '', 'via': digis,
             'port': hops[0][2].port if hops else -1, 'cert': _weakest([r[2] for r in out[span[0]:span[1]]]),
             'connect': '', 'span': list(span)}
    if hops and len(digis) <= AX25_DIGIS_MAX:
        stage['connect'] = f"C {stage['to']}" + (f" via {' '.join(digis)}" if digis else '')
    return stage


def _rows(hops, kinds, now):
    out, total = [], 0
    for (a, b, e), kind in zip(hops, kinds):
        c = hop_cost(e, now)
        total += c
        out.append([a, b, e.cert, c, ','.join(sorted(e.sources)), kind])
    return out, total


def _path(mode, hops, now):
    out, total = _rows(hops, [LINK_DIGI] * len(hops), now)
    digis = [b for _a, b, _e in hops[:-1]]
    port = hops[0][2].port if hops else -1
    start = hops[0][0] if hops else ''
    stage = _ax25_stage(start, hops, out, (0, len(hops)))
    path = {'mode': mode, 'kind': 'ax25', 'cost': total, 'hops': out, 'port': port, 'connect': stage['connect'],
            'reason': '', 'stages': [stage]}
    if len(digis) > AX25_DIGIS_MAX:
        path['reason'] = 'too_many_digis'
    return path


# ---------------------------------------------------------------- mixed chains (§5.4)
def _mixed_adj(graph, now):
    """ (ax25: undirected AX.25 hops, out: directed node links {from: [(to, Edge, kind)]}, costs {id(edge): hop
    cost}); built once per search, 'safe' filters while it searches """
    ax25, out, costs = {}, {}, {}
    for e in graph.edges.values():
        kind = link_kind(e)
        if kind:
            costs[id(e)] = hop_cost(e, now)
        if kind == LINK_DIGI:
            ax25.setdefault(e.a, []).append((e.b, e))
            ax25.setdefault(e.b, []).append((e.a, e))
        elif kind:
            if e.dir in ('ab', 'both'):
                out.setdefault(e.a, []).append((e.b, e, kind))
            if e.dir in ('ba', 'both'):
                out.setdefault(e.b, []).append((e.a, e, kind))
    for links in out.values():
        links.sort(key=lambda x: (x[0], x[2]))
    for links in ax25.values():
        links.sort(key=lambda x: x[0])
    return ax25, out, costs


def _mixed(adj, start, dest, max_hops, now, mode):
    """ Dijkstra over (call, phase): phase AX (True) in the first stage, False after the first node link. The AX.25
    hops of the first stage ride with the label (at most AX25_DIGIS_MAX + 1). 'short' counts links.
    A call may come twice (once in each phase): _mixed_path drops such a way (no loops, §6.3 rule).
    Returns (prev, goal state or None, truncated) """
    ax25, out, costs = adj
    safe = mode == 'safe'
    first = (start, True)
    dist = {first: (0, 0, 0)}           # (cost, links, AX.25 hops of the first stage)
    prev = {first: None}
    tie = itertools.count()
    heap = [(0, 0, 0, next(tie), first)]
    truncated = False
    goal = None
    while heap:
        cost, hops, n_ax, _t, state = heapq.heappop(heap)
        if (cost, hops, n_ax) != dist.get(state):
            continue
        call, in_ax = state
        if call == dest and not in_ax:
            goal = state
            break
        if hops >= max_hops:
            continue
        steps = []
        if in_ax and n_ax <= AX25_DIGIS_MAX:
            steps += [(other, e, LINK_DIGI, (other, True), n_ax + 1) for other, e in ax25.get(call, ())]
        if call != start and (n_ax or not in_ax):
            steps += [(other, e, kind, (other, False), n_ax) for other, e, kind in out.get(call, ())]
        for other, e, kind, nxt, ax_next in steps:
            if (safe and e.cert != 'proven') or other == start:
                continue
            step = 1 if mode == 'short' else costs[id(e)] + (STAGE_COST if kind != LINK_DIGI else 0)
            new = (cost + step, hops + 1, ax_next)
            old = dist.get(nxt)
            if old is None and len(dist) >= SEARCH_NODES_MAX:
                truncated = True
                continue
            if old is None or new < old:
                dist[nxt] = new
                prev[nxt] = (state, e, kind)
                heapq.heappush(heap, (new[0], new[1], new[2], next(tie), nxt))
    return prev, goal, truncated


def _mixed_path(mode, prev, goal, now):
    hops, kinds = [], []
    state = goal
    while prev[state] is not None:
        before, e, kind = prev[state]
        hops.append((before[0], state[0], e))
        kinds.append(kind)
        state = before
    hops.reverse()
    kinds.reverse()
    calls = [hops[0][0]] + [b for _a, b, _e in hops]
    if len(calls) != len(set(calls)):
        return None                     # a loop (a call in both phases): no chain to offer
    out, total = _rows(hops, kinds, now)
    n_ax = sum(1 for k in kinds if k == LINK_DIGI)       # the AX.25 hops of the first stage come first
    stages = [_ax25_stage(hops[0][0], hops[:n_ax], out, (0, n_ax))]
    for i in range(n_ax, len(hops)):
        a, b, _e = hops[i]
        stages.append({'at': a, 'kind': kinds[i], 'to': b, 'via': [], 'port': -1, 'cert': out[i][2],
                       'connect': f'C {b}', 'span': [i, i + 1]})
    total += STAGE_COST * (len(stages) - 1)
    return {'mode': mode, 'kind': 'mixed', 'cost': total, 'hops': out, 'port': stages[0]['port'],
            'connect': stages[0]['connect'], 'reason': '', 'stages': stages}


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
    mixed_adj = _mixed_adj(graph, now)      # its hop costs serve the AX.25 search as well
    adjs = {}
    for m in wanted:
        safe = m == 'safe'
        adj = adjs[safe] = adjs[safe] if safe in adjs else _ax25_adj(graph, safe=safe)
        prev, trunc = (_short(adj, start, target, max_hops) if m == 'short'
                       else _best(adj, start, target, max_hops, now, mixed_adj[2]))
        result['truncated'] |= trunc
        hops = _walk(prev, target)
        if not hops:
            continue
        key = tuple((a, b, LINK_DIGI) for a, b, _e in hops)
        if key in seen:
            continue
        seen.add(key)
        result['paths'].append(_path(m, hops, now))
    adj = mixed_adj
    best_proven = False
    reached = any(to == target for links in adj[1].values() for to, _e, _k in links)
    # §5.4: mixed chains after the AX.25 ways, each different one once; a mixed chain ends with a node link -
    # none into the target, no search
    for m in wanted if reached else ():
        if m == 'safe' and best_proven:
            continue                    # the best chain has proven links only: safe finds the same
        prev, goal, trunc = _mixed(adj, start, target, max_hops, now, m)
        result['truncated'] |= trunc
        if goal is None:
            continue
        path = _mixed_path(m, prev, goal, now)
        if path is None:
            continue
        if m == 'best':
            best_proven = all(h[2] == 'proven' for h in path['hops'])
        key = tuple((h[0], h[1], h[5]) for h in path['hops'])
        if key in seen:
            continue
        seen.add(key)
        result['paths'].append(path)
    if not result['paths']:
        result['nearest'] = {'call': start, 'reason': 'limit' if result['truncated'] else 'no_route'}
    return result
