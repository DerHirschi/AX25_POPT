"""
PRIO 122 S1 (doc/protokolle/bbs_netx.md 3.7, N9): UDB GET only over Telnet or AXIP - the whole public user DB as a
file is too heavy for pure AX.25.

    allowed  the connection to the box came in on a port of type TELNET (Telnet over IP over AX.25 too) or AXIP
    refused  KISS / AX.25 radio and every other port type; a NET/ROM circuit, even over an AXIP neighbour (N9);
             AXIP with via calls (a digi at the AXIP partner may go on over radio, N9 strict, KOORDINATION>
             USERDB-98); unknown (no port, a chain that cannot be followed)
    local    a local link (user -> own node -> box) counts by the first connection of the chain: the node's side of
             the link and the connection linked to it (the user's), at most LOCAL_HOPS links

Tk-free, no imports of the port or link code (reads attributes only, a fake does in tests).
"""
ALLOWED_TYPES = ('TELNET', 'AXIP')
LOCAL_HOPS = 4
REFUSED = 'UDB GET: only over Telnet or AXIP'


def _is_local(conn) -> bool:
    fnc = getattr(conn, 'is_local_link', None)
    try:
        return bool(fnc()) if callable(fnc) else False
    except Exception:       # noqa: BLE001 - a link half gone: unknown, refused below
        return False


NETROM_CLASSES = ('NetRomL4Session', 'LocalLinkSession')


def _is_netrom(conn) -> bool:
    if any(cls.__name__ in NETROM_CLASSES for cls in type(conn).__mro__):
        return True                     # a session made without uid (tests, half built) is still NET/ROM
    return str(getattr(conn, 'uid', '') or '').startswith(('NR-', 'LL'))


def _has_via(conn) -> bool:
    for name in ('via_calls', 'digi_calls'):
        value = getattr(conn, name, None)
        if value:
            return True
    return False


def first_connection(conn):
    """ the connection that came in from outside; None if a local link cannot be followed """
    for _hop in range(LOCAL_HOPS + 1):
        if conn is None:
            return None
        if not _is_local(conn):
            return conn
        wire = getattr(conn, '_wire', None)                 # the node's side of the local link
        conn = getattr(wire, 'LINK_Connection', None)       # the connection the node linked to it (the user's)
    return None


def port_kind(conn) -> str:
    """ 'TELNET', 'AXIP', 'NETROM', another port type or '' (unknown) of the first connection """
    first = first_connection(conn)
    if first is None:
        return ''
    if _is_netrom(first):
        return 'NETROM'
    port = getattr(first, 'own_port', None)
    kind = str(getattr(port, 'port_typ', '') or '').strip().upper()
    if kind == 'AXIP' and _has_via(first):
        return 'AXIP-VIA'
    return kind


def udb_get_allowed(conn) -> bool:
    return port_kind(conn) in ALLOWED_TYPES
