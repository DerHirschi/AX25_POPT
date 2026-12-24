"""
S2 (Fern-GUI), system schema (KOORDINATION>CORE-78 o, GUI-2>CORE-5):

    query schema.state()   the inputs of the system schema (core/schema_sources.SchemaSources.collect(): host,
                           ports, conns, router, local, digi, rx_echo, mcast, aprs, bbs, web, converse, ts) as
                           plain data; the window reads it every 2 s while it is visible.
                           security/security_state stay None: those carry the window's sentences (texts in its
                           language, gui/security/model). The same lines without language come with them
                           (KOORDINATION>CORE-96 2), read from DEV-Security's query security.lines:
                           security_lines   [row of core.security.lines.line_rows, no local address]
                           security_system  core.security.lines.system_facts (centre node: state, numbers)
                           The window builds its sentences from them (gui/security/model.line_sentence).
                           A failing security part gives None for both, the rest of the schema stays.

    query schema.circuits()   D1 detail window: {status, peers, nodes, circuits, parts} of the published routing
                              snapshot (lock-free, core thread); None without an engine / before the worker
                              published these parts (the window shows "no data", asks again in 2 s)
    query schema.converse()   D3 detail window, slow (LocalConverse takes its locks): hostname, partners, links,
                              dests, users, remote_users - only the fields the window shows (no address, no TCP
                              port); the host names as own_node / node; None without a converse
    query schema.mcast()      D2 detail window, slow (server lock): {snap, channels, members} with the shown fields
                              only (never host, addresses, ports); {'off': True} without a server
                              (GUI-2-68: the detail windows read no core object any more)

One SchemaSources per core: the digi history, the skip counters of slow sources and the background threads of
the sources that take a core lock (connections, converse) live across calls, as they did in the window.
The parts of other owners are read through their own read-only state functions, unchanged.
Operator (calls of stations and links), local only (S3: Security). Tk-free (Python >= 3.8).
"""
import threading

from core.schema_sources import _safe
from core.ui_port.queries import query

_lock = threading.Lock()


def _sources(core):
    with _lock:
        src = getattr(core, '_ui_schema_sources', None)
        if src is None:
            from cfg.popt_config import POPT_CFG
            from core.schema_sources import SchemaSources
            src = SchemaSources(core, POPT_CFG)
            setattr(core, '_ui_schema_sources', src)
        return src


def _plain(value, depth=0):
    """ collect() is plain apart from tuples and port ids; a part of another owner may bring other objects:
    those as text (never a live object over the facade) """
    if depth > 24:
        return None
    if value is None or type(value) in (bool, int, float, str):
        return value
    if isinstance(value, dict):
        return {(k if type(k) in (str, int) else str(k)): _plain(v, depth + 1) for k, v in value.items()}
    if isinstance(value, (list, tuple, set, frozenset)):
        return [_plain(v, depth + 1) for v in value]
    return str(value)


def _security_lines(core) -> tuple:
    """ (lines, system) of the query security.lines (same role, local only as well); (None, None) if it fails """
    from core.security.security_ui_port import _lines
    out = _safe(_lines, core)
    if not isinstance(out, dict):
        return None, None
    return out.get('lines'), out.get('system')


CIRCUIT_PARTS = ('status', 'peers', 'nodes', 'circuits')
CIRCUIT_FIELDS = {          # what the D1 window shows (gui/schema/detail_circuits.py): never a peer address
    'status': ('node_call',),
    'peers': ('call',),
    'nodes': ('call', 'best_peer'),
    'circuits': ('index', 'my_id', 'part_idx', 'part_id', 'state', 'outgoing', 'user_call', 'local_call',
                 'origin_node', 'l3node', 'uplink', 'downlink', 'window', 'vs', 'vr', 'unacked', 'txq', 'rx_os',
                 'busy', 'peer_busy', 'srtt', 'stats'),
}
CIRCUIT_STATS = ('rx_bytes', 'tx_bytes', 'retries', 'naks', 'chokes')
CONV_FIELDS = {             # the converse host names go as 'node' (a host key looks like an address to the leak scan)
    'partners': ('name', 'state', 'locked', 'call', 'mode', 'port_id', 'via', 'reason'),
    'links': ('peer', 'node', 'rev', 'features', 'users', 'lines_rx', 'lines_tx', 'bytes_rx', 'bytes_tx', 'outgoing'),
    'dests': ('name', 'via', 'rev', 'rtt'),
    'users': ('channel', 'channels'),
    'remote_users': ('node', 'channels'),
}
MCAST_SNAP_KEYS = ('active', 'members', 'members_active', 'learned', 'rx_pkts', 'tx_pkts', 'dups', 'spoofed',
                   'notices')
MCAST_MEMBER_KEYS = ('call', 'ch_id', 'idle_s', 'active', 'fixed')     # everything else is dropped when read
MCAST_CHANNEL_KEYS = ('ch_id', 'name', 'private', 'rx_feed', 'members', 'active')


def _getter(core, name):
    get = getattr(core, name, None)
    return get() if callable(get) else None


def _rows(rows, keys, rename=None) -> list:
    """ only the given fields of each dict row that it has (anything else is dropped where it is read; a missing
    field stays missing: the window uses its default); rename: {old: new} """
    back = {new: old for old, new in (rename or {}).items()}
    return [{k: r[back.get(k, k)] for k in keys if back.get(k, k) in r} for r in rows or () if isinstance(r, dict)]


@query('schema.circuits', role='operator', local_only=True)
def _schema_circuits(core):
    """ D1 detail window: status, peers, nodes and circuits of the published routing snapshot; None without a
    routing engine or before the worker published these parts """
    engine = _getter(core, 'get_routing_engine')
    if engine is None:
        return None
    engine.want_snapshot(*CIRCUIT_PARTS)
    snap = engine.latest_snapshot()
    if not isinstance(snap, dict) or not set(CIRCUIT_PARTS) & set(snap):
        return None
    status = snap.get('status') if isinstance(snap.get('status'), dict) else {}
    out = {'status': {k: status[k] for k in CIRCUIT_FIELDS['status'] if k in status}, 'parts': snap.get('parts') or ()}
    for key in ('peers', 'nodes', 'circuits'):
        out[key] = _rows(snap.get(key), CIRCUIT_FIELDS[key])
    for cir in out['circuits']:
        stats = cir.get('stats') if isinstance(cir.get('stats'), dict) else {}
        if 'stats' in cir:
            cir['stats'] = {k: stats[k] for k in CIRCUIT_STATS if k in stats}
    return _plain(out)


@query('schema.converse', role='operator', local_only=True, slow=True)
def _schema_converse(core):
    """ D3 detail window: the converse host network (hostname, partners, links, dests, users, remote_users),
    only the shown fields; None without a converse """
    conv = _getter(core, 'get_loConverse')
    if conv is None:
        return None
    status, snap = conv.host_status() or {}, conv.snapshot() or {}
    out = {'own_node': str(status.get('hostname', '') or ''),
           'partners': _rows(conv.link_rows(), CONV_FIELDS['partners'])}
    for key in ('links', 'dests', 'users', 'remote_users'):
        out[key] = _rows(snap.get(key), CONV_FIELDS[key], {'host': 'node'})
    return _plain(out)


@query('schema.mcast', role='operator', local_only=True, slow=True)
def _schema_mcast(core):
    """ D2 detail window: MCast counters, channels and members (only the shown fields, never a host or an
    address); {'off': True} without a server """
    srv = _getter(core, 'get_mcast_server')
    if srv is None:
        return {'off': True}
    snap = srv.mcast_snapshot()
    snap = snap if isinstance(snap, dict) else {}
    return _plain({'snap': {k: snap[k] for k in MCAST_SNAP_KEYS if k in snap},
                   'channels': _rows(srv.mcast_channel_rows(), MCAST_CHANNEL_KEYS),
                   'members': _rows(srv.mcast_member_rows(), MCAST_MEMBER_KEYS)})


@query('schema.state', role='operator', local_only=True, args={})
def _schema_state(core):
    """ the inputs dict of the system schema (gui/schema/model.py) """
    state = _sources(core).collect()
    state['security_lines'], state['security_system'] = _security_lines(core)
    return _plain(state)
