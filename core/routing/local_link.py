"""
Local interlink: the PoPT stations of this host as targets of a user connection
(TNN: local hosts of the node; node CLI 'BBS', BBS 'NODE'). Works without NET/ROM routing.

Targets are all stations of the station config. Alias, 'hidden' and 'enabled' come from the
routing list 'local' if the station is there; the node station gets the node alias.
A user's local chain holds at most MAX_HOPS local links and no station twice
(user decision N18, 2026-12-19).
"""
from __future__ import annotations

from cfg.logger_config import logger
from core.routing.config import norm_alias
from ax25.ax25_netrom.codec import norm_call

MAX_HOPS = 3
NO_TARGET_CLI = ('', 'NONE', 'NO-CLI', 'NETROM')


def local_stations(popt_cfg, routing: dict, node_call: str = '', node_alias: str = '') -> list:
    """All PoPT stations: dict(call, alias, cli, hidden, enabled), sorted by call."""
    local = {}
    for entry in list((routing or {}).get('local', []) or []):
        if isinstance(entry, dict) and entry.get('call'):
            local[norm_call(entry.get('call'))] = entry
    node_call = norm_call(node_call)
    result = []
    for call, stat_cfg in dict(popt_cfg.get_stat_CFGs() or {}).items():
        call = norm_call(call)
        if not call:
            continue
        entry = local.get(call, {})
        alias = norm_alias(entry.get('alias', ''))
        if not alias and node_call and call == node_call:
            alias = norm_alias(node_alias)
        result.append(dict(call=call, alias=alias,
                           cli=str((stat_cfg or {}).get('stat_parm_cli', '') or '').upper(),
                           hidden=bool(entry.get('hidden', False)),
                           enabled=bool(entry.get('enabled', True))))
    return sorted(result, key=lambda st: st['call'])


def find_station(stations: list, dest: str):
    """Exact call (SSID 0 = none) or exact alias, no abbreviation. An alias used by more than
    one station is no target."""
    dest = str(dest or '').strip().upper()
    if not dest:
        return None
    call = norm_call(dest)
    for st in stations:
        if st['call'] == call:
            return st
    hits = [st for st in stations if st['alias'] and st['alias'] == dest]
    return hits[0] if len(hits) == 1 else None


def station_str(st: dict) -> str:
    return f"{st['alias']}:{st['call']}" if st.get('alias') else st['call']


def node_routing_cfg(popt_cfg) -> dict:
    """The routing config as the node uses it: the saved one plus the NODES alias of the converse
    station (cfg.converse_cfg.with_converse_alias, DEV-Converse; nothing is saved). Without that
    function (older tree) or on an error: the saved config unchanged."""
    routing = popt_cfg.get_routing_cfg()
    get_converse = getattr(popt_cfg, 'get_converse_cfg', None)
    try:
        from cfg.converse_cfg import with_converse_alias
    except ImportError:
        return routing          # converse part not in this tree
    if get_converse is None:
        return routing
    try:
        return with_converse_alias(routing, get_converse())
    except Exception as ex:
        logger.warning(f'Routing: converse NODES alias not applied: {ex!r}')
        return routing


def user_chain(conn) -> tuple:
    """Stations of the user's local chain so far: the station his connection ends in, or the
    chain of the local link he came in on."""
    chain = tuple(getattr(conn, 'local_chain', ()) or ())
    return chain or (norm_call(getattr(conn, 'my_call_str', '')),)


def call_unproven(conn) -> bool:
    """C5 (rights bug hunt R42, CORE>NETROM-13): the user's call is only claimed on `conn` - taken over from an
    alias or a 'reconnected to' line (conn.call_unproven), or so its CLI says (Telnet guest without login; a
    passed BBS login proves it). It must stay unproven at the station behind a local link: no SYS auto login,
    no CLI right of its level, no user DB writes. Fail closed: an error or a CLI answer that is no bool counts as
    unproven (B-0318; SECURITY>NETROM-12 NIT)."""
    try:
        if getattr(conn, 'call_unproven', False) is True:
            return True
        check = getattr(getattr(conn, 'cli', None), 'call_unproven', None)
        if callable(check):
            answer = check()
            return answer if isinstance(answer, bool) else True
        return False
    except Exception as ex:
        logger.error(f'Local link: call proof of the user unknown, taken as unproven: {type(ex).__name__}')
        return True


def _back_to_origin(call: str, user: str, chain: tuple) -> bool:
    """ R83-1 B4: 'C <own call>' in the own node - the user's connection ends in that station (chain of one) and
        he has its call (base call, e.g. MD2AAA-2 at the node station MD2AAA): a new link to it, as an AX.25
        connect MD2AAA-2 > MD2AAA would be. Before: refused as 'loop'. Any longer chain stays a loop (BBS back to
        the node, a station twice), and another user's call too (own station of the node) """
    return len(chain) == 1 and chain[0] == call and norm_call(user).split('-')[0] == call.split('-')[0]


def _other_ssid(call: str, stations) -> str:
    """ the call with the first SSID 1-15 that is not the call itself and no local station """
    base = norm_call(call).split('-')[0]
    taken = {str(st.get('call', '')) for st in (stations or [])} | {norm_call(call)}
    for n in range(1, 16):
        cand = f'{base}-{n}'
        if cand not in taken:
            return cand
    return norm_call(call)


def connect(engine, conn, dest: str):
    """CLI (user connection `conn`, any thread): link the user to the local station `dest`.
    Returns (uplink session, '') when linked, (None, text) when `dest` is a local station
    that cannot be linked, (None, '') when `dest` is no local station."""
    from cfg.popt_config import POPT_CFG
    stations = local_stations(POPT_CFG, node_routing_cfg(POPT_CFG), engine.node_call, engine.alias)
    st = find_station(stations, dest)
    if st is None:
        return None, ''
    fail = f'*** Failure with {station_str(st)}'
    user = norm_call(getattr(conn, 'to_call_str', ''))
    here = norm_call(getattr(conn, 'my_call_str', ''))
    chain = user_chain(conn)
    why = ''
    if not st['enabled']:
        why = 'switched off'
    elif st['cli'] in NO_TARGET_CLI:
        why = f"no CLI ({st['cli'] or '-'})"
    elif st['call'] in chain and not _back_to_origin(st['call'], user, chain):
        why = 'loop'
    elif len(chain) > MAX_HOPS:
        why = f'more than {MAX_HOPS} hops'
    elif getattr(conn, 'is_link', False):
        why = 'already linked'
    if why:
        logger.info(f'Local link {user}>{st["call"]}: refused, {why}')
        return None, fail
    from ax25.ax25_netrom.local_link import LocalLinkSession
    from UserDB.rights_manager import fixed_rights_level
    popt = engine.popt
    port_id = int(getattr(conn, 'port_id', -1))
    unproven = call_unproven(conn)
    if norm_call(user) == st['call']:
        # R83-1 B4: the user calls his own station back - the sender as on an AX.25 onward connect (one address
        # pair is never both ends): the user's call with the next free SSID
        user = _other_ssid(user, stations)
    try:
        # L3: a guest stays a guest (fixed level set before the station CLI is built); C5: an unproven call stays
        # unproven, also over further local links (the target is the conn of the next hop)
        target = LocalLinkSession(popt, dest_call=user, own_call=st['call'], port_id=port_id, incoming=True,
                                  fixed_rights_level=fixed_rights_level(conn), call_unproven=unproven)
        uplink = LocalLinkSession(popt, dest_call=st['call'], own_call=user, port_id=port_id)
    except Exception as ex:
        logger.error(f'Local link {user}>{st["call"]}: cannot create session: {ex}', exc_info=True)
        return None, fail
    target.via_calls = [here] if here else []
    target.local_chain = chain + (st['call'],)
    target._start_pending = True
    uplink.cli_remote = False
    uplink.cli_uplink = True
    uplink.dest_alias = st['alias']
    here_st = find_station(stations, here)
    uplink.reconnect_str = station_str(here_st) if here_st is not None else here
    uplink._connect_pending = True
    target._wire, uplink._wire = uplink, target
    cm = popt.connection_manager
    cm.l4_sessions[uplink.uid] = uplink
    uplink.LINK_Connection, uplink.is_link = conn, True
    conn.LINK_Connection, conn.is_link = uplink, True
    cm.l4_sessions[target.uid] = target
    cm.insert_new_connection_PH(new_conn=target, ind=1, is_service=target._is_service_connection)
    cm.accept_new_connection(target)
    logger.info(f'Local link {user}>{st["call"]}: connected from {here}, hop {len(chain)}')
    return uplink, ''


def connect_outgoing(engine, own_call: str, channel: int = 1, port_id: int = -1, dest: str = None, popt=None,
                     auto_login: bool = True):
    """R48 (KOORDINATION>BBS-74 c): the BBS forward 'over the own node' (as under TNN: box -> node -> 'C P').
    A local link from the station `own_call` (the box) into the node station, without a user connection: the
    uplink side is the box's own outgoing session (the forward task sends the connect script over it and the BBS
    forward runs on it), the target side runs the node CLI with the box as its user.
    port_id: the forward port of the partner (BBS limits per port); no frame goes out on it here.
    N191 (R71, GUI 'local (internal)'): dest = a station of this PoPT (call or alias, find_station) instead of the
    node; then no onward_detect (no connect script), and engine may be None (no node configured: popt given).
    Refused: unknown target, switched off, without CLI (NO_TARGET_CLI), caller = target, a running local link of
    the same pair. auto_login False: the uplink never sends a stored SYS password (a GUI operator, N191: sysop
    rights at the target only by the normal login there). Returns (uplink session, '') or (None, text)."""
    from cfg.popt_config import POPT_CFG
    node_call = str(getattr(engine, 'node_call', '') or '') if engine is not None else ''
    node_alias = str(getattr(engine, 'alias', '') or '') if engine is not None else ''
    popt = engine.popt if engine is not None else popt
    if popt is None:
        return None, '*** No PoPT core'
    stations = local_stations(POPT_CFG, node_routing_cfg(POPT_CFG), node_call, node_alias)
    own = norm_call(own_call)
    to_node = dest is None
    if to_node:
        node = find_station(stations, node_call) if node_call else None
        if node is None:
            return None, '*** No node station in this PoPT'
    else:
        node = find_station(stations, dest)
        if node is None:
            logger.info(f'Local connect {own or "-"} > {str(dest)[:12]}: refused, no station of this PoPT')
            return None, f'*** {str(dest).strip().upper()[:12] or "-"} is no station of this PoPT'
    fail = f'*** Failure with {station_str(node)}'
    why = ''
    if find_station(stations, own) is None:
        why = f'{own or "-"} is no station of this PoPT'
    elif own == node['call'] and to_node:
        why = 'box and node are the same station'
    elif not node['enabled']:
        why = 'switched off'
    elif node['cli'] in NO_TARGET_CLI:
        why = f"no CLI ({node['cli'] or '-'})"
    if not why and not to_node and own == node['call']:
        # R83-1 C6 (KOORDINATION>CORE-346): the GUI connects a station to itself (Local (internal), same call as
        # sender) - as the node connect back (B4): the sender takes the next free SSID of the call, one address
        # pair is never both ends. Before: refused as 'caller and target are the same station'
        own = _other_ssid(own, stations)
    if not why and not to_node and _pair_running(popt, own, node['call']):
        why = 'busy, already linked'
    if why:
        what = '(outgoing)' if to_node else '(local connect)'
        logger.info(f'Local link {own}>{node["call"]} {what}: refused, {why}')
        return None, fail
    from ax25.ax25_netrom.local_link import LocalLinkSession
    try:
        # our own station: its call is proven (no claimed call, no guest)
        target = LocalLinkSession(popt, dest_call=own, own_call=node['call'], port_id=port_id, incoming=True)
        uplink = LocalLinkSession(popt, dest_call=node['call'], own_call=own, port_id=port_id, auto_login=auto_login)
    except Exception as ex:
        logger.error(f'Local link {own}>{node["call"]} (outgoing): cannot create session: {ex}', exc_info=True)
        return None, fail
    target.local_chain = (own, node['call'])
    target._start_pending = True
    uplink.dest_alias = node['alias']
    # R48: the node's 'connected to' answers move the uplink on (connect script); N191: a plain connect, never
    uplink.onward_detect = to_node
    uplink._connect_pending = True
    target._wire, uplink._wire = uplink, target
    cm = popt.connection_manager
    cm.l4_sessions[uplink.uid] = uplink
    cm.l4_sessions[target.uid] = target
    cm.insert_new_connection_PH(new_conn=target, ind=1, is_service=target._is_service_connection)
    cm.accept_new_connection(target)
    cm.insert_new_connection_PH(new_conn=uplink, ind=channel)
    if to_node:
        logger.info(f'Local link {own}>{node["call"]} (outgoing): connected')
    else:
        # N191: nothing of it reaches the MH list - this line is the trace of it
        logger.info(f'Local connect {own} > {node["call"]} (channel {getattr(uplink, "ch_index", channel)})')
    return uplink, ''


def _pair_running(popt, own: str, dest: str) -> bool:
    """ a local link own > dest that has not ended yet (one per pair, as an AX.25 connection). The uplinks of the
    BBS forward over the own node (onward_detect, connect_outgoing without dest) do not count: they are no local
    connect, and while one ran or hung the sysop's local connect to the node was refused (PRIO 115, live 2.127.91) """
    for session in list(getattr(popt.connection_manager, 'l4_sessions', {}).values()):
        if getattr(session, 'net_label', '') != 'local' or session.is_disco():
            continue
        if getattr(session, 'is_incoming_conn', False) or getattr(session, 'onward_detect', False) is True:
            continue
        if norm_call(session.my_call_str) == own and norm_call(session.to_call_str) == dest:
            return True
    return False
