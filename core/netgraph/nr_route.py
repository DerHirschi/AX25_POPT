"""
net.nr_route (doc/protokolle/NETZ_LAGEBILD.md §6): a way to a distant destination as a chain of hand connects -
the user connects the first node, types 'C <next>' there, and so on. Read only: PoPT never connects, never types at
a node, never starts an NRR (that is routing.trace on a click, §6.6).

Input is a copy of the sources (NrSources), taken by the facade under the routing lock; here no lock is taken.

    src = NrSources(own={'MD1NOD'}, peers=[...], routes={...}, nodes={...}, heard=[...], nrr=[...], live=[...])
    search(src, 'MD7USR', mode='all', max_links=8, now=t) -> §6.4
"""
import heapq
import itertools
import time

from core.netgraph.limits import NR_CHAIN_MAX, NR_SEARCH_NODES, NRR_PROVEN_S
from core.netgraph.model import norm_call, norm_name

MODES = ('best', 'short', 'safe', 'all')
CERT_BASE = {'proven': 100, 'reported': 150, 'uncertain': 300}
HORIZON = 60000                 # NET/ROM transport time 'unreachable' (core/routing/constants.HORIZON)


class NrSources:
    """ copies of the sources (§6.2), plain data:
    own:    own calls (every port, every SSID)
    peers:  [{call, alias, port, up, quality (10 ms), digis, internal}]
    routes: {neighbour call: {destination call: transport time (10 ms) as getquality gives it, 0 = none}}
    nodes:  {node call: alias} of RoutingDB.nodes
    heard:  [{call, alias, port_id, digis_h, last}] heard NODES broadcasts
    nrr:    [{dest, status, hops, finished, rtt}] NRR results (hops: str or {call, missing})
    live:   [(a, b, port, kind, first, last, n, proven)] live edges (D4)
    locked: {(neighbour call, destination call)} locked ways """

    def __init__(self, own=(), peers=(), routes=None, nodes=None, heard=(), nrr=(), live=(), locked=()):
        self.own = {norm_call(c) for c in own} - {''}
        self.peers = list(peers or ())
        self.routes = dict(routes or {})
        self.nodes = dict(nodes or {})
        self.heard = list(heard or ())
        self.nrr = list(nrr or ())
        self.live = list(live or ())
        self.locked = set(locked or ())


class _Link:
    __slots__ = ('frm', 'to', 'cert', 'reason', 'args', 'port', 'tt', 'digis')

    def __init__(self, frm, to, cert, reason, args=None, port=-1, tt=0, digis=()):
        self.frm, self.to, self.cert, self.reason = frm, to, cert, reason
        self.args = dict(args or {})
        self.port, self.tt, self.digis = int(port), int(tt or 0), tuple(digis)

    def cost(self) -> int:
        return CERT_BASE[self.cert] + max(0, min(self.tt, HORIZON))


def _hop_call(hop) -> str:
    if isinstance(hop, dict):
        return '' if hop.get('missing') else norm_call(hop.get('call'))
    return norm_call(hop)


class _Net:
    """ the directed link table of §6.2 """

    def __init__(self, src: NrSources, since_s: float, now: float):
        self.src = src
        self.links = {}             # from -> {to: _Link} (the strongest per pair)
        self.alias = {}             # call -> alias (display, loop check)
        self.start = 'OWN'          # one virtual start for every own call
        for call, alias in src.nodes.items():
            c = norm_call(call)
            if c and alias:
                self.alias[c] = str(alias).upper()[:6]
        self._own_links()
        self._heard_links(now, since_s)
        self._route_links()
        self._nrr_links(now, since_s)
        self._live_links(now, since_s)

    def is_own(self, call) -> bool:
        return call in self.src.own

    def add(self, link: _Link):
        if not link.to or link.to == link.frm or self.is_own(link.to):
            return
        here = self.links.setdefault(link.frm, {})
        old = here.get(link.to)
        if old is None or (CERT_BASE[link.cert], link.tt) < (CERT_BASE[old.cert], old.tt):
            here[link.to] = link

    def _own_links(self):
        for p in self.src.peers:
            call = norm_call(p.get('call'))
            if not call or p.get('internal') or not p.get('up'):
                continue
            if p.get('alias'):
                self.alias.setdefault(call, str(p['alias']).upper()[:6])
            self.add(_Link(self.start, call, 'proven', 'nr_link_up',
                           {'port': int(p.get('port', -1)), 'quality': int(p.get('quality') or 0)},
                           port=p.get('port', -1), tt=p.get('quality') or 0,
                           digis=[norm_call(d) for d in p.get('digis') or () if norm_call(d)]))

    def _heard_links(self, now, since_s):
        for h in self.src.heard:
            call = norm_call(h.get('call'))
            last = float(h.get('last') or 0.0)
            if not call or now - last > since_s:
                continue
            if h.get('alias'):
                self.alias.setdefault(call, str(h['alias']).upper()[:6])
            digis = [norm_call(d) for d in h.get('digis_h') or () if norm_call(d)]
            self.add(_Link(self.start, call, 'reported', 'nodes_heard',
                           {'port': int(h.get('port_id', -1)), 'last': last, 'digis': ' '.join(digis)},
                           port=h.get('port_id', -1), digis=digis))

    def _route_links(self):
        up = {norm_call(p.get('call')) for p in self.src.peers if p.get('up') and not p.get('internal')}
        for nb, dests in self.src.routes.items():
            nb = norm_call(nb)
            if nb not in up:
                continue
            for dest, tt in (dests or {}).items():
                dest = norm_call(dest)
                try:
                    tt = int(tt or 0)
                except (TypeError, ValueError):
                    continue
                if not dest or tt <= 0 or tt >= HORIZON or (nb, dest) in self.src.locked:
                    continue
                self.add(_Link(nb, dest, 'reported', 'nr_reported', {'tt': tt}, tt=tt))

    def _nrr_links(self, now, since_s):
        for r in self.src.nrr:
            if r.get('status') != 'ok':
                continue
            age = now - float(r.get('finished') or 0.0)
            if age > since_s:
                continue
            cert = 'proven' if age <= NRR_PROVEN_S else 'reported'
            calls = [c for c in (_hop_call(h) for h in r.get('hops') or ()) if c]
            calls = [self.start if self.is_own(c) else c for c in calls]
            if calls and calls[0] != self.start:
                calls.insert(0, self.start)
            for frm, to in zip(calls, calls[1:]):
                if frm == self.start and to not in self.links.get(self.start, {}):
                    continue            # an NRR way starts over an own link that is up: else not usable
                self.add(_Link(frm, to, cert, 'nrr_way', {'age_s': int(age), 'rtt': r.get('rtt')}))

    def _live_links(self, now, since_s):
        for ent in self.src.live:
            try:
                a, b, port, kind, _first, last, n, proven = ent
            except (TypeError, ValueError):
                continue
            if kind not in ('netrom', 'node_ax25', 'uncertain') or now - float(last or 0.0) > since_s:
                continue
            a, b = norm_name(a), norm_name(b)
            if not a or not b:
                continue
            a = self.start if self.is_own(a) else a
            if a == self.start:
                continue                # a link from us is an own link or a heard node, not a live edge
            cert = 'uncertain' if kind == 'uncertain' or not proven else 'proven'
            self.add(_Link(a, b, cert, 'live_text' if kind == 'uncertain' else 'live_seen',
                           {'last': float(last or 0.0), 'n': int(n or 0)}, port=port))

    def key(self, call) -> tuple:
        """ the loop check (§6.3): the call and the alias of a NET/ROM node """
        alias = self.alias.get(call)
        return (call, alias) if alias else (call,)


def _resolve(net: _Net, dest: str):
    """ (call, [candidates]) - a call as it is; an alias that one node carries -> its call; several -> ambiguous """
    text = str(dest or '').strip().upper()
    call = norm_call(text)
    known = set(net.alias) | set(net.links) | {to for tos in net.links.values() for to in tos}
    if call and call in known:
        return call, []                 # a known call first: an alias often looks like a call (DST4)
    hits = sorted({c for c, a in net.alias.items() if a == text})
    if len(hits) == 1:
        return hits[0], []
    if len(hits) > 1:
        return '', hits
    return call, []


def _search(net: _Net, target: str, mode: str, max_links: int):
    """ best-first over states (node, path): no node twice in a path, at most max_links links.
    Order: best/safe by (cost, links), short by (links, cost). Returns (links or None, truncated) """
    def rank(weight, n):
        return (n, weight) if mode == 'short' else (weight, n)

    tie = itertools.count()
    heap = [(rank(0, 0), next(tie), 0, 0, net.start, (), frozenset())]
    best_at = {}
    states = 0
    while heap:
        _r, _t, weight, n_links, node, path, seen = heapq.heappop(heap)
        if node == target:
            return list(path), False
        if n_links >= max_links:
            continue
        for to, link in sorted(net.links.get(node, {}).items()):
            if mode == 'safe' and link.cert == 'uncertain':
                continue
            keys = net.key(to)
            if any(k in seen for k in keys):
                continue                # no loops (§6.3)
            new_w, new_n = weight + link.cost(), n_links + 1
            r = rank(new_w, new_n)
            old = best_at.get((to, new_n))
            if old is not None and old <= r:
                continue
            states += 1
            if states > NR_SEARCH_NODES * NR_CHAIN_MAX:
                return None, True
            best_at[(to, new_n)] = r
            heapq.heappush(heap, (r, next(tie), new_w, new_n, to, path + (link,), seen | set(keys)))
    return None, False


def _chain(net: _Net, mode: str, links: list) -> dict:
    out, steps = [], []
    for i, link in enumerate(links):
        connect = f'C {link.to}'
        if i == 0 and link.digis:
            connect += f" via {' '.join(link.digis)}"
        steps.append(connect)
        out.append({'from': '' if link.frm == net.start else link.frm, 'to': link.to,
                    'alias': net.alias.get(link.to, ''), 'cert': link.cert, 'reason': link.reason,
                    'args': link.args, 'connect': connect, 'port': link.port if i == 0 else -1})
    return {'mode': mode, 'cost': sum(link.cost() for link in links), 'links': out, 'steps': steps,
            'uncertain': any(link.cert == 'uncertain' for link in links)}


def search(src: NrSources, dest, mode: str = 'all', max_links: int = NR_CHAIN_MAX, since_s: float = 24 * 3600,
           now: float = None) -> dict:
    if mode not in MODES:
        raise ValueError(f'mode {mode!r}')
    now = time.time() if now is None else now
    max_links = max(1, min(int(max_links), NR_CHAIN_MAX))
    net = _Net(src, float(since_s), now)
    target, candidates = _resolve(net, dest)
    known_nodes = set(net.alias) | {norm_call(c) for c in src.nodes} | set(net.links.get(net.start, {}))
    reached = {to for tos in net.links.values() for to in tos}
    kind = 'node' if target in known_nodes else ('station' if target in reached else 'unknown')
    result = {'dest': str(dest or '')[:12], 'dest_resolved': target, 'dest_kind': kind, 'ambiguous': candidates,
              'chains': [], 'nearest': None, 'truncated': False,
              'nrr_hint': {'node': target, 'possible': target in {norm_call(c) for c in src.nodes}}}
    if candidates or not target or net.is_own(target):
        return result
    seen = set()
    for m in (('best', 'short', 'safe') if mode == 'all' else (mode,)):
        links, trunc = _search(net, target, m, max_links)
        result['truncated'] |= trunc
        if not links:
            continue
        key = tuple(link.to for link in links)
        if key in seen:
            continue
        seen.add(key)
        result['chains'].append(_chain(net, m, links))
    _prefer_certain(result['chains'])
    if not result['chains']:
        reason = 'limit' if result['truncated'] else ('no_route' if kind != 'unknown' else 'not_in_table')
        result['nearest'] = {'call': '', 'links': 0, 'reason': reason}
    return result


def _prefer_certain(chains: list):
    """ §6.4: a chain with an uncertain link never comes first when one without is within 1.5 x its cost """
    if not chains or not chains[0]['uncertain']:
        return
    for i, ch in enumerate(chains[1:], 1):
        if not ch['uncertain'] and ch['cost'] <= 1.5 * chains[0]['cost']:
            chains.insert(0, chains.pop(i))
            return
