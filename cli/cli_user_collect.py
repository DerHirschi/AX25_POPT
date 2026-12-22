"""
USER command: rows for cli/cli_user_list.py from the running node. Only reads (getattr with defaults,
copies of the dicts); every source on its own: a missing or broken source leaves its rows out.

Sources (owners): AX.25 connections of the ports (DEV-AX25/DEV-Core), digipeated links
(AX25Port.digi_rows(), DEV-AX25), NET/ROM L4 sessions and local links (DEV-NetRom,
connection_manager.l4_sessions, circuit values from engine.user_rows()), converse channels
(get_loConverse().user_rows(), DEV-Converse),
telnet sessions (DEV-Telnet, sysop: IP).
Deliberately NOT ConnectionManager.get_all_connections(): it renumbers channel indexes.
"""
import threading
from datetime import datetime

from cfg.logger_config import logger

# AX.25 L3 state index (ax25_L3_StateTab.py) -> TNN link state
L2_STATE = ('DSC', 'DSC', 'SET', 'FMR', 'DRQ', 'IXF', 'REJ', 'WAK', 'DBS', 'RBS', 'BBS', 'WDB', 'WRB',
            'WBB', 'RDB')
STATE_SETUP = (2,)
# CLI type (cfg/constant.py CLI_TYP_*) -> USER target text
CLI_TARGET = {'NODE': 'Node', 'BOX': 'BBS', 'USER': 'Sysop', 'MCAST': 'MCAST', 'CONV': 'Conv'}
TERMINAL = 'Term'


def _age(conn):
    start = getattr(conn, 'time_start', None)
    if not isinstance(start, datetime):
        return None
    return max(0, int((datetime.now() - start).total_seconds()))


def _is_l4(conn) -> bool:
    return str(getattr(conn, 'uid', '')).startswith(('NR-', 'LL'))


def _is_local(conn) -> bool:
    fnc = getattr(conn, 'is_local_link', None)
    try:
        return bool(fnc()) if callable(fnc) else False
    except Exception:
        return False


def _port_id(conn):
    port = getattr(conn, 'own_port', None)
    pid = getattr(port, 'port_id', getattr(conn, 'port_id', None))
    return pid if isinstance(pid, int) and pid >= 0 else None


def _l3_state(conn):
    try:
        return int(conn.l3_state_id)
    except Exception:
        return None


def _rtt(conn):
    try:
        value = float(conn.RTT_Timer.get_rtt_avrg())
    except Exception:
        return None
    return value if 0 < value < 999 else None


def _cli_target(conn) -> str:
    cli = getattr(conn, 'cli', None)
    return CLI_TARGET.get(str(getattr(cli, 'cli_name', '') or ''), TERMINAL)


def _link_target(link, aliases: dict):
    """ (target text, state) for the connection the user is linked to. """
    call = str(getattr(link, 'to_call_str', '') or '')
    if _is_local(link):
        alias = aliases.get(call) or aliases.get(call.split('-')[0]) or ''
        return 'Local({})'.format('{}:{}'.format(alias, call) if alias else call), 'con'
    if _is_l4(link):
        alias = str(getattr(link, 'dest_alias', '') or '')
        return 'Circuit({})'.format('{}:{}'.format(alias, call) if alias else call), 'con'
    state = _l3_state(link)
    port = _port_id(link)
    text = '{} {}'.format(port, call) if port is not None else call
    return text, ('setup' if state in STATE_SETUP else 'con')


def _path(row: dict, conn) -> list:
    """ Path tokens for the GUI system schema (DEV-GUI): 'port:<n>', 'axip', 'telnet', 'netrom',
        'local', 'host'. First the hop of the user, then the linked hop. USER ignores them.
        Never 'digi': via calls of a connection that ends here or starts here are digipeaters on the
        way of the other station, not our DIGI (row['digis'] shows them). Only _digi_rows gives 'digi'. """
    out = []
    if row.get('port') is not None:
        out.append('port:{}'.format(row['port']))
    if str(getattr(getattr(conn, 'own_port', None), 'port_typ', '') or '').upper() == 'AXIP':
        out.append('axip')
    if row.get('kind') == 'host':
        out.append('telnet')
    if _is_local(conn):
        out.append('local')
    elif row.get('kind') == 'l4':
        out.append('netrom')
    if row.get('target') == TERMINAL or row.get('state') == 'out':
        out.append('host')
    link = getattr(conn, 'LINK_Connection', None)
    if link is not None:
        if _is_local(link):
            out.append('local')
        elif _is_l4(link):
            out.append('netrom')
        elif _port_id(link) is not None:
            out.append('port:{}'.format(_port_id(link)))
    return out


def conn_row(conn, aliases=None, telnet_ips=None) -> dict:
    """ One USER row for a connection that started here (uplink) or goes out without uplink.
        Extra fields for the GUI (USER ignores them): uid, digis, path, bbs. """
    aliases = aliases or {}
    telnet_ips = telnet_ips or {}
    incoming = bool(getattr(conn, 'is_incoming_conn', False))
    call = str(getattr(conn, 'to_call_str', '') or '')
    row = dict(up=call, port=_port_id(conn), time=_age(conn),
               rx_bytes=getattr(conn, 'rx_byte_count', None), tx_bytes=getattr(conn, 'tx_byte_count', None),
               rtt=_rtt(conn), dst=str(getattr(conn, 'my_call_str', '') or ''))
    if _is_l4(conn):
        alias = str(getattr(conn, 'dest_alias', '') or '')
        node = str(getattr(conn, 'via_call', '') or '')
        row.update(kind='l4', port=None, st='CON', win=None, rx=None, tx=None,
                   via='{}:{}'.format(alias, node) if alias and node else (node or alias))
    elif call in telnet_ips or str(getattr(getattr(conn, 'own_port', None), 'port_typ', '')).upper() == 'TELNET':
        row.update(kind='host', via='Telnet', port=None, host=telnet_ips.get(call, ''))
    else:
        state = _l3_state(conn)
        row.update(kind='l2', st=L2_STATE[state] if state is not None and 0 <= state < len(L2_STATE) else '',
                   rx=getattr(conn, 'vr', None), tx=len(getattr(conn, 'tx_buf_unACK', {}) or {}),
                   re=getattr(conn, 'n2', None))
        axip = tuple(getattr(conn, 'axip_add', ()) or ())
        if axip and axip[0]:
            row['host'] = '{}:{}'.format(axip[0], axip[1]) if len(axip) > 1 else str(axip[0])
    link = getattr(conn, 'LINK_Connection', None)
    if link is not None:
        row['target'], row['state'] = _link_target(link, aliases)
        row['calls'] = [str(getattr(link, 'to_call_str', '') or '')]
    elif incoming or _is_l4(conn):
        row['target'], row['state'] = _cli_target(conn), 'con'
        if _l3_state(conn) in STATE_SETUP:
            row['state'] = 'setup'
    else:
        # outgoing without uplink: terminal of the sysop, forward, beacon, autolink
        row['target'], row['state'] = call, 'out'
        row['up'] = str(getattr(conn, 'my_call_str', '') or '')
        row['dst'] = call           # TNN A U3: Src = own call, Dst = the station called (was Src = Dst)
        row['calls'] = [call]
        row['sysop_only'] = bool(getattr(conn, 'bbs_connection', None)) or \
            str(getattr(conn, 'cli_type', '')).startswith('Task')
    row['uid'] = str(getattr(conn, 'uid', '') or '')
    row['digis'] = [str(c) for c in (getattr(conn, 'via_calls', None) or ())]
    row['bbs'] = bool(getattr(conn, 'bbs_connection', None))
    row['path'] = _path(row, conn)
    return row


def _is_uplink(conn, linked_out: set) -> bool:
    """ False for the outgoing half of a user's link (shown on the uplink row) and for the
        target side of a local link (a hop of the user's chain). """
    if id(conn) in linked_out:
        return False
    if _is_local(conn):
        return False
    return True


L4_WAIT = 0.2       # s: like core.routing.routing_db.READ_WAIT (USER in a port thread)


def collect(popt_handler, own_conn=None, telnet_ips=None, aliases=None, conv_channels=None,
            l4_timeout: float = L4_WAIT) -> list:
    """ All USER rows of this node; own_conn: connection of the asking user ('>').
        telnet_ips / aliases given for tests; otherwise read here.
        l4_timeout: s to wait for the routing db.lock (engine.user_rows); 0 = do not wait. """
    conns = []
    try:
        for port in list((getattr(popt_handler.port_manager, 'ax25_ports', {}) or {}).values()):
            if port:
                conns += [c for c in list((getattr(port, 'connections', {}) or {}).values()) if c]
    except Exception as ex:
        logger.debug('USER: ports not readable: {}'.format(ex))
    try:
        conns += [c for c in list((popt_handler.connection_manager.l4_sessions or {}).values()) if c]
    except Exception as ex:
        logger.debug('USER: L4 sessions not readable: {}'.format(ex))
    if telnet_ips is None:
        telnet_ips = _telnet_ips(popt_handler)
    if aliases is None:
        aliases = _local_aliases(popt_handler)
    if conv_channels is None:
        conv_channels = _conv_channels(popt_handler)
    l4_info = _l4_rows(popt_handler, l4_timeout)
    # the outgoing half of a pair: linked to an incoming connection (user, L4 or local target side)
    linked_out = set()
    for conn in conns:
        link = getattr(conn, 'LINK_Connection', None)
        if link is not None and bool(getattr(conn, 'is_incoming_conn', False)):
            linked_out.add(id(link))
    rows = []
    for conn in conns:
        if not _is_uplink(conn, linked_out):
            continue
        try:
            row = conn_row(conn, aliases, telnet_ips)
            row['own'] = own_conn is not None and conn is own_conn
            if row.get('target') == CLI_TARGET['CONV'] and id(conn) in conv_channels:
                row['target'] = 'Conv {}'.format(conv_channels[id(conn)])
            _add_l4_info(row, conn, l4_info)
            rows.append(row)
        except Exception as ex:
            logger.debug('USER: connection skipped: {}'.format(ex))
    known = {(r.get('up'), r.get('port')) for r in rows}
    rows += [r for r in _digi_rows(popt_handler) if (r['up'], r['port']) not in known]
    return rows


def _l4_rows(popt_handler, timeout: float = L4_WAIT) -> dict:
    """ id(session) -> row of engine.user_rows(timeout) (DEV-NetRom): L4 state, window, counters, RTT.
        user_rows waits at most timeout for the routing db.lock and gives None if it stayed busy;
        the rows then show L4 without these values. The Tk main thread never waits (timeout 0):
        the routing worker holds db.lock for long (KOORDINATION>CLI-43, NETROM>CLI-12). """
    out = {}
    if threading.current_thread() is threading.main_thread():
        timeout = 0
    try:
        engine = popt_handler.get_routing_engine()
        fnc = getattr(engine, 'user_rows', None)
        for r in (fnc(timeout=timeout) if callable(fnc) else ()) or ():
            if r.get('session') is not None:
                out[id(r['session'])] = r
    except Exception as ex:
        logger.debug('USER: L4 rows not readable: {}'.format(ex))
    return out


def _add_l4_info(row: dict, conn, l4_info: dict):
    """ L4 circuit values for a NET/ROM row and the setup state of a link into a circuit. """
    if not l4_info:
        return
    info = l4_info.get(id(conn))
    if info is not None and row.get('kind') == 'l4' and info.get('kind') == 'l4':
        for key in ('st', 'win', 'rx', 'tx', 'rtt'):
            if info.get(key) is not None:
                row[key] = info[key]
        if info.get('node'):
            row['via'] = str(info['node'])
        if info.get('st') == 'SET' and row.get('state') == 'con':
            row['state'] = 'setup'
    link = getattr(conn, 'LINK_Connection', None)
    linked = l4_info.get(id(link)) if link is not None else None
    if linked is not None and linked.get('kind') == 'l4' and linked.get('st') == 'SET':
        row['state'] = 'setup'


def _digi_rows(popt_handler) -> list:
    """ Digipeated L2 links (PoPT only digipeats): rows for 'U L' / 'U +' only (digi=True). """
    out = []
    try:
        ports = list((popt_handler.port_manager.ax25_ports or {}).values())
    except Exception:
        return out
    for port in ports:
        fnc = getattr(port, 'digi_rows', None)
        if not callable(fnc):
            continue
        try:
            for d in fnc() or ():
                out.append(dict(kind='l2', digi=True, up=str(d.get('src', '')), dst=str(d.get('dst', '')),
                                target=str(d.get('dst', '')), port=d.get('port'), st=str(d.get('st', '')),
                                rx_bytes=d.get('rx_bytes'), tx_bytes=d.get('tx_bytes'), time=d.get('time'),
                                state='con', calls=[str(d.get('dst', ''))], uid='', digis=[],
                                bbs=False, path=['port:{}'.format(d.get('port')), 'digi']))
        except Exception as ex:
            logger.debug('USER: digi rows not readable: {}'.format(ex))
    return out


def _conv_channels(popt_handler) -> dict:
    """ id(connection) -> converse channel of the local participants. """
    out = {}
    try:
        conv = popt_handler.get_loConverse()
        for r in (conv.user_rows() if conv is not None else ()) or ():
            if r.get('conn') is not None and r.get('channel') is not None:
                out[id(r['conn'])] = int(r['channel'])
    except Exception as ex:
        logger.debug('USER: converse not readable: {}'.format(ex))
    return out


def _telnet_ips(popt_handler) -> dict:
    out = {}
    try:
        for port in list((popt_handler.port_manager.ax25_ports or {}).values()):
            fnc = getattr(port, 'get_telnet_sessions', None)
            if callable(fnc):
                for ses in fnc() or ():
                    out[str(ses.get('call', ''))] = str(ses.get('ip', '') or '')
    except Exception as ex:
        logger.debug('USER: telnet sessions not readable: {}'.format(ex))
    return out


def _local_aliases(popt_handler) -> dict:
    out = {}
    try:
        engine = popt_handler.get_routing_engine()
        for st in (engine.local_stations() if engine is not None else ()) or ():
            if st.get('alias') and not st.get('hidden'):
                out[str(st.get('call', ''))] = str(st['alias'])
    except Exception as ex:
        logger.debug('USER: local stations not readable: {}'.format(ex))
    return out
