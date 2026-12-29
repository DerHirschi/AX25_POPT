"""
NETX S2 (bbs_netx.md 3.4, 6.4): the report store in the facade, for admin. Planned for the remote GUI too
(SECURITY>PLAN-PROTOKOLL-1: the reports hold calls, numbers and H addresses only - the positive list of
POPT-STATUS; every answer paged well below the 256 KiB of fern_gui.md), but registered local only until DEV-Security
releases the two names for the network (core/ui_port/REGISTRIEREN.md 2: local_only=True for everything new).

    query   netrep.list   {offset, limit}        {'stations': [...], 'total', 'next', 'truncated', 'reader'}
    query   netrep.get    {call, kind, period}   one report or None (kind status_m / status_w)

Read only, in the worker thread (slow: SQLite). Tk-free.
"""
from core.ui_port.queries import query
from core.netrep.store import PAGE_MAX


def _reader_state(core):
    get_bbs = getattr(core, 'get_bbs', None)
    bbs = get_bbs() if callable(get_bbs) else None
    reader = getattr(bbs, '__dict__', {}).get('_status_reader') if bbs is not None else None
    return reader.state() if reader is not None else None


@query('netrep.list', role='admin', local_only=True, slow=True, args={'offset': (int, 0), 'limit': (int, PAGE_MAX)})
def _list(core, offset, limit):
    """ one page of the stations of the report store (calls, numbers, H addresses) and the reader state """
    from core.netrep.store import get_store
    out = get_store().list(offset, limit)
    out['reader'] = _reader_state(core)
    return out


@query('netrep.get', role='admin', local_only=True, slow=True,
       args={'call': str, 'kind': (str, 'status_m'), 'period': (str, '')})
def _get(core, call, kind, period):
    """ one stored report of a station (the newest of the kind, or of one period); None if there is none """
    from core.netrep.store import get_store
    return get_store().get(call, kind, period)
