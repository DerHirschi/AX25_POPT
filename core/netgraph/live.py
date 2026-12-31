"""
Live paths in the core (doc/protokolle/NETZ_LAGEBILD.md §4, D1-D4): the path per channel, the live edge list the
core fills itself from the typed livepath events, its storage in the config area net_live_edges and the one-time
takeover of gui_pacman / netplan.

    learn_livepath(core, ch_id, port_id, my_call, hops, reset)   the hops of a livepath event into the edge list
    learn_onward_edge(core, port_id, prev, call, kind)           a confirmed onward connect (CORE-FWDCONN-R83)
    forget_path(core, ch_id)                                     disconnect: the channel path is emptied
    onward_kind(core, prev, call, port_id)                              §3.3: (kind, cert) of an onward connect

Edges are (a, b, port, kind) with first, last, n, proven; full lists push out an unproven edge first (Security
SHOULD 3). The area is never exported (cfg/schema RUNTIME_SECTIONS). Tk-free, Python >= 3.8, never raises into the
connection code (a failure is logged, the event still goes out).
"""
import threading
import time

from cfg.logger_config import logger
from core.netgraph.limits import EDGE_NEXT_MAX, EDGES_MAX, EDGES_PORT_MAX, LIVE_PATH_HOPS
from core.netgraph.model import LIVE_KINDS, norm_call, norm_name

AREA = 'net_live_edges'
AREA_VERSION = 1
HOME = 'HOME'


def _hop(value):
    """ [call, kind, proven, alias] -> (name, kind, proven, alias) or None """
    try:
        call, kind, proven, alias = value
    except (TypeError, ValueError):
        return None
    name = norm_name(call)
    if not name or kind not in LIVE_KINDS:
        return None
    return name, kind, proven is True, norm_name(alias)[:6]     # Security KANN 1: the alias through the name check too


class LiveEdges:
    def __init__(self, edges_max: int = EDGES_MAX, port_max: int = EDGES_PORT_MAX, next_max: int = EDGE_NEXT_MAX):
        self._lock = threading.Lock()
        self._edges = {}            # (a, b, port, kind) -> [first, last, n, proven]
        self._n_from = {}           # a -> edges from a; port -> edges on it (KANN 2: _trim only on an overflow)
        self._n_port = {}
        self._paths = {}            # ch_id -> [{call, kind, proven, since}]
        self.migrated = False
        self.refused = 0            # names / entries that were no call or alias, broken stored entries
        self.dirty = False
        self.version = 0            # grows with every change of the edge list
        self._max, self._port_max, self._next_max = int(edges_max), int(port_max), int(next_max)

    # ---- learning ---------------------------------------------------------------------------------------------
    def learn(self, ch_id: int, port_id: int, my_call: str, hops, now: float = None, reset: bool = False,
              edges: bool = True) -> int:
        """ the hops of one event, after the channel's path (reset: the path starts at my_call); returns the
        number of edges learnt. Only edges of this connection, with its port (review F5). edges=False: the path
        only (an onward connect before its confirmation, CORE-FWDCONN-R83: learn_edge later) """
        now = time.time() if now is None else float(now)
        if not ch_id and not reset:
            return 0            # channel 0 keeps no path: an onward hop there has no known start
        mine = norm_call(my_call)
        good = []
        for raw in hops or ():
            hop = _hop(raw)
            if hop is None:
                self.refused += 1
                continue
            good.append(hop)
        n = 0
        with self._lock:
            path = [] if reset else self._paths.get(int(ch_id), [])
            prev = path[-1]['call'] if path else mine
            for name, kind, proven, _alias in good:
                back = [i for i, h in enumerate(path) if h['call'] == name]
                if back:
                    del path[back[-1] + 1:]         # 'reconnected to' an earlier hop: back there, nothing learnt
                    prev = name
                    continue
                if edges and prev and prev != name:
                    self._add(prev, name, int(port_id), kind, now, now, 1, proven)
                    n += 1
                if not path or path[-1]['call'] != name:
                    path.append({'call': name, 'kind': kind, 'proven': proven, 'since': round(now, 1)})
                prev = name
            del path[:-LIVE_PATH_HOPS]
            if ch_id:
                self._paths[int(ch_id)] = path
            if n:
                self.dirty = True
                self.version += 1
        return n

    def learn_edge(self, a: str, b: str, port_id: int, kind: str, now: float = None) -> int:
        """ one unproven edge a -> b of a confirmed onward connect (CORE-FWDCONN-R83); 1 if learnt """
        hop_a, hop_b = _hop((a, kind, False, '')), _hop((b, kind, False, ''))
        if hop_a is None or hop_b is None or hop_a[0] == hop_b[0]:
            self.refused += 1
            return 0
        now = time.time() if now is None else float(now)
        with self._lock:
            self._add(hop_a[0], hop_b[0], int(port_id), kind, now, now, 1, False)
            self.dirty = True
            self.version += 1
        return 1

    def reset(self, ch_id: int):
        with self._lock:
            self._paths.pop(int(ch_id), None)

    def path(self, ch_id: int) -> list:
        with self._lock:
            return [dict(h) for h in self._paths.get(int(ch_id), ())]

    def _add(self, a, b, port, kind, first, last, n, proven, trim: bool = True):
        key = (a, b, port, kind)
        e = self._edges.get(key)
        if e is None:
            self._edges[key] = [first, last, n, proven]
            self._n_from[a] = self._n_from.get(a, 0) + 1
            self._n_port[port] = self._n_port.get(port, 0) + 1
            if trim:
                self._trim(key)
        else:
            e[0], e[1] = min(e[0], first), max(e[1], last)
            e[2] += n
            e[3] = e[3] or proven

    def _trim(self, new):
        """ the limits after a new edge: per successor list, per port, in all - an unproven edge goes first (the
        oldest last), a proven one only when no unproven one is left in that limit; never the new edge itself
        unless only it is left. Security KANN 2 (SECURITY>CORE-65): the counters say whether a limit is passed, the
        list is scanned only then """
        for scope, limit, count in ((lambda k: k[0] == new[0], self._next_max, self._n_from.get(new[0], 0)),
                                    (lambda k: k[2] == new[2], self._port_max, self._n_port.get(new[2], 0)),
                                    (lambda k: True, self._max, len(self._edges))):
            if count <= limit:
                continue
            keys = [k for k in self._edges if scope(k)]
            over = len(keys) - limit
            if over <= 0:
                continue
            keys.sort(key=lambda k: (self._edges[k][3], self._edges[k][1], k == new))
            for k in keys[:over]:
                self._del(k)

    def _del(self, key):
        del self._edges[key]
        for counts, part in ((self._n_from, key[0]), (self._n_port, key[2])):
            counts[part] -= 1
            if not counts[part]:
                del counts[part]

    def _trim_all(self):
        """ the limits after a bulk load: per successor list, per port, in all; the same order as _trim """
        for group, limit in ((lambda k: k[0], self._next_max), (lambda k: k[2], self._port_max),
                             (lambda k: None, self._max)):
            groups = {}
            for k in self._edges:
                groups.setdefault(group(k), []).append(k)
            for keys in groups.values():
                over = len(keys) - limit
                if over > 0:
                    keys.sort(key=lambda k: (self._edges[k][3], self._edges[k][1]))
                    for k in keys[:over]:
                        self._del(k)

    # ---- reading ----------------------------------------------------------------------------------------------
    def rows(self, limit: int = None) -> list:
        """ [[a, b, port, kind, first, last, n, proven]] newest first """
        with self._lock:
            out = [[k[0], k[1], k[2], k[3], round(v[0], 1), round(v[1], 1), v[2], v[3]]
                   for k, v in self._edges.items()]
        out.sort(key=lambda r: (-r[5], r[0], r[1], r[2], r[3]))
        return out if limit is None else out[:int(limit)]

    def __len__(self):
        return len(self._edges)

    # ---- storage ----------------------------------------------------------------------------------------------
    def dump(self) -> dict:
        with self._lock:
            self.dirty = False
        return {'version': AREA_VERSION, 'migrated': bool(self.migrated), 'edges': self.rows()}

    def load(self, area) -> int:
        """ the stored area; every field checked, a broken entry is dropped and counted (never raises). Returns the
        number of edges taken """
        if not isinstance(area, dict):
            return 0
        self.migrated = area.get('migrated') is True
        taken = 0
        rows = area.get('edges') if isinstance(area.get('edges'), list) else []
        with self._lock:
            for row in rows:
                try:
                    a, b, port, kind, first, last, n, proven = row
                    a, b = norm_name(a), norm_name(b)
                    if not a or not b or a == b or kind not in LIVE_KINDS or type(port) is not int \
                            or not -1 <= port <= 255 or type(proven) is not bool or type(n) is not int or n < 1:
                        raise ValueError('field')
                    first, last = float(first), float(last)
                    if not (0 <= first <= last):
                        raise ValueError('time')
                except (TypeError, ValueError):
                    self.refused += 1
                    continue
                self._add(a, b, port, kind, first, last, n, proven, trim=False)
                taken += 1
            before = len(self._edges)
            self._trim_all()
            taken -= before - len(self._edges)
            self.version += 1
        return taken

    def migrate(self, pacman, netplan, home_for, now: float = None) -> int:
        """ §4.5, once: every edge of gui_pacman (all channels, port unknown) and of netplan becomes an uncertain,
        unproven edge; HOME becomes home_for(port_id). The old areas stay as they are """
        if self.migrated:
            return 0
        now = time.time() if now is None else float(now)
        n = 0

        def name(value, port):
            text = str(value or '').strip()
            return norm_name(home_for(port)) if text.upper() == HOME else norm_name(text)

        def take(node, hops, port):
            nonlocal n
            a = name(node, port)
            for hop in hops if isinstance(hops, (list, tuple)) else ():
                b = name(hop, port) if isinstance(hop, str) else ''
                if not a or not b or a == b:
                    self.refused += 1
                    continue
                self._add(a, b, port, 'uncertain', now, now, 1, False, trim=False)
                n += 1

        with self._lock:
            for record in (pacman or {}).values() if isinstance(pacman, dict) else ():
                paths = record[0] if isinstance(record, (list, tuple)) and record else {}
                for node, hops in (paths.items() if isinstance(paths, dict) else ()):
                    take(node, hops, -1)
            for port, nodes in (netplan or {}).items() if isinstance(netplan, dict) else ():
                try:
                    port = int(port)
                except (TypeError, ValueError):
                    self.refused += 1
                    continue
                for node, lists in (nodes.items() if isinstance(nodes, dict) else ()):
                    for hops in lists if isinstance(lists, (list, tuple)) else ():
                        take(node, hops, port if 0 <= port <= 255 else -1)
            self._trim_all()
            self.migrated = True
            self.dirty = True
            self.version += 1
        logger.info(f'netgraph: {n} edges taken over from gui_pacman/netplan as uncertain (once)')
        return n


# ---- the two sites in the connection code -----------------------------------------------------------------------
def _store(core):
    return getattr(core, 'net_live', None)


def learn_livepath(core, ch_id: int, port_id: int, my_call: str, hops, reset: bool = False,
                   edges: bool = True) -> list:
    """ the hops of a livepath event into the core's live edges (if it has the store); returns the hops as lists
    for the event fields my_call / hops (§4.1). edges=False: the channel's path only, no edge (an onward connect
    before its confirmation, §3.3). Never raises: the event goes out anyway """
    hops = list(hops or ())
    store = _store(core)
    if store is not None:
        try:
            store.learn(ch_id, port_id, my_call, hops, reset=reset, edges=edges)
        except Exception:       # noqa: BLE001  the edge list is the picture only, the connection goes on
            logger.exception('netgraph: livepath not learnt')
    # Security KANN 1 (SECURITY>CORE-65): only checked hops go into the event, in the form the store keeps
    return [list(h) for h in (_hop(raw) for raw in hops) if h is not None]


def learn_onward_edge(core, port_id: int, prev: str, call: str, kind: str) -> int:
    """ CORE-FWDCONN-R83 (§3.3): the edge prev -> call of an onward connect, once the next prompt or C text of
    the node confirmed it. Never raises """
    store = _store(core)
    if store is None:
        return 0
    try:
        return store.learn_edge(prev, call, port_id, kind)
    except Exception:       # noqa: BLE001  the edge list is the picture only, the connection goes on
        logger.exception('netgraph: onward edge not learnt')
        return 0


def forget_path(core, ch_id: int):
    """ disconnect: the channel's path is emptied (§4.2) """
    store = _store(core)
    if store is not None:
        store.reset(ch_id)


def onward_kind(core, prev: str, call: str, port_id: int) -> str:
    """ §3.3 (the kind; proven is always False for an onward connect): netrom when the reached name is a known
    NET/ROM node and prev is a neighbour of ours; node_ax25 when the MH of the port heard call over prev; else
    uncertain. Reads only, never raises """
    name, prev = norm_name(call), norm_name(prev)
    try:
        get = getattr(core, 'get_routing_engine', None)
        engine = get() if callable(get) else None
        db = getattr(engine, 'db', None)
        if db is not None and name:
            nodes = getattr(db, 'nodes', {}) or {}
            known = name in nodes or any(str(getattr(n, 'alias', '') or '').upper() == name
                                         for n in list(nodes.values()))
            if known and any(norm_call(getattr(p, 'call', '')) == prev for p in list(getattr(db, 'peers', ()))):
                return 'netrom'
        get_mh = getattr(core, 'get_mh', None)
        mh = get_mh() if callable(get_mh) else None
        ent = mh.get_sort_mh_entry(flag_str='last', reverse=False).get(name) if mh is not None else None
        if ent is not None and int(getattr(ent, 'port_id', -2)) == int(port_id):
            stats = getattr(ent, 'path_stats', None) or {}
            if any(prev in [norm_call(x) for x in str(k).split(',')] for k in stats if k):
                return 'node_ax25'
    except Exception:       # noqa: BLE001  a source that cannot answer: the onward connect stays uncertain
        logger.debug('netgraph: onward kind not found', exc_info=True)
    return 'uncertain'


# ---- the core: start and autosave -------------------------------------------------------------------------------
def start_store(core, cfg=None) -> LiveEdges:
    """ the store of this start: the stored area, then the takeover of gui_pacman / netplan once (§4.5) """
    if cfg is None:
        from cfg.popt_config import POPT_CFG as cfg
    store = LiveEdges()
    try:
        store.load(cfg.get_net_live_edges())
        if not store.migrated:
            store.migrate(cfg.get_pacman_data(), cfg.get_netplan_data(), lambda port: _home(cfg, port))
            save_store(core, store, cfg)
    except Exception:       # noqa: BLE001  without the stored edges the core runs on, the list starts empty
        logger.exception('netgraph: live edges not loaded')
    if store.refused:
        logger.info(f'netgraph: {store.refused} stored or taken over live edge entries refused')
    return store


def _home(cfg, port_id) -> str:
    """ 'HOME' of the old data: the own call of the port when it is unique, else the main call """
    try:
        calls = [norm_call(c) for c in (cfg.get_stationCalls_fm_port(port_id) if port_id >= 0 else []) or ()]
        calls = sorted(set(c for c in calls if c))
        if len(calls) == 1:
            return calls[0]
        main = [norm_call(c) for c in cfg.get_stat_CFG_keys() or ()]
        return next((c for c in main if c), '')
    except Exception:       # noqa: BLE001  no own call: the HOME edges are refused (counted)
        return ''


def save_store(core, store=None, cfg=None):
    """ the autosave: the area only when the list changed (no write per event) """
    store = _store(core) if store is None else store
    if store is None or not store.dirty:
        return
    if cfg is None:
        from cfg.popt_config import POPT_CFG as cfg
    cfg.set_net_live_edges(store.dump())
