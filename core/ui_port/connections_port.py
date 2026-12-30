"""
S2 (Fern-GUI), KOORDINATION>CORE-100 (GUI-177): the connections of the side tab 'Connects'.

    snapshot connections   [row] one row per connection, sorted by channel (then the oldest first), including every connection on
                           channel 0 (CORE-53: many at once - the uplink of a local link, one not yet assigned).
                           channels / channel_states hold one entry per channel and so at most one of them.

A row: {'key', 'ch', 'to_call', 'my_call', 'port_id', 'typ', 'link', 'digi', 'bell', 'conn_start'}
    key         str: '<ch>' for a channel > 0, '<ch>:<n>' for channel 0 (and a second one on a channel), n stable
                while the connection lives
    typ         as the table shows it: cli_type, 'Task: FWD' for a forward box, 'DIGI <call>' for a digipeated
                link (CLI_TYP_DIGI without its call), 'PIPE' for a pipe
    link        NET/ROM L4 session or local link (the icon of the row, gui conn_icons.is_link)
    digi        a digipeater link (conn.is_link)
    conn_start  epoch seconds: the window counts the duration itself, so the row does not change every second

No addresses (AXIP host / port stay out); operator and local only. Tk-free (Python >= 3.8).
"""
import itertools

from core.ui_port.chan_port import _epoch, _int
from core.ui_port.queries import snapshot

CONNECTIONS_REFRESH_S = 1.0

_KEY_N = itertools.count(1)
_KEYS = {}      # id(conn) -> (conn, n): the key of a channel 0 row stays the same while the connection lives.
                # By id, not by weak reference: a connection need not be hashable (the old fallback to id(conn)
                # sorted rows by memory address - CORE-101). Rebuilt each round with the living ones only.


def _numbers(conns) -> dict:
    """ id(conn) -> n for the connections of this round; a new one gets the next number """
    global _KEYS
    keys = {}
    for conn in conns:
        old = _KEYS.get(id(conn))
        keys[id(conn)] = (conn, old[1] if old is not None and old[0] is conn else next(_KEY_N))
    _KEYS = keys
    return {k: n for k, (_c, n) in keys.items()}


def _all(core) -> list:
    every = getattr(getattr(core, 'connection_manager', None), 'all_connections', None)
    got = every() if callable(every) else None
    if isinstance(got, (list, tuple)):
        return [c for c in got if c is not None]
    return [c for c in core.get_all_connections().values() if c is not None]


def _typ(conn) -> str:
    from cfg.constant import CLI_TYP_BOX, CLI_TYP_TASK_FWD, CLI_TYP_DIGI, CLI_TYP_PIPE
    typ = str(getattr(conn, 'cli_type', '') or '')
    if typ == CLI_TYP_BOX:
        from cfg.popt_config import POPT_CFG
        try:
            if POPT_CFG.get_BBS_FWD_cfg(str(getattr(conn, 'to_call_str', '')).split('-')[0]):
                typ = CLI_TYP_TASK_FWD
        except Exception:
            pass                        # no forward config readable: the box as it is
    if getattr(conn, 'is_link', False) is True:
        other = getattr(getattr(conn, 'LINK_Connection', None), 'to_call_str', None)
        typ = f'DIGI {other}' if isinstance(other, str) else CLI_TYP_DIGI
    if getattr(conn, 'pipe', None) is not None:
        typ = CLI_TYP_PIPE
    return typ


def connection_row(conn, key: str, ch: int) -> dict:
    return {
        'key': key, 'ch': ch,
        'to_call': str(getattr(conn, 'to_call_str', '') or ''),
        'my_call': str(getattr(conn, 'my_call_str', '') or ''),
        'port_id': _int(getattr(conn, 'port_id', 0)),
        'typ': _typ(conn),
        'link': hasattr(conn, 'circuit'),
        # KOORDINATION>GUI-314 (PRIO 118 b): the L2 connection of a node interlink (NET/ROM, INP, FlexNet)
        'router': getattr(conn, 'l3_link', None) is not None and not hasattr(conn, 'circuit'),
        'digi': getattr(conn, 'is_link', False) is True,
        'bell': bool(getattr(conn, 'noty_bell', False)),
        'conn_start': _epoch(getattr(conn, 'time_start', None)),
    }


@snapshot('connections', role='operator', dirty_on=('channel_changed',), refresh_s=CONNECTIONS_REFRESH_S,
          local_only=True)
def _connections(core):
    """ [row] of every connection, also the many on channel 0: key, ch, to_call, my_call, port_id, typ (as the
        side tab shows it), link, router, digi, bell, conn_start (epoch); sorted by channel, then the oldest first """
    rows, used = [], set()
    conns = _all(core)
    numbers = _numbers(conns)
    for conn in conns:
        ch = max(_int(getattr(conn, 'ch_index', 0) or 0), 0)
        n = 0 if ch > 0 and ch not in used else numbers[id(conn)]
        used.add(ch)
        rows.append((ch, n, connection_row(conn, f'{ch}:{n}' if n else str(ch), ch)))
    rows.sort(key=lambda r: (r[0], r[1]))            # by channel, then the oldest row first
    return [row for _ch, _n, row in rows]
