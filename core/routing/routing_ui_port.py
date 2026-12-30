"""
S2 facade of the routing (core/ui_port/REGISTRIEREN.md): what the status view of the side frame shows (GUI-294 Q10,
routing.status), the router icon (GUI-177, routing.health), and the routing window (NETROM-121 stage 1: its
snapshot, its port choice, its actions and the admin setters).

The handler runs in the core thread: it only reads the snapshot the routing worker already published (no lock, no
building) and asks for the parts of the next one; the first call after a pause therefore answers None until the
worker published them (at most 1 s, like the local GUI).
"""
import threading
import time

from cfg.logger_config import logger
from core.ui_port.commands import command
from core.ui_port.jobs import JobFailed
from core.ui_port.queries import query, snapshot

PARTS = ('status', 'peers', 'circuits', 'ip', 'traffic')
_DEPTH = 12


def _plain(value, depth=0):
    """ the published snapshot as plain data: sets/tuples -> lists, other objects -> str """
    if depth > _DEPTH:
        return None
    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    if isinstance(value, dict):
        return {(k if isinstance(k, (str, int)) and not isinstance(k, bool) else str(k)): _plain(v, depth + 1)
                for k, v in value.items()}
    if isinstance(value, (set, frozenset)):
        return [_plain(v, depth + 1) for v in sorted(value, key=str)]
    if isinstance(value, (list, tuple)):
        return [_plain(v, depth + 1) for v in value]
    if isinstance(value, (bytes, bytearray)):
        return value.hex()
    return str(value)


@query('routing.status', role='operator', local_only=True, any_thread=True)
def _routing_status(core):
    """ routing status for the side frame: {status, peers, circuits, ip, traffic, parts} of the last published
    snapshot, None without a routing engine or before the worker published these parts """
    engine = core.get_routing_engine()
    if engine is None:
        return None
    engine.want_snapshot(*PARTS)
    snap = engine.latest_snapshot()
    if not snap or not {'status', 'peers'} <= set(snap.get('parts', ())):
        snap = _status_now(engine)          # P176: the first ask answers too (before, None until the worker's round)
    if not snap:
        return None
    return _operator_view(_plain({key: snap[key] for key in PARTS + ('parts',) if key in snap}))


STATUS_LOCK_WAIT_S = 0.2    # P176: the first routing.status builds its small parts itself, waiting this long at most


def _status_now(engine):
    """ PARTS built now when the worker did not publish them yet (P176 comparison: locally the first then/async
    ask was None, over the net - a round later - the dict). Only if db.lock is free within STATUS_LOCK_WAIT_S
    (any thread may ask: never wait a worker round); else None as before """
    build, lock = getattr(engine, 'build_snapshot', None), getattr(getattr(engine, 'db', None), 'lock', None)
    if not callable(build) or lock is None or not lock.acquire(timeout=STATUS_LOCK_WAIT_S):
        return None
    try:
        return build(PARTS)         # db.lock is an RLock: build_snapshot takes it again inside
    except Exception as ex:         # noqa: BLE001 - a broken copy: no status this time, as without the parts
        logger.warning(f'Routing: status built for the first ask failed: {ex!r}')
        return None
    finally:
        lock.release()


# ---- addresses stay below admin (SECURITY>KOORDINATION-269 M1) ------------------------------------------------
PEER_ADDR_KEYS = ('axip',)              # (host, port) of an AXIP link: only routing.link_addresses (admin)
PEER_TEXT_KEYS = ('info', 'last_error')  # free texts of a link row: addresses in them are masked
ADDR_MASK = '…'


def _mask_text(text: str) -> str:
    """ IPv4/IPv6 addresses and host names in a free text replaced by ADDR_MASK (leak scanner patterns) """
    from core.ui_port import leaks
    for pattern in (leaks.IPV4, leaks.IPV6, leaks.HOSTNAME):
        text = pattern.sub(ADDR_MASK, text)
    return text


def _operator_view(snap):
    """ a plain snapshot for the operator role: the link rows without their AXIP address (tunnel says whether
    one is configured), addresses in their free texts masked """
    if not isinstance(snap, dict) or not isinstance(snap.get('peers'), list):
        return snap
    rows = []
    for row in snap['peers']:
        if isinstance(row, dict):
            row = dict(row)
            addr = row.pop('axip', None)
            row['tunnel'] = bool(addr and addr[0])
            for key in PEER_TEXT_KEYS:
                if isinstance(row.get(key), str):
                    row[key] = _mask_text(row[key])
        rows.append(row)
    return dict(snap, peers=rows)


def _count(value):
    return value if isinstance(value, int) and not isinstance(value, bool) else None


HEALTH_REFRESH_S = 1.0      # routing.health_state: built again after this long (the icon, as fast as the old tick)


@snapshot('routing.health_state', role='operator', local_only=True, refresh_s=HEALTH_REFRESH_S)
def _routing_health_state(core):
    """ S3.4b: routing.health as a snapshot - the main window's tasker reads it only when it changed, not as a job
    each second (over a network a round trip each) """
    return _routing_health(core)


@query('routing.health', role='operator', local_only=True, any_thread=True)
def _routing_health(core):
    """ state of the router icon (GUI-177): {enabled, level off|ok|warn, links_up, links_total, problem, present}
    (present: this PoPT has a routing engine at all, the routing window says so).
    Reads only the published status part; before it is published (or from an older engine without the fields)
    ok without counts, never a guessed warning (a core without routing at all: off, the snapshot builds) """
    get_engine = getattr(core, 'get_routing_engine', None)
    engine = get_engine() if callable(get_engine) else None
    out = {'enabled': False, 'level': 'off', 'links_up': None, 'links_total': None, 'problem': None,
           'present': engine is not None}
    if engine is None or not getattr(engine, 'enabled', False):
        return out
    out.update(enabled=True, level='ok')
    engine.want_snapshot('status')
    snap = engine.latest_snapshot()
    status = snap.get('status') if isinstance(snap, dict) else None
    if not isinstance(status, dict):
        return out
    out['links_up'], out['links_total'] = _count(status.get('links_up')), _count(status.get('links_total'))
    if status.get('problem'):
        out.update(problem=str(status['problem']), level='warn')
    return out



# ================================================================ routing window (NETROM-121 stage 1)
def _engine(core):
    engine = core.get_routing_engine()
    if engine is None:
        raise JobFailed('NET/ROM routing is not available')
    return engine


def _admin(core):
    admin = getattr(_engine(core), 'admin', None)
    if admin is None:
        raise JobFailed('NET/ROM routing is not available')
    return admin


def _call(value, what='call') -> str:
    """ a call of user input (call_ok), normalised like the routing does (no -0) """
    from cli.cli_call_ok import call_ok
    call = str(value or '').strip().upper()
    if call.endswith('-0'):
        call = call[:-2]
    if not call_ok(call):
        raise ValueError(f'{what}: no valid call')
    return call


def _port(value) -> int:
    if not isinstance(value, int) or isinstance(value, bool) or not 0 <= value <= 255:
        raise ValueError('port_id: 0..255')
    return value


def _limited(values, limits: dict, switches: dict, what: str) -> dict:
    """ the setter values by range: limits {key: (default, low, high)} ints, switches {key: default} bools """
    out = {}
    for key, value in values.items():
        if key in limits:
            _default, low, high = limits[key]
            if not isinstance(value, int) or isinstance(value, bool) or not low <= value <= high:
                raise ValueError(f'{what}.{key}: {low}..{high}')
        elif key in switches:
            if not isinstance(value, bool):
                raise ValueError(f'{what}.{key}: true or false')
        else:
            raise ValueError(f'{what}: unknown key {key!r}')
        out[key] = value
    return out


def _calls(value, what, most=64) -> list:
    if not isinstance(value, list) or len(value) > most:
        raise ValueError(f'{what}: list of at most {most} calls')
    return [_call(v, what) for v in value]


def _admin_run(fnc, *args, **kwargs):
    """ an admin setter; its expected refusals (AdminError) reach the sysop as job_done.error """
    from core.routing.admin import AdminError
    try:
        return fnc(*args, **kwargs)
    except AdminError as ex:
        raise JobFailed(str(ex) or type(ex).__name__)


class _Pace:
    """ at most `burst` requests per `window` s, and per target one every `gap` s (no constant fire on the net) """

    def __init__(self, gap: float, burst: int, window: float):
        self.gap, self.burst, self.window = gap, burst, window
        self._lock = threading.Lock()
        self._last = {}
        self._times = []

    def take(self, target: str, now=None) -> bool:
        now = time.monotonic() if now is None else now
        with self._lock:
            self._times = [t for t in self._times if now - t < self.window]
            if len(self._times) >= self.burst or now - self._last.get(target, -1e9) < self.gap:
                return False
            self._times.append(now)
            self._last = {k: t for k, t in self._last.items() if now - t < self.gap}
            self._last[target] = now
            return True


TRACE_PACE = _Pace(gap=10.0, burst=10, window=60.0)       # NRR: a frame through the whole net
PING_PACE = _Pace(gap=5.0, burst=10, window=60.0)
PACE_TEXT = 'too many requests, try again in a few seconds'


@query('routing.snapshot', role='operator', args={'parts': list}, local_only=True, any_thread=True, with_client=True)
def _routing_snapshot(core, parts, client=None):
    """ the routing window's data: the asked parts of the last published snapshot as plain data, plus parts and
    time; None without a routing engine or before the worker published them (ask again in the next round).
    PRIO 131: for a client from the net (a remote admin) the node rows are slim so the answer fits into one wire
    message (_net_form); routing.node_routes gives one node's full routes. client None: a direct call (tests) """
    from core.routing.engine import SNAP_PARTS
    if len(parts) > len(SNAP_PARTS) or any(p not in SNAP_PARTS for p in parts):
        raise ValueError(f'parts: some of {", ".join(SNAP_PARTS)}')
    engine = core.get_routing_engine()
    if engine is None:
        return None
    engine.want_snapshot(*parts)
    snap = engine.latest_snapshot()
    if not snap or not set(parts) <= set(snap.get('parts', ())):
        return None
    keys = {PART_KEYS.get(part, part) for part in parts} | {'time'}
    out = _plain({key: value for key, value in snap.items() if key in keys})
    out['parts'] = sorted(set(parts))
    out = _operator_view(out)
    return _net_form(out) if _from_net(core, client) else out


# ---------------------------------------------------------------- PRIO 131: the snapshot for the wire
NET_ROUTES_MAX = 3          # routes per node to a net client: the best one and two alternatives
NET_BUDGET = 0.85           # share of RESULT_MAX_BYTES the slim answer may use (redaction, the wire frame)


def _from_net(core, client) -> bool:
    """ the asking client is not in this process; an id the registry does not know counts as net (fail-closed) """
    if client is None:
        return False
    from core.ui_port.clients import registry
    rec = registry(core).get(client)
    return getattr(rec, 'origin', 'net') != 'local'


def _wire_size(value) -> int:
    from core.ui_port import wire
    return len(wire.dumps(value).encode('utf-8'))


def _slim_nodes(nodes, routes_max):
    """ node rows with at most routes_max routes, the best first; num_routes says how many there are, routes_cut
    whether some were left out """
    out = []
    for node in nodes:
        routes = node.get('routes') or [] if isinstance(node, dict) else None
        if not isinstance(routes, list):
            out.append(node)
            continue
        best = node.get('best_peer')
        ordered = [r for r in routes if isinstance(r, dict) and r.get('peer') == best][:1]
        ordered += [r for r in routes if not (ordered and r is ordered[0])]
        kept = ordered[:routes_max]
        out.append(dict(node, routes=kept, num_routes=len(routes), routes_cut=len(kept) < len(routes)))
    return out


def _cut_rows(rows, budget: int, row_sizes=None) -> list:
    """ the first rows of the list whose wire form fits into budget bytes (row_sizes: their sizes, if known) """
    kept = []
    for i, row in enumerate(rows):
        budget -= (row_sizes[i] if row_sizes is not None else _wire_size(row)) + 1
        if budget < 0:
            break
        kept.append(row)
    return kept


def _net_form(out):
    """ PRIO 131 (live: ~150 NET/ROM nodes with ~10 routes each, 263 KB - over the wire bound, the remote window
    stayed empty; user: tested up to x50, 7500 nodes and 1100 links): fits into NET_BUDGET of RESULT_MAX_BYTES.
    Steps: at most NET_ROUTES_MAX routes per node, then one, then none; the link rows at most half of the budget
    (up links first, peers_total); the node rows the rest (reachable and fast first, nodes_total); any other part
    over an eighth of the budget shortened (_shrink: its lists, never its settings and numbers - lists_cut names
    them; KOORDINATION>GUI-321, user find R83: an emptied 'check' showed the factory values in the remote GUI and
    an apply wrote them); emptied only if that cannot fit (parts_cut). Only left out, never changed. Each row is
    measured once per step (a big table: 7500 rows, not the whole answer again and again) """
    from core.ui_port.queries import RESULT_MAX_BYTES
    budget = int(RESULT_MAX_BYTES * NET_BUDGET)
    out = dict(out)
    nodes = out.pop('nodes', None)
    cut, shortened, totals = [], {}, {}
    for key, value in list(out.items()):
        if key != 'peers' and isinstance(value, (dict, list)) and _wire_size(value) > budget // 8:
            lists = {}
            value = _shrink(value, budget // 8, key, lists)
            if _wire_size(value) > budget // 8:
                value = type(value)()
                cut.append(key)
            elif lists:
                shortened[key] = sorted(lists)
                totals.update({path: n for path, n in lists.items() if n is not None})
            out[key] = value
    if cut:
        out['parts_cut'] = sorted(cut)
    if shortened:
        out['lists_cut'] = shortened
    if totals:      # GCV-1: rows before the cut ('check.pairs': 240) - the window says '50 of 240', not '50/50'
        out['lists_total'] = totals
    peers = out.get('peers')
    if isinstance(peers, list) and _wire_size(peers) > budget // 2:
        ordered = sorted(peers, key=lambda p: not (isinstance(p, dict) and p.get('link_state') == 'up'))
        out['peers'], out['peers_total'] = _cut_rows(ordered, budget // 2), len(peers)
    if not isinstance(nodes, list):
        if nodes is not None:
            out['nodes'] = nodes
        return out
    rest = budget - _wire_size(dict(out, nodes=[], nodes_total=len(nodes)))
    bare = _slim_nodes(nodes, 0)
    bare_sizes = [_wire_size(n) + 1 for n in bare]
    if sum(bare_sizes) <= rest:
        for routes_max in (NET_ROUTES_MAX, 1):
            slim = _slim_nodes(nodes, routes_max)
            if _wire_size(slim) <= rest:
                return dict(out, nodes=slim)
        return dict(out, nodes=bare)
    order = sorted(range(len(bare)), key=lambda i: (not _best_q(bare[i]), _best_q(bare[i])))
    kept = _cut_rows([bare[i] for i in order], rest, [bare_sizes[i] - 1 for i in order])
    kept.sort(key=lambda n: (n.get('alias') or n.get('call') or '').upper() if isinstance(n, dict) else '')
    return dict(out, nodes=kept, nodes_total=len(nodes))


TAIL_LISTS = ('events', 'locklog', 'changes', 'history', 'log', 'rows_log')    # newest last: the tail stays
SHRINK_STEPS = 64           # _shrink: at most this many halvings of one part


def _shrinkable(value) -> bool:
    if isinstance(value, list):
        return bool(value)
    return isinstance(value, dict) and any(_shrinkable(v) for v in value.values())


def _shrink(value, budget: int, path: str, lists: dict):
    """ a part (dict or list) within budget bytes by shortening its lists only: the biggest member first, in a
    list of rows first the time lists inside the rows (events), then the rows themselves (the first ones stay;
    TAIL_LISTS keep their newest). Settings, counters and texts stay as they are. lists: path shortened -> rows it
    had (None for the time lists inside rows) """
    if _wire_size(value) <= budget:
        return value
    if isinstance(value, list):
        return _shrink_list(value, budget, path, lists, tail=path.rsplit('.', 1)[-1] in TAIL_LISTS)
    if not isinstance(value, dict):
        return value
    out = dict(value)
    for _ in range(SHRINK_STEPS):
        size = _wire_size(out)
        if size <= budget:
            break
        members = [(_wire_size(v), k) for k, v in out.items() if _shrinkable(v)]
        if not members:
            break
        member_size, key = max(members)
        target = max(0, member_size - (size - budget))
        sub = f'{path}.{key}'
        if isinstance(out[key], dict):
            new = _shrink(out[key], target, sub, lists)
            if _wire_size(new) >= member_size:          # nothing left to shorten in it: a list must go
                new = {k: (type(v)() if isinstance(v, list) else v) for k, v in out[key].items()}
                lists.setdefault(sub, None)
            out[key] = new
        else:
            out[key] = _shrink_list(out[key], target, sub, lists, tail=key in TAIL_LISTS)
    return out


def _shrink_list(rows, budget: int, path: str, lists: dict, tail: bool = False) -> list:
    """ one step: the time lists inside the rows halved (if any is longer than one), else the rows cut to the
    budget - at least halved, so every step gets smaller """
    inner = {k for row in rows if isinstance(row, dict) for k, v in row.items()
             if k in TAIL_LISTS and isinstance(v, list) and len(v) > 1}
    if inner:
        for k in inner:
            lists.setdefault(f'{path}.{k}', None)
        return [dict(row, **{k: row[k][-max(1, len(row[k]) // 2):] for k in inner
                             if isinstance(row.get(k), list) and row[k]}) if isinstance(row, dict) else row
                for row in rows]
    lists.setdefault(path, len(rows))       # the first cut sees all rows
    ordered = rows[::-1] if tail else rows
    kept = _cut_rows(ordered, budget)
    if len(kept) >= len(rows):
        kept = ordered[:len(rows) // 2]
    return kept[::-1] if tail else kept


def _best_q(node) -> int:
    q = node.get('best_quality') if isinstance(node, dict) else 0
    return q if isinstance(q, int) and not isinstance(q, bool) else 0


@query('routing.node_routes', role='operator', args={'call': str}, local_only=True)
def _node_routes(core, call):
    """ PRIO 131: all routes of one node from the last published snapshot (the slim rows of a net client carry
    only some): {call, routes}; None without an engine, before the nodes were published or for an unknown call """
    engine = core.get_routing_engine()
    if engine is None:
        return None
    engine.want_snapshot('nodes')
    snap = engine.latest_snapshot()
    if not snap or 'nodes' not in snap.get('parts', ()):
        return None
    call = str(call).strip().upper()[:12]
    node = next((n for n in snap.get('nodes', ()) if n.get('call') == call), None)
    if node is None:
        return None
    routes = _plain(node.get('routes') or [])
    from core.ui_port.queries import RESULT_MAX_BYTES
    kept = _cut_rows(routes, int(RESULT_MAX_BYTES * NET_BUDGET) - 200)    # one node is the page; bounded all the same
    out = {'call': call, 'routes': kept}
    if len(kept) < len(routes):
        out['routes_total'] = len(routes)
    return out


# snapshot part -> its keys in the snapshot (most parts are one key of the same name)
PART_KEYS = {'heard': 'heard_nodes'}


@query('routing.link_addresses', role='admin', local_only=True, any_thread=True, with_client=True)
def _link_addresses(core, client=None):
    """ the AXIP addresses and full texts of the link rows (admin): {'CALL|port_id': {host, port, info,
    last_error}}; {} before the peers are published. KOORDINATION R83 point 6: plain locally and for a remote admin
    on TLS / loopback; else 'host' '***' (the answer's redaction, an address key) and the addresses in the free
    texts info / last_error masked here (the redaction looks at keys only) """
    engine = core.get_routing_engine()
    if engine is None:
        return {}
    engine.want_snapshot('peers')
    snap = engine.latest_snapshot() or {}
    out = {}
    for row in snap.get('peers', []) or []:
        addr = tuple(row.get('axip') or ('', 0))
        out[f"{row.get('call')}|{row.get('port_id')}"] = dict(
            host=str(addr[0] or ''), port=int(addr[1] or 0) if len(addr) > 1 else 0,
            info=str(row.get('info') or ''), last_error=str(row.get('last_error') or ''))
    if client is not None:
        from core.security.net_mask import is_remote, plain_ok
        if is_remote(core, client) and not plain_ok(core, client):
            for rec in out.values():
                for key in PEER_TEXT_KEYS:
                    rec[key] = _mask_text(rec[key])
    return out


@query('routing.ports', role='operator', local_only=True)
def _routing_ports(core):
    """ ports that can carry routing (links, autorouting, IP): {port_id: [name, type]}, virtual ports left out;
    {} without a routing engine """
    engine = core.get_routing_engine()
    admin = getattr(engine, 'admin', None) if engine is not None else None
    if admin is None:
        return {}
    return {int(k): [str(v[0]), str(v[1])] for k, v in admin.port_choices().items()}


@query('routing.stations', role='operator', local_only=True)
def _routing_stations(core):
    """ the own calls an L4 connect may start from (PRIO 165: stations, port calls, node and BBS sysop call;
    the same list routing.l4_connect checks); [] without a routing engine """
    return list(_l4_calls(core)['calls'])


@query('routing.l4_calls', role='operator', local_only=True)
def _routing_l4_calls(core):
    """ PRIO 165: {'calls': [...], 'node': node call, 'sysop': BBS sysop call} - the choice of the own call of an
    L4 connect and which of them are the node and the sysop call (the menu's default) """
    return _l4_calls(core)


def _l4_calls(core) -> dict:
    engine = core.get_routing_engine()
    admin = getattr(engine, 'admin', None) if engine is not None else None
    if admin is None:
        return {'calls': [], 'node': '', 'sysop': ''}
    return admin.l4_own_calls()


# ---- simple actions (the routing worker does them in its next round) -----------------------------------------
def _post(core, action, arg1, arg2):
    _engine(core).post('gui', action, arg1, arg2)


@command('routing.measure', role='operator', key='call', local_only=True, args={'call': str, 'port_id': int})
def _measure(core, call, port_id):
    """ measure the link to a neighbour now (an up NET/ROM link), or connect it again when it is down """
    _post(core, 'measure', _call(call), _port(port_id))


# node links and L4 circuits concern the whole net, not one operator's session: admin only (KOORDINATION F3, R72)
@command('routing.disconnect', role='admin', key='call', local_only=True, args={'call': str, 'port_id': int})
def _disconnect(core, call, port_id):
    """ disconnect the link to a neighbour """
    _post(core, 'disconnect', _call(call), _port(port_id))


@command('routing.circuit_disc', role='admin', key='circuit', local_only=True, args={'circuit': int})
def _circuit_disc(core, circuit):
    """ disconnect an L4 circuit (its index in the snapshot's circuits) """
    if isinstance(circuit, bool) or not 0 <= circuit < 4096:
        raise ValueError('circuit: 0..4095')
    _post(core, 'l4_disc', circuit, 0)


@command('routing.axip_unlock', role='admin', key='call', local_only=True,
         args={'call': str, 'port_id': (int, None)})
def _axip_unlock(core, call, port_id):
    """ release an AXIP address lock by hand (a call of the lock; port_id None: on every port) """
    _post(core, 'axip_unlock', _call(call), None if port_id is None else _port(port_id))


# ---- requests to the net (paced) -----------------------------------------------------------------------------
@command('routing.trace', role='operator', slow=True, result=True, key='dest', local_only=True,
         args={'dest': str, 'via': (str, '')})
def _trace(core, dest, via):
    """ NET/ROM route trace (NRR) to dest, via: first hop over this neighbour; [request id, error text] """
    dest = _call(dest, 'dest')
    via = _call(via, 'via') if via else ''
    if not TRACE_PACE.take(dest):
        raise JobFailed(PACE_TEXT)
    uid, err = _engine(core).route_trace(dest, 'GUI', via)
    return [int(uid or 0), str(err or '')]


@command('routing.ip_ping', role='operator', slow=True, result=True, key='target', local_only=True,
         args={'target': str})
def _ip_ping(core, target):
    """ IP ping (TNN PING) to an address a.b.c.d; the request token, 0 without a route """
    from core.routing.ip.ip_codec import ip2int
    try:
        number = ip2int(str(target).strip())
    except (ValueError, TypeError):
        raise ValueError('target: an IPv4 address')
    if not PING_PACE.take(str(number)):
        raise JobFailed(PACE_TEXT)
    token = _engine(core).ip_ping(number, 'GUI')
    if token is None:
        raise JobFailed('NET/ROM routing busy, try again')
    return int(token)


@command('routing.l4_connect', role='operator', slow=True, result=True, key='dest', local_only=True,
         args={'own_call': str, 'dest': str}, with_client=True)
def _l4_connect(core, client, own_call, dest):
    """ open a NET/ROM L4 circuit (or a plain connect behind it) from an own station call to dest (node call or
    alias); [channel, text] - the window switches to the channel. Only the GUI role admin lets it send a stored
    SYS password (KOORDINATION R71, SECURITY>CORE-84) """
    from core.auto_login_gate import blocked
    from core.ui_port.conn_port import _client_role
    engine = _engine(core)
    own = str(own_call or '').strip().upper()
    if own not in set(engine.admin.l4_own_calls()['calls']):        # PRIO 165: fail-closed, same list as the menu
        raise ValueError('own_call: not an own call of this PoPT')
    dest = str(dest or '').strip().upper()
    if not dest or len(dest) > 9 or not dest.replace('-', '').isalnum() or not dest.isascii():
        raise ValueError('dest: node call or alias')
    admin = _client_role(core, client) == 'admin'
    if admin:
        session, msg = engine.l4_connect(own, dest)
    else:
        from core.ui_port.commands import owner_key
        owner = owner_key(core, client)
        with blocked(owner):
            session, msg = engine.l4_connect(own, dest)
        if session is not None:
            from core.auto_login_gate import mark
            mark(session, owner)           # its CLI may come later (cliMain._auto_login_allowed reads it)
    if session is None:
        raise JobFailed(str(msg or 'no connection'))
    ch = getattr(session, 'ch_index', None)
    return [ch if isinstance(ch, int) and not isinstance(ch, bool) else None, str(msg or '')]


# ---- admin setters (stored in the config and applied) ---------------------------------------------------------
@command('routing.check_set', role='admin', slow=True, result=True, key='', local_only=True,
         args={'values': dict})
def _check_set(core, values):
    """ switches and limits of the route check (config CHECK_LIMITS / CHECK_SWITCHES, links: calls); the stored
    check settings """
    from core.routing.config import CHECK_LIMITS, CHECK_SWITCHES
    values = dict(values)
    links = values.pop('links', None)
    clean = _limited(values, CHECK_LIMITS, CHECK_SWITCHES, 'check')
    if links is not None:
        clean['links'] = _calls(links, 'check.links', most=256)
    return _plain(_admin_run(_admin(core).check_set, **clean))


@command('routing.flap_damp_set', role='admin', slow=True, result=True, key='', local_only=True,
         args={'values': dict})
def _flap_damp_set(core, values):
    """ flap damping (config FLAP_DAMP_LIMITS / FLAP_DAMP_SWITCHES); the stored settings """
    from core.routing.config import FLAP_DAMP_LIMITS, FLAP_DAMP_SWITCHES
    clean = _limited(dict(values), FLAP_DAMP_LIMITS, FLAP_DAMP_SWITCHES, 'flap')
    return _plain(_admin_run(_admin(core).flap_damp_set, **clean))


@command('routing.debug_set', role='admin', slow=True, result=True, key='', local_only=True,
         args={'values': dict})
def _debug_set(core, values):
    """ routing debug log (categories, frames, frame_calls, anonymize, log_mb, log_files, status_min); the stored
    settings """
    from core.routing.debug_log import CATEGORIES, DEBUG_LIMITS, DEBUG_SWITCHES
    values = dict(values)
    cats = values.pop('categories', None)
    calls = values.pop('frame_calls', None)
    clean = _limited(values, DEBUG_LIMITS, DEBUG_SWITCHES, 'debug')
    if cats is not None:
        if not isinstance(cats, list) or any(c not in CATEGORIES for c in cats):
            raise ValueError(f'debug.categories: some of {", ".join(CATEGORIES)}')
        clean['categories'] = list(cats)
    if calls is not None:
        clean['frame_calls'] = _calls(calls, 'debug.frame_calls')
    return _plain(_admin_run(_admin(core).debug_set, **clean))


@command('routing.check_block', role='admin', slow=True, result=True, key='dest', local_only=True,
         args={'dest': str, 'nbr': str, 'blocked': bool})
def _check_block(core, dest, nbr, blocked):
    """ lock (blocked true) or release the way dest via the neighbour nbr by hand; true if it changed """
    dest, nbr = _call(dest, 'dest'), _call(nbr, 'nbr')
    if dest == nbr:
        raise ValueError('dest and nbr are the same')
    return bool(_admin_run(_admin(core).check_block, dest, nbr, blocked))


@command('routing.link_set', role='admin', slow=True, result=True, key='call', local_only=True,
         args={'call': str, 'port_id': (int, None), 'values': dict})
def _link_set(core, call, port_id, values):
    """ switch a link on / off (enabled) or its constatus; the number of changed links """
    clean = _limited(dict(values), {}, {'enabled': True, 'constatus': True}, 'link')
    return int(_admin_run(_admin(core).link_set, _call(call), None if port_id is None else _port(port_id),
                          **clean))


LINK_KEYS = ('call', 'alias', 'typ', 'port_id', 'digis', 'hidden', 'enabled', 'axip_ip', 'axip_port', 'info',
             'constatus', 'no_export_via', 'no_transit_with', 'export_self_only', 'transit_self_only',
             'rx_gate', 'rx_timeout_min', 'bcast_nodes')


@command('routing.link_put', role='admin', slow=True, result=True, key='', local_only=True,
         args={'link': dict, 'orig': (list, None)})
def _link_put(core, link, orig):
    """ store one complete link (the link dialog); orig [call, port_id] is replaced when the dialog changed call or
    port; the text for the sysop """
    from core.routing.config import LINK_TYPES
    unknown = set(link) - set(LINK_KEYS)
    if unknown:
        raise ValueError(f'link: unknown keys {sorted(unknown)}')
    for key in LINK_BOOLS:                  # never a silent conversion ('no' must not mean on, SOLL S2)
        if key in link and not isinstance(link[key], bool):
            raise ValueError(f'link.{key}: true or false')
    if 'typ' in link and link['typ'] not in LINK_TYPES:
        raise ValueError(f'link.typ: one of {", ".join(LINK_TYPES)}')
    alias = link.get('alias', '')
    if not isinstance(alias, str) or len(alias) > 7 or not alias.isascii() \
            or any(not (ch.isalnum() or ch in '#-_') for ch in alias):
        raise ValueError('link.alias: up to 6 letters, digits, - or _ (a leading # hides it)')
    if 'axip_port' in link and (not isinstance(link['axip_port'], int) or isinstance(link['axip_port'], bool)
                                or not 0 <= link['axip_port'] <= 65535):
        raise ValueError('link.axip_port: 0..65535')
    if 'axip_ip' in link:
        _axip_host(link['axip_ip'])
    from core.routing.config import RX_GATE_MODES, RX_TIMEOUT_RANGE
    if 'rx_gate' in link and link['rx_gate'] not in RX_GATE_MODES:
        raise ValueError("link.rx_gate: '', 'ui' or 'any'")
    low, high = RX_TIMEOUT_RANGE
    if 'rx_timeout_min' in link and (not isinstance(link['rx_timeout_min'], int)
                                     or isinstance(link['rx_timeout_min'], bool)
                                     or not low <= link['rx_timeout_min'] <= high):
        raise ValueError(f'link.rx_timeout_min: {low}..{high}')
    clean = dict(link, call=_call(link.get('call'), 'link.call'), port_id=_port(link.get('port_id')))
    for key in ('digis', 'no_export_via', 'no_transit_with'):
        if key in clean:
            clean[key] = _calls(clean[key], f'link.{key}', most=8 if key == 'digis' else 64)
    if 'info' in clean and (not isinstance(clean['info'], str) or len(clean['info']) > 200):
        raise ValueError('link.info: text of at most 200 characters')
    if orig is not None:
        if len(orig) != 2:
            raise ValueError('orig: [call, port_id]')
        orig = (_call(orig[0], 'orig'), _port(orig[1]))
    return str(_admin_run(_admin(core).link_put, clean, orig))


LINK_BOOLS = ('hidden', 'enabled', 'constatus', 'export_self_only', 'transit_self_only', 'bcast_nodes')
HOST_MAX = 253


def _axip_host(value):
    """ AXIP host of a link (SOLL S1): '' (from MH / UserDB), an IPv4/IPv6 address or a host name; no blanks or
    control characters, at most HOST_MAX characters """
    import ipaddress
    import re
    if not isinstance(value, str) or len(value) > HOST_MAX or not value.isascii():
        raise ValueError(f'link.axip_ip: address or host name of at most {HOST_MAX} characters')
    if value == '':
        return
    try:
        ipaddress.ip_address(value)
        return
    except ValueError:
        pass                    # no address: checked as a host name below
    label = r'(?!-)[A-Za-z0-9-]{1,63}(?<!-)'
    if not re.fullmatch(rf'{label}(\.{label})*\.?', value):
        raise ValueError('link.axip_ip: no valid address or host name')


@command('routing.link_delete', role='admin', slow=True, result=True, key='call', local_only=True,
         args={'call': str, 'port_id': int})
def _link_delete(core, call, port_id):
    """ remove a link; true if there was one """
    return bool(_admin_run(_admin(core).link_delete, _port(port_id), _call(call)))


@command('routing.peer_l4para', role='admin', slow=True, key='call', local_only=True,
         args={'call': str, 'port_id': int, 'quality': (int, None), 'constatus': (int, None)})
def _peer_l4para(core, call, port_id, quality, constatus):
    """ ROUTES <call> QUAL= / CONSTATUS= of a neighbour: applied at once and stored """
    from core.routing.config import ROUTE_QUALITY_RANGE
    low, high = ROUTE_QUALITY_RANGE
    if quality is not None and not low <= quality <= high:
        raise ValueError(f'quality: {low}..{high}')
    if constatus not in (None, 0, 1):
        raise ValueError('constatus: 0 or 1')
    _admin_run(_admin(core).peer_l4para, _call(call), _port(port_id), quality=quality, constatus=constatus)


@command('routing.config_apply', role='admin', slow=True, result=True, key='', local_only=True,
         args={'draft': dict, 'base': (dict, None)})
def _config_apply(core, draft, base):
    """ store and apply the whole routing config of the editor (base: the config it started from, changes made
    meanwhile elsewhere are named in overwritten); {ok, cfg, warnings, overwritten} or {ok false, problems} """
    from core.routing.admin import AdminValidationError
    admin = _admin(core)
    try:
        result = admin.apply_config_checked(draft, base)
    except AdminValidationError as ex:
        return dict(ok=False, problems=[_problem(p) for p in getattr(ex, 'problems', None) or []])
    except Exception as ex:     # noqa: BLE001 - AdminError and a failed save: the text for the sysop
        from core.routing.admin import AdminError
        if isinstance(ex, AdminError):
            raise JobFailed(str(ex) or type(ex).__name__)
        raise
    return _plain(dict(result, ok=True, warnings=[_problem(p) for p in result.get('warnings', [])]))


def _problem(p) -> dict:
    return dict(level=str(getattr(p, 'level', '')), where=str(getattr(p, 'where', '')),
                key=str(getattr(p, 'key', '')), args=_plain(dict(getattr(p, 'args', {}) or {})))



# ================================================================ routing window stage 2 (NETROM-121)
FRAMES_MAX = 500            # frames of the monitor trace per read


@query('routing.frames', role='operator', args={'since': (int, 0)}, local_only=True)
def _routing_frames(core, since):
    """ the routing frame monitor as a stream: {seq, entries, dropped, more}; entry {seq, time, dir, call, port,
    raw (hex of the frame)}, at most FRAMES_MAX after since (seq); dropped: frames after since that the ring no longer
    holds. Reading it switches nothing on (the engine traces anyway while the routing runs) """
    engine = core.get_routing_engine()
    if engine is None:
        return {'seq': since, 'entries': [], 'dropped': False, 'more': False}
    items = engine.get_trace(since)
    more = len(items) > FRAMES_MAX
    items = items[:FRAMES_MAX]
    dropped = bool(items) and since > 0 and items[0][0] > since + 1
    entries = [dict(seq=int(seq), time=float(ts), dir=str(direction), call=str(call), port=port,
                    raw=bytes(frame).hex()) for seq, ts, direction, call, port, frame in items]
    return {'seq': entries[-1]['seq'] if entries else since, 'entries': entries, 'dropped': dropped, 'more': more}


# ---- statistics history (blocking file reads: slow, paged to fit the result limit) -------------------------------
HISTORY_DAYS = (1, 7, 30, 90)
HISTORY_PART_BYTES = 150 * 1024     # wire size of one part (the slow-query limit is 192 KiB)
HISTORY_KEEP_S = 120.0              # a loaded history stays this long for its further parts
HISTORY_REREAD_S = 5.0              # part 0 reads the files again only after this (a repeated ask gets the same)
_HISTORY = {'lock': threading.Lock(), 'key': None, 'parts': None, 'time': 0.0}


def _history_parts(result: dict) -> list:
    """ the hours and events of load_history cut into parts of about HISTORY_PART_BYTES (wire form) """
    from core.ui_port.wire import dumps
    parts, cur, size = [], {'hours': [], 'events': []}, 0
    for kind in ('hours', 'events'):
        for item in result.get(kind, []):
            item = _plain(item)
            n = len(dumps(item).encode('utf-8')) + 2
            if size and size + n > HISTORY_PART_BYTES:
                parts.append(cur)
                cur, size = {'hours': [], 'events': []}, 0
            cur[kind].append(item)
            size += n
    parts.append(cur)
    head = dict(bad_lines=int(result.get('bad_lines', 0)), since=float(result.get('since', 0.0)),
                until=float(result.get('until', 0.0)))
    return [dict(part, **head) for part in parts]


@query('routing.history', role='operator', slow=True, local_only=True, args={'days': int, 'part': (int, 0)})
def _routing_history(core, days, part):
    """ routing statistics history (data/routing hour records and events) of the last days (1, 7, 30, 90), in
    parts: {hours, events, part, parts, bad_lines, since, until}; part 0 reads the files (again after
    HISTORY_REREAD_S), the further parts come from that read (for HISTORY_KEEP_S) """
    import time as _time
    from core.routing.history import load_history
    if days not in HISTORY_DAYS:
        raise ValueError(f'days: one of {HISTORY_DAYS}')
    if not 0 <= part < 10000:
        raise ValueError('part: 0..9999')
    engine = _engine(core)
    path = getattr(getattr(engine, 'history', None), 'path', None)
    if not path:
        raise JobFailed('no routing history')
    now = _time.monotonic()
    with _HISTORY['lock']:
        age = now - _HISTORY['time'] if _HISTORY['key'] == (path, days) else HISTORY_KEEP_S
        if (part == 0 and age >= HISTORY_REREAD_S) or age >= HISTORY_KEEP_S:
            if part != 0:
                raise JobFailed('history expired, read it again from part 0')
            _HISTORY.update(key=(path, days), time=now,
                            parts=_history_parts(load_history(path, _time.time() - days * 86400)))
        parts = _HISTORY['parts']
        if part >= len(parts):
            raise ValueError(f'part: 0..{len(parts) - 1}')
        return dict(parts[part], part=part, parts=len(parts))


# ---- debug log ---------------------------------------------------------------------------------------------------
@query('routing.debug_status', role='operator', local_only=True)
def _debug_status(core):
    """ state of the routing debug log: {file, categories, env, frames, frame_calls, log_mb, log_files,
    status_min, anonymize, last_bundle} """
    from core.routing.debug_log import LOG
    return _plain(LOG.status())


@command('routing.debug_mark', role='operator', slow=True, result=True, key='', local_only=True,
         args={'text': str, 'by': (str, '')})
def _debug_mark(core, text, by):
    """ a sysop mark in the routing debug log (CLI ROUTING DEBUG MARK); the written line """
    from core.routing.debug_log import LOG, MARK_MAX
    if len(text) > MARK_MAX * 2 or len(by) > 12:
        raise ValueError(f'text: at most {MARK_MAX} characters')
    by = by if by in ('', 'GUI') else _call(by, 'by')      # the node call, or 'GUI' without one
    return str(LOG.mark(text, by=by))


@command('routing.debug_bundle', role='admin', slow=True, result=True, key='', local_only=True,
         args={'note': (str, ''), 'anonymize': (bool, None)})
def _debug_bundle(core, note, anonymize):
    """ write a debug bundle (ZIP for a bug report) into PoPT's log folder; its path. The place is fixed (no path
    from the window); addresses are masked unless anonymize is false """
    from core.routing.debug_bundle import create_bundle
    if len(note) > 100:
        raise ValueError('note: at most 100 characters')
    try:
        return str(create_bundle(_engine(core), note=note, anonymize=anonymize))
    except OSError as ex:
        raise JobFailed(f'debug bundle not written: {ex.strerror or ex}')


# ---- route audit thresholds (NETROM-92) -------------------------------------------------------------------------
@command('routing.audit_set', role='admin', slow=True, result=True, key='', local_only=True,
         args={'values': dict})
def _audit_set(core, values):
    """ thresholds of the route audit suggestions (cfg/route_audit_cfg LIMITS): stored, written, and handed to a
    running audit engine; the stored thresholds (without the hidden suggestions) """
    from cfg.route_audit_cfg import LIMITS
    clean = _limited(dict(values), {k: (lo, lo, hi) for k, (lo, hi) in LIMITS.items()}, {}, 'audit')
    admin = getattr(core.get_routing_engine(), 'admin', None)
    if admin is not None:
        stored = _admin_run(admin.audit_set, clean)
    else:                       # the route audit runs without NET/ROM routing too (R58 B1)
        from core.routing.admin import AdminError, audit_store
        try:
            stored = audit_store(clean)
        except AdminError as ex:
            raise JobFailed(str(ex))
    hub = getattr(core, 'get_statistics', lambda: None)()
    configure = getattr(getattr(hub, 'route_audit', None), 'configure', None)
    if callable(configure):
        configure(dict(stored))
    return _plain({k: v for k, v in stored.items() if k != 'hidden'})
