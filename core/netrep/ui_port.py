"""
NETX S2 (bbs_netx.md 3.4, 6.4): the report store in the facade, for admin, also over the remote GUI (released
SECURITY>BBS-105 after SECURITY>PLAN-PROTOKOLL-1: the reports hold calls, numbers and H addresses only - the
positive list of POPT-STATUS; every answer paged well below the 256 KiB of fern_gui.md).

    query   netrep.list   {offset, limit}        {'stations': [...], 'total', 'next', 'truncated', 'reader', 'netx'}
    query   netrep.get    {call, kind, period}   one report or None (kind status_m / status_w / netx_routes /
                                                 netx_links; a NETX run: data.complete, data.delta, data.base)

Over the network (BBS-105 condition) the data of other stations goes through an address check of the VALUES on
top of the facade's key redaction (leaks.redact_result): every comma separated part that looks like an IPv4 /
IPv6 address, or like a host name and is no H address (upper case labels of A-Z 0-9 #, a continent at the end),
becomes '***'. A client the registry does not know counts as remote (fail closed). Locally the answer is as stored.

Read only, in the worker thread (slow: SQLite). Tk-free.
"""
import re

from core.netrep.store import PAGE_MAX
from core.ui_port import leaks
from core.ui_port.queries import query

MASK = leaks.REDACTED
# an H address or region: DEU.EU, MD2BBS.#AB.DEU.EU (spilt_regio forms); the host name pattern of leaks matches
# those as well, so only what is not of this form is masked
H_ADDR = re.compile(r'^[A-Z0-9#]{1,12}(\.[A-Z0-9#]{1,12})*\.(EU|NA|SA|AS|AF|OC|WW)\Z')


def _part(text: str) -> str:
    found = {why for _p, why in leaks._scan_str('', text)}
    if found & {'IPv4 address', 'IPv6 address'}:
        return MASK
    if 'host name' in found and not H_ADDR.match(text.strip()):
        return MASK
    return text


def mask_addresses(value):
    """ the answer for a remote client: address-like values (also inside comma lists) '***' """
    if isinstance(value, dict):
        return {k: mask_addresses(v) for k, v in value.items()}
    if isinstance(value, list):
        return [mask_addresses(v) for v in value]
    if isinstance(value, str):
        return ','.join(_part(p) for p in value.split(','))
    return value


def _remote(core, client) -> bool:
    from core.ui_port import net_chan
    rec = net_chan.client_rec(core, client)
    return rec is None or getattr(rec, 'origin', '') != 'local'


def masked_for(core, client, value):
    """ the answer for this client: address values masked unless it is a local client or a remote admin with
    standing (KOORDINATION R83 point 6: plain locally and for an admin on TLS / loopback - secret_gate.standing,
    net_mask.plain_ok - else masked; also bbs.mailsrv_state, KOORDINATION>BBS-226) """
    if not _remote(core, client):
        return value
    from core.security.net_mask import plain_ok
    return value if plain_ok(core, client) else mask_addresses(value)


_out = masked_for


def _reader_state(core):
    get_bbs = getattr(core, 'get_bbs', None)
    bbs = get_bbs() if callable(get_bbs) else None
    reader = getattr(bbs, '__dict__', {}).get('_status_reader') if bbs is not None else None
    return reader.state() if reader is not None else None


def _netx_state(core):
    """ the counts of the NETX reader (bbs_netx_reader.RESULTS) or None before the first NETX mail """
    get_bbs = getattr(core, 'get_bbs', None)
    bbs = get_bbs() if callable(get_bbs) else None
    reader = getattr(bbs, '__dict__', {}).get('_netx_reader') if bbs is not None else None
    return dict(reader.counts) if reader is not None else None


@query('netrep.list', role='admin', local_only=False, slow=True, with_client=True,
       args={'offset': (int, 0), 'limit': (int, PAGE_MAX)})
def _list(core, client, offset, limit):
    """ one page of the stations of the report store (calls, numbers, H addresses) and the reader state """
    from core.netrep.store import get_store
    out = get_store().list(offset, limit)
    out['reader'] = _reader_state(core)
    out['netx'] = _netx_state(core)
    return _out(core, client, out)


@query('netrep.get', role='admin', local_only=False, slow=True, with_client=True,
       args={'call': str, 'kind': (str, 'status_m'), 'period': (str, '')})
def _get(core, client, call, kind, period):
    """ one stored report of a station (the newest of the kind, or of one period); None if there is none """
    from core.netrep.store import get_store
    return _out(core, client, get_store().get(call, kind, period))
