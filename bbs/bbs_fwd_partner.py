"""
Is a connection really our forward partner? (Rights review L7)

The partner config (fwd_bbs_cfg, key = base call) names the exact call (dest_call, SSID included)
and the way (port_id, AXIP address). Before, any SSID of the base call over any way (port, Telnet,
NET/ROM L4, AXIP) got a forward session, skipped the BBS login and could feed in mails.

Rules for an INCOMING connection (our own outgoing forward is not checked here):
- call with SSID exactly as dest_call (no SSID = SSID 0);
- radio port: the configured port_id;
- AXIP: the configured port_id and the configured address (an AXIP partner without address is
  refused: any IP could claim the call);
- NET/ROM L4 circuit: only if the partner config allows it (fwd_in_l4, off by default);
- Telnet and the local link: never.
Pure module, no Tk.
"""
WAY_PORT   = 'PORT'
WAY_AXIP   = 'AXIP'
WAY_TELNET = 'TELNET'
WAY_L4     = 'L4'
WAY_LOCAL  = 'LOCAL'


def norm_call(call) -> str:
    call = str(call or '').strip().upper()
    if call.endswith('-0'):
        call = call[:-2]
    return call


def base_call(call) -> str:
    return norm_call(call).split('-')[0]


def _is_l4_session(conn) -> bool:
    for cls in type(conn).__mro__:
        if cls.__name__ in ('NetRomL4Session', 'LocalLinkSession'):
            return True
    return False


def _same_host(cfg_host: str, conn_host: str) -> bool:
    """ The configured AXIP address (IP or host name) against the IP of the connection. """
    if not cfg_host or not conn_host:
        return False
    if cfg_host == conn_host:
        return True
    import ipaddress
    try:
        ipaddress.ip_address(cfg_host)
        return False                    # an IP that differs
    except ValueError:
        pass
    import socket
    try:
        infos = socket.getaddrinfo(cfg_host, None)
    except (OSError, UnicodeError):
        return False
    return conn_host in {info[4][0] for info in infos}


def conn_way(conn) -> str:
    check = getattr(conn, 'is_local_link', None)
    try:
        if callable(check) and check() is True:
            return WAY_LOCAL
    except Exception:
        pass
    # NET/ROM L4: not only by the circuit (it can still be missing while the session is built)
    if getattr(conn, 'circuit', None) is not None or _is_l4_session(conn):
        return WAY_L4
    port = getattr(conn, 'own_port', None)
    if getattr(port, 'port_kind', '') == 'TELNET':
        return WAY_TELNET
    if str(getattr(port, 'port_typ', '') or '').upper() == 'AXIP':
        return WAY_AXIP
    return WAY_PORT


def partner_cfg(fwd_cfgs: dict, call: str) -> dict:
    """ The config of the partner with this base call or {}. """
    return dict((fwd_cfgs or {}).get(base_call(call), {}) or {})


def why_not_partner(cfg: dict, conn) -> str:
    """ '' if the connection matches the partner config, else a short reason (for the log). """
    if not cfg:
        return 'no partner'
    dest = norm_call(cfg.get('dest_call', ''))
    call = norm_call(getattr(conn, 'to_call_str', ''))
    if not dest or call != dest:
        return f'call {call} is not {dest}'
    way = conn_way(conn)
    if way in (WAY_TELNET, WAY_LOCAL):
        return f'way {way}'
    if way == WAY_L4:
        return '' if cfg.get('fwd_in_l4', False) else 'way L4 not allowed'
    try:
        port_ok = int(getattr(conn, 'port_id', -1)) == int(cfg.get('port_id', -2))
    except (TypeError, ValueError):
        port_ok = False
    if not port_ok:
        return f'port {getattr(conn, "port_id", "?")}'
    if way == WAY_AXIP:
        host = str((cfg.get('axip_add') or ('', 0))[0] or '')
        conn_host = str((getattr(conn, 'axip_add', None) or ('', 0))[0] or '')
        if not host:
            return 'AXIP partner without address'
        if not _same_host(host, conn_host):
            return 'AXIP address'
    return ''


def is_partner_conn(fwd_cfgs: dict, conn) -> bool:
    return not why_not_partner(partner_cfg(fwd_cfgs, getattr(conn, 'to_call_str', '')), conn)
