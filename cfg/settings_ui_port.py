"""
S2 facade area 'settings' (Fern-GUI, R56, KOORDINATION>CONFIG-76): what the settings pages read from running parts
and have them take over, so that no page touches the core handler (core/ui_port/REGISTRIEREN.md). All admin and
local only:

    settings.rx_echo          query: {ports: the ports with an RX-Echo slot (running), links: [[src, dst, [calls]]]
                              as they run} (PortManager.rx_echo; an empty call list = every station)
    settings.rx_echo_apply    command: the saved rules (rx_echo_cfg) to the running ports (cfg/rx_echo_cfg.apply_links)
    settings.port_live        query(port_id): what the port page shows of the running port - {port_id, exists, running,
                              device_state, retries, device_name, device_problem (TNC2 emulation transport), probe
                              (TNC probe line), agw_missing [AGW port, ports offered] | None, mesh (Meshtastic
                              status) | None, telnet {sessions, log (newest access log entries)} | None} and of
                              the port manager - masters (Multi-CH master port ids),
                              dual_primary (primary port id when port_id is a dual port secondary), mcast_port

Tk-free (Python >= 3.8).
"""
from core.ui_port.commands import command
from core.ui_port.jobs import JobFailed
from core.ui_port.queries import query


def _cfg():
    from cfg.popt_config import POPT_CFG
    return POPT_CFG


def _manager(core):
    return getattr(core, 'port_manager', None)


def _call(fnc, default=None):
    """ a reading of a running part; a part that cannot say (half torn down, old port class) is the default """
    if not callable(fnc):
        return default
    try:
        return fnc()
    except Exception:       # noqa: diagnosis view - the page shows the default, it must open
        return default


TELNET_LOG_MAX = 1000      # newest entries of the Telnet access log in a row (the page's live list)
_SESSION_KEYS = ('call', 'ip', 'since', 'state', 'rx', 'tx')


def _telnet(port):
    """ sessions and the newest access log entries of a Telnet port; None for other ports """
    if not hasattr(port, 'get_telnet_sessions'):
        return None
    sessions = _call(port.get_telnet_sessions, []) or []
    log = getattr(getattr(port, 'server', None), 'access_log', None)
    entries = _call(lambda: log.recent(TELNET_LOG_MAX, '', None, getattr(port, 'port_id', None)), []) \
        if log is not None else None
    return {'sessions': [{k: s.get(k) for k in _SESSION_KEYS} for s in sessions if isinstance(s, dict)],
            'log': [dict(e) for e in entries if isinstance(e, dict)] if entries is not None else None}


def _port_row(port) -> dict:
    status = _call(getattr(port, 'device_status', None), {})
    status = status if isinstance(status, dict) else {}
    retries = status.get('retries', 0)
    transport = getattr(port, 'transport', None)
    info = getattr(port, 'tnc_info', None)
    missing = getattr(getattr(port, 'tnc_protocol', None), 'port_missing', None)
    mesh = _call(getattr(port, 'mesh_status', None)) if hasattr(port, 'mesh_status') else None
    return {'exists': True,
            'running': bool(getattr(port, 'device_is_running', False)),
            'device_state': str(getattr(port, 'device_state', '') or ''),
            'retries': retries if type(retries) is int and retries > 0 else 0,
            'device': transport is not None,
            'device_name': str(_call(getattr(transport, 'device_name', None), '') or '') if transport else '',
            'device_problem': str(getattr(transport, 'problem', '') or '') if transport else '',
            'probe': str(_call(getattr(info, 'text', None), '') or '') if info is not None else '',
            'agw_missing': [int(x) for x in missing] if missing else None,     # (AGW port, ports offered)
            'mesh': dict(mesh) if isinstance(mesh, dict) else None,
            'telnet': _telnet(port)}


_NO_PORT = {'exists': False, 'running': False, 'device_state': '', 'retries': 0, 'device': False, 'device_name': '',
            'device_problem': '', 'probe': '', 'agw_missing': None, 'mesh': None, 'telnet': None}


@query('settings.port_live', role='admin', args={'port_id': int}, local_only=True)
def _port_live(core, port_id):
    """ the running port of the port page (state, device, probe, AGW, Meshtastic) and what the page needs of the
        other ports: Multi-CH masters, the dual port primary, the MCast port """
    if not 0 <= port_id < 1000:
        raise ValueError('port_id: 0..999')
    pm = _manager(core)
    ports = getattr(pm, 'ax25_ports', None)
    ports = ports if isinstance(ports, dict) else {}
    port = ports.get(port_id)
    row = dict(_port_row(port) if port is not None else _NO_PORT, port_id=port_id)
    masters = _call(getattr(pm, 'get_multi_ch_master_ports', None), {})
    row['masters'] = sorted(int(p) for p in (masters or {}))
    prim = _call(lambda: pm.get_dualPort_primary_PH(port_id)) if hasattr(pm, 'get_dualPort_primary_PH') else None
    prim_id = getattr(prim, 'port_id', None)
    row['dual_primary'] = int(prim_id) if prim_id is not None and prim_id != port_id else None
    srv = _call(getattr(core, 'get_mcast_server', None))
    mcast_id = _call(getattr(srv, 'get_mcast_port_id', None)) if srv is not None else None
    row['mcast_port'] = int(mcast_id) if mcast_id is not None else None
    return row


@query('settings.rx_echo', role='admin', local_only=True)
def _rx_echo(core):
    """ the RX-Echo rules as they run: ports with an echo slot, links (src, dst, calls) sorted """
    echo = getattr(_manager(core), 'rx_echo', None)
    if not isinstance(echo, dict):
        return {'ports': [], 'links': []}
    links = []
    for dst, echo_vars in list(echo.items()):
        for src, calls in list(dict(getattr(echo_vars, 'rx_ports', None) or {}).items()):
            if src != dst:
                links.append([int(src), int(dst), [str(c) for c in calls or () if c]])
    return {'ports': sorted(int(p) for p in echo), 'links': sorted(links)}


@command('settings.rx_echo_apply', role='admin', local_only=True, key='')
def _rx_echo_apply(core):
    """ the saved RX-Echo rules (rx_echo_cfg) to the running ports; rules of a port that does not run stay saved """
    from cfg.rx_echo_cfg import apply_links
    echo = getattr(_manager(core), 'rx_echo', None)
    if not isinstance(echo, dict):
        raise JobFailed('no port manager')
    apply_links(echo, _cfg().get_rx_echo_links())
