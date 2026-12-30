"""
Graph model of the network picture (doc/protokolle/NETZ_LAGEBILD.md §3): stations and edges with layer, kind and
certainty; the merge rules of §3.5. Pure, Tk-free, no lock (it works on copies of the sources).

    g = Graph()
    g.add_edge('MD7USR', 'MD9DIG', 'ax25', 'proven', 'mh', last=t, port=1)
    g.edge('MD7USR', 'MD9DIG', 'ax25')      -> Edge (the same pair in either order is one edge)
    g.answer(own={'MD1NOD'}, limit_nodes=1500, limit_edges=4000)   -> the lists of net.graph (§7)
"""
import re

LAYERS = ('ax25', 'onward', 'live', 'netrom', 'rep')
DEFAULT_LAYERS = ('ax25', 'onward', 'live')         # NET/ROM: its own layer, off by default (§3.2)
# NETX 3.5.1 (bbs_netx.md, user 29.12.): what other boxes REPORTED (NETX routes/links, POPTST), its own layer -
# off by default, never in a route search, never merged with an own edge (own wins in the display), admin only
OWN_LAYERS = ('ax25', 'onward', 'live', 'netrom')
REP_KINDS = ('fwd', 'netrom')
REP_STATES = ('ok', 'bad', 'unknown')
CERTS = ('uncertain', 'reported', 'proven')
CERT_RANK = {c: i for i, c in enumerate(CERTS)}
TYPS = ('own', 'digi', 'node', 'bbs', 'user', 'unknown')
TYP_RANK = {'unknown': 0, 'user': 1, 'digi': 2, 'bbs': 3, 'node': 4, 'own': 5}   # a better known kind wins
LIVE_KINDS = ('digi', 'dest', 'node_ax25', 'netrom', 'uncertain')

_CALL_RE = re.compile(r'^[A-Z0-9]{1,6}(-([0-9]|1[0-5]))?\Z')
_ALIAS_RE = re.compile(r'^[A-Z0-9#_&$%!?.+/-]{1,6}\Z')
NAME_MAX = 9


def norm_call(value) -> str:
    """ upper case, stripped, '-0' dropped; '' when it is no AX.25 call """
    call = str(value or '').strip().upper()
    if call.endswith('-0'):
        call = call[:-2]
    return call if _CALL_RE.match(call) else ''


def is_call(value) -> bool:
    return bool(norm_call(value))


def norm_name(value) -> str:
    """ a call (normalised) or a NET/ROM alias; '' for anything else - empty, too long, control characters,
    'HOME' (the old GUI name of the own station, review F6) """
    text = str(value or '').strip().upper()
    if not text or len(text) > NAME_MAX or text == 'HOME':
        return ''
    call = norm_call(text)
    if call:
        return call
    return text if _ALIAS_RE.match(text) else ''


def stronger(cert_a: str, cert_b: str) -> str:
    return cert_a if CERT_RANK.get(cert_a, 0) >= CERT_RANK.get(cert_b, 0) else cert_b


class Station:
    __slots__ = ('call', 'alias', 'typ', 'sources', 'last', 'pos', 'flags')

    def __init__(self, call: str):
        self.call = call
        self.alias = ''
        self.typ = 'unknown'
        self.sources = set()
        self.last = 0.0
        self.pos = None             # (lat, lon, src, approx)
        self.flags = set()          # '?' = call only claimed (call_unproven, §3.3)

    def row(self) -> list:
        lat, lon, src = (self.pos[0], self.pos[1], self.pos[2]) if self.pos else (None, None, '')
        return [self.call, self.alias, self.typ, lat, lon, src, round(self.last, 1), ''.join(sorted(self.flags))]


class Edge:
    __slots__ = ('a', 'b', 'layer', 'cert', 'sources', 'first', 'last', 'n', 'port', 'quality', 'rtt_ms', 'dir',
                 'kind', 'rep')

    def __init__(self, a, b, layer, kind=''):
        self.a, self.b, self.layer, self.kind = a, b, layer, kind
        self.cert = 'uncertain'
        self.sources = set()
        self.first = self.last = 0.0
        self.n = 0
        self.port = -1
        self.quality = None
        self.rtt_ms = None
        self.dir = 'ab'
        self.rep = None             # layer 'rep': {by, asof, signed, state, medium, ok_pct, hops, key} (NETX 3.5.1)

    def other(self, call: str) -> str:
        return self.b if call == self.a else self.a

    def row(self) -> list:
        return [self.a, self.b, self.layer, self.cert, round(self.last, 1), self.n, self.port, self.quality,
                self.rtt_ms, self.dir, self.kind]


class Graph:
    """ stations by call, edges by (pair, layer, kind); merge rules §3.5 """

    def __init__(self):
        self.stations = {}
        self.edges = {}
        self.refused = 0            # names that are no call / alias

    def station(self, call) -> Station:
        return self.stations.get(call)

    def add_station(self, call, source: str, typ: str = 'unknown', alias: str = '', last: float = 0.0,
                    pos=None, unproven: bool = False):
        name = norm_name(call)
        if not name:
            self.refused += 1
            return None
        st = self.stations.get(name)
        if st is None:
            st = self.stations[name] = Station(name)
        st.sources.add(source)
        if TYP_RANK.get(typ, 0) > TYP_RANK.get(st.typ, 0):
            st.typ = typ
        if alias and not st.alias:
            st.alias = str(alias)[:6]
        st.last = max(st.last, float(last or 0.0))
        if pos is not None and st.pos is None:
            st.pos = pos
        if unproven:
            st.flags.add('?')
        return st

    @staticmethod
    def _key(a, b, layer, kind):
        return (a, b, layer, kind) if a <= b else (b, a, layer, kind)

    def edge(self, a, b, layer, kind=''):
        a, b = norm_name(a), norm_name(b)
        return self.edges.get(self._key(a, b, layer, kind))

    def add_edge(self, a, b, layer: str, cert: str, source: str, last: float = 0.0, first: float = None, n: int = 1,
                 port: int = -1, quality=None, rtt_ms=None, kind: str = ''):
        """ one edge a -> b; the same pair (either order), layer and kind is merged: the strongest certainty,
        sources joined, n added, times widened, both directions -> dir 'both' """
        if layer not in LAYERS or cert not in CERT_RANK:
            raise ValueError(f'layer {layer!r} / certainty {cert!r}')
        a, b = norm_name(a), norm_name(b)
        if not a or not b or a == b:
            self.refused += 1
            return None
        key = self._key(a, b, layer, kind)
        e = self.edges.get(key)
        if e is None:
            e = self.edges[key] = Edge(key[0], key[1], layer, kind)
            e.cert = cert
            e.dir = 'ab' if key[0] == a else 'ba'
            e.first = float(first if first is not None else last or 0.0)
        else:
            e.cert = stronger(e.cert, cert)
            here = 'ab' if key[0] == a else 'ba'
            if e.dir != here:
                e.dir = 'both'
            if first is not None or last:
                e.first = min(e.first or float('inf'), float(first if first is not None else last))
        e.sources.add(source)
        e.last = max(e.last, float(last or 0.0))
        e.n += max(1, int(n or 1))
        if port is not None and int(port) >= 0 and e.port < 0:
            e.port = int(port)
        if quality is not None:
            # merged with max(): for a NET/ROM edge quality is a transport time (10 ms, PRIO 143), smaller is
            # better - two values of one edge keep the worse one. Pessimistic on purpose (KOORDINATION P143)
            e.quality = int(quality) if e.quality is None else max(e.quality, int(quality))
        if rtt_ms is not None:
            e.rtt_ms = int(rtt_ms) if e.rtt_ms is None else min(e.rtt_ms, int(rtt_ms))
        return e

    def add_reported(self, a, b, kind: str, info: dict):
        """ NETX 3.5.1: one reported edge in the layer 'rep' (certainty reported, source rep) - a fact of its own
            next to any own edge of the pair, never merged into it; the same pair and kind again: the newer asof
            wins. info: {by, asof, signed, state, medium, ok_pct, hops, key} as netrep.graph gives it """
        if kind not in REP_KINDS:
            self.refused += 1
            return None
        old = self.edge(a, b, 'rep', kind)
        asof = float(info.get('asof') or 0)
        if old is not None and old.rep is not None and float(old.rep.get('asof') or 0) >= asof:
            return old
        e = self.add_edge(a, b, 'rep', 'reported', 'rep', last=asof, kind=kind)
        if e is not None:
            e.n = 1
            e.rep = dict(info)
        return e

    def neighbours(self, call, layers=None, kinds=None):
        """ [(other call, Edge)] of a station; layers / kinds: a filter """
        out = []
        for e in self.edges.values():
            if call not in (e.a, e.b):
                continue
            if layers is not None and e.layer not in layers:
                continue
            if kinds is not None and e.kind not in kinds:
                continue
            out.append((e.other(call), e))
        return out

    def adjacency(self, layers=None, kinds=None) -> dict:
        """ {call: [(other, Edge)]} in one pass (the searches) """
        adj = {}
        for e in self.edges.values():
            if layers is not None and e.layer not in layers:
                continue
            if kinds is not None and e.kind not in kinds:
                continue
            adj.setdefault(e.a, []).append((e.b, e))
            adj.setdefault(e.b, []).append((e.a, e))
        return adj

    def answer(self, own=(), layers=DEFAULT_LAYERS, limit_nodes: int = 1500, limit_edges: int = 4000) -> dict:
        """ the lists of net.graph (§7): the surroundings of the own station first, then by age (newest first);
        truncated says how many are missing """
        edges = [e for e in self.edges.values() if e.layer in layers]
        shown = {(e.a, e.b) for e in edges if e.layer != 'rep'}
        # NETX 3.5.1: an own edge of the same pair wins in the display, the reported one only in its details
        reported = [e for e in edges if e.layer == 'rep']
        edges = [e for e in edges if e.layer != 'rep' or (e.a, e.b) not in shown]
        own = {norm_name(c) for c in own} - {''}
        near = set(own)
        for e in edges:
            if e.a in own or e.b in own:
                near.update((e.a, e.b))
        edges.sort(key=lambda e: (not (e.a in own or e.b in own), -e.last, e.a, e.b))
        used = [c for c in self.stations if c in near] + [c for c in self.stations if c not in near]
        used.sort(key=lambda c: (c not in own, c not in near, -self.stations[c].last, c))
        keep_st = used[:max(0, int(limit_nodes))]
        kept = set(keep_st)
        out_e = [e for e in edges if e.a in kept and e.b in kept][:max(0, int(limit_edges))]
        ans = {
            'stations': [self.stations[c].row() for c in keep_st],
            'edges': [e.row() for e in out_e],
            'truncated': {'stations': len(used) - len(keep_st), 'edges': len(edges) - len(out_e)},
        }
        if 'rep' in layers:
            # the details of the reported edges whose ends are in the answer: [a, b, kind, by, asof, signed, state,
            # medium, ok_pct, hops, key, shown] - shown False: an own edge of the pair is drawn instead (tooltip)
            ans['reported'] = [rep_row(e, (e.a, e.b) not in shown) for e in reported
                               if e.a in kept and e.b in kept][:max(0, int(limit_edges))]
        return ans


def rep_row(e, shown: bool) -> list:
    r = e.rep or {}
    return [e.a, e.b, e.kind, str(r.get('by') or ''), int(r.get('asof') or 0), r.get('signed') is True,
            str(r.get('state') or 'unknown'), str(r.get('medium') or ''), r.get('ok_pct'), r.get('hops'),
            str(r.get('key') or ''), bool(shown)]
