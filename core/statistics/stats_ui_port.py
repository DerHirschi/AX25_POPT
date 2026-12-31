"""
S2 facade of the statistics hub (core/ui_port/REGISTRIEREN.md; Fern-S2 order 8 l/m, KOORDINATION>STATISTIK-63,
GUI-2>KOORDINATION-118): what the statistics window and the route audit window read from the StatisticsHub.

    query   stats.providers                       viewer    [{id, title_key, order, public, area, available,
                                                            reason}]
    query   stats.describe(provider)              viewer    the provider's views, metrics, tables (plain) or None
    query   stats.cached(kind, provider, args,    operator  {'value': the last result or None, 'pending': bool}
                 max_age=30.0 s, 0..3600,                   max_age 0: fresh data (one refresh per key at a time)
                 offset=0)
                                                            pending True: a refresh runs in the hub thread; when it
                                                            is done the event stats_ready(kind, provider) follows
                                                            (registered by DEV-Core) - then ask again
                                                            a net client (P147, one way, bound net_fit()): a series
                                                            too big is asked again one resolution coarser
                                                            ('coarsened_from'); the long list (rows of a table -
                                                            newest first -, the entity list, the series) is cut,
                                                            the answer has 'more': {offset, total} (ask again with
                                                            offset), a table also rows_total; nothing to cut and
                                                            still too big: a clean refusal. Local: everything
                                                            R83 point 6: the providers give hosts plain; a net
                                                            client without standing (admin on TLS / loopback,
                                                            net_mask.plain_ok) gets the address columns of a
                                                            table (column id 'host', leaks.ADDR_KEY) as '***',
                                                            an event's 'host' argument through the answer's
                                                            redaction
    command stats.port_reset                      admin     clears the port statistics of the MH (PortStat_reset)
    command stats.audit_export_restart            admin     restarts the audit file export after its settings
                                                            changed (slow: stopping waits up to 2 s)

hub.cached() never blocks: the query only reads the cache and queues a refresh. Results are dataclasses of
core/statistics/types (and the route audit Suggestion) - turned into plain dicts here. args: as for hub.cached(),
except that kind 'series' takes 'query' as a dict of types.Query. Everything local_only (S3: DEV-Security).
Tk-free, Python >= 3.8.
"""
import collections
import dataclasses
import datetime
import enum
import threading
import time
import weakref

from core.statistics.hub import CACHE_MAX_AGE
from core.ui_port.commands import command
from core.ui_port.jobs import JobFailed
from core.ui_port.queries import query

KINDS = ('series', 'table', 'kpis', 'events', 'entities', 'snapshot', 'audit', 'routes', 'route_detail',
         'conditions', 'suggestions')
ARGS = {'series': {'query'}, 'table': {'table_id', 'start', 'end', 'entity_ids', 'limit'},
        'kpis': {'start', 'end', 'public_only'}, 'events': {'start', 'end', 'kinds', 'public_only'},
        'entities': {'entity_type', 'start', 'end'}, 'snapshot': set(), 'audit': {'start', 'end'},
        'routes': {'start', 'end', 'filters'}, 'route_detail': {'route_id', 'start', 'end'},
        'conditions': {'public_only'}, 'suggestions': {'force', 'with_hidden', 'with_resolved', 'rev'}}
QUERY_KEYS = ('metric_ids', 'start', 'end', 'resolution', 'entity_ids')
READY_EVENT = 'stats_ready'
DEPTH_MAX = 12
MAX_AGE_MIN, MAX_AGE_MAX = 0.0, 3600.0   # stats.cached max_age (s); default the hub's CACHE_MAX_AGE
WAIT_MAX_S = 120.0               # a refresh not answered by then (hub stopped) no longer blocks a new callback
NET_BUDGET = 0.75                # P147: share of queries.RESULT_MAX_BYTES an answer to a net client may use
OFFSET_MAX = 10 ** 6
MEMO_MAX = 32

_waiting = weakref.WeakKeyDictionary()   # hub -> {cache key: monotonic time the callback was handed in}
_waiting_lock = threading.Lock()


def _hub(core):
    get = getattr(core, 'get_statistics', None)
    hub = get() if callable(get) else None
    if hub is None:
        raise JobFailed('no statistics')
    return hub


_SCALARS = frozenset((type(None), bool, int, float, str))


def to_plain(value, _depth: int = 0):
    """ results of the hub as plain data: dataclasses -> dicts, tuples/sets -> lists, datetimes -> epoch, enums ->
        their value, dict keys str (int kept) """
    if _depth > DEPTH_MAX:
        raise ValueError('result nested too deep')
    if value is None or type(value) in (bool, int, float, str):
        return value
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        value = {f.name: getattr(value, f.name) for f in dataclasses.fields(value)}
    if isinstance(value, enum.Enum):
        return to_plain(value.value, _depth + 1)
    if isinstance(value, datetime.datetime):
        return value.timestamp()
    if isinstance(value, dict):
        return {(k if type(k) in (int, str) else str(k)): to_plain(v, _depth + 1) for k, v in value.items()}
    if isinstance(value, (list, tuple, set, frozenset)):
        if type(value) in (list, tuple) and all(type(v) in _SCALARS for v in value):
            return list(value)              # R77: the values of a series at once (x20: 1 M calls, 0.6 s)
        return [to_plain(v, _depth + 1) for v in value]
    if isinstance(value, (bytes, bytearray)):
        return bytes(value).hex()
    return str(value)


def hub_args(kind: str, args: dict) -> dict:
    """ the arguments of hub.cached() from plain ones; unknown keys: ValueError """
    extra = set(args) - ARGS[kind]
    if extra:
        raise ValueError(f'{kind}: unknown arguments {", ".join(sorted(extra))}')
    out = dict(args)
    if kind == 'series':
        from core.statistics.types import Query
        raw = args.get('query')
        if not isinstance(raw, dict) or not isinstance(raw.get('metric_ids'), list):
            raise ValueError('series: query {metric_ids, start, end, resolution, entity_ids} needed')
        if set(raw) - set(QUERY_KEYS):
            raise ValueError('series: unknown query keys')
        try:
            out['query'] = Query(**raw)
        except TypeError as ex:
            raise ValueError(f'series: {ex}') from None
    return out


def lookup(core, kind: str, provider: str, hargs: dict, max_age=None):
    """ hub.lookup() without waiting: (last result or None, pending). pending: a refresh runs and the event
        stats_ready(kind, provider) follows when it is done - one callback per running refresh, asking again
        while it runs adds none (review DEV-Core). Also used by core/route_audit/ui_port.py. """
    hub = _hub(core)
    events = getattr(core, 'ui_events', None)
    key = hub._cache_key(kind, provider, hargs)
    now = time.monotonic()
    with _waiting_lock:
        keys = _waiting.setdefault(hub, {})
        handed = keys.get(key)
        first = handed is None or now - handed > WAIT_MAX_S
        if first:
            keys[key] = now

    def ready(_result):          # hub thread; publish never blocks or raises
        with _waiting_lock:
            _waiting.get(hub, {}).pop(key, None)
        if events is not None:
            events.publish(READY_EVENT, kind=kind, provider=provider)
    extra = {} if max_age is None else {'max_age': max_age}
    value, pending = hub.lookup(kind, provider, callback=ready if first else None, **extra, **hargs)
    if first and not pending:    # fresh hit: the hub never calls ready
        with _waiting_lock:
            _waiting.get(hub, {}).pop(key, None)
    return value, bool(pending)


@query('stats.providers', role='viewer', local_only=True, args={})
def _providers(core):
    """ the statistics and route audit providers: [{id, title_key, order, public, area, available, reason}] """
    return to_plain(_hub(core).providers())


@query('stats.describe', role='viewer', local_only=True, args={'provider': str})
def _describe(core, provider):
    """ views, metrics and tables of one provider (plain), None for an unknown one """
    if not provider or len(provider) > 64:
        raise ValueError('provider 1..64 characters')
    return to_plain(_hub(core).describe(provider))


def _from_net(core, client) -> bool:
    """ the asking client is not in this process; an id the registry does not know counts as net (fail-closed) """
    if client is None:
        return False
    from core.ui_port.clients import registry
    rec = registry(core).get(client)
    return getattr(rec, 'origin', 'net') != 'local'


def net_fit() -> int:
    """ the bytes an answer to a net client may have (the wire form of the value) """
    from core.ui_port.queries import RESULT_MAX_BYTES
    return int(RESULT_MAX_BYTES * NET_BUDGET)


def wire_bytes(value) -> int:
    from core.ui_port import wire
    return len(wire.dumps(value).encode('utf-8'))


_memo = collections.OrderedDict()      # id(hub result) -> (result, plain, bytes): the window polls every 0.1 s
_memo_lock = threading.Lock()


def _plain_memo(value, sized: bool):
    """ [result, plain, bytes or None], kept per result object (the hub keeps the object while it is cached;
        R77: the window polls the open requests, x20 0.6 s of to_plain each first picture) """
    with _memo_lock:
        hit = _memo.get(id(value))
        if hit is not None and hit[0] is value:
            _memo.move_to_end(id(value))
            entry = hit
        else:
            entry = None
    if entry is None:
        entry = [value, to_plain(value), None]
        with _memo_lock:
            _memo[id(value)] = entry
            while len(_memo) > MEMO_MAX:
                _memo.popitem(last=False)
    if sized and entry[2] is None:
        entry[2] = wire_bytes(entry[1])
    return entry


def plain_of(value):
    """ to_plain(value), kept per result object. Shared: only read it (the cuts build new containers, the
        facade's from_plain builds new objects) """
    return None if value is None else _plain_memo(value, False)[1]


def plain_sized(value):
    """ (to_plain(value), wire bytes), kept per result object """
    entry = _plain_memo(value, True)
    return entry[1], entry[2]


def _list_of(value):
    """ (list, key) of the long list of a plain result: entities a list, a table 'rows', a series set 'series' """
    if isinstance(value, list):
        return value, None
    if isinstance(value, dict):
        for key in ('rows', 'series'):
            if isinstance(value.get(key), list):
                return value[key], key
    return None, None


def net_cut(value, offset=0, size=None):
    """ TW-P147-5 (live: the route audit table 120 609 connections over 99 stations; x20 475 KB, the remote window
        lost its connection): (value, more) - the items of the long list from offset on that fit into net_fit()
        (the providers give them most important first - the route audit newest first). Each item is measured once;
        only left out, never changed. more {offset, total} when items are left; a cut table also rows_total """
    items, key = _list_of(value)
    if items is None:
        return value, None
    total = len(items)
    offset = max(0, min(int(offset), total))
    if offset == 0 and (size if size is not None else wire_bytes(value)) <= net_fit():
        return value, None

    def with_items(part):
        if key is None:
            return part
        out = dict(value, **{key: part})
        if key == 'rows':
            out['rows_total'] = total
        return out
    budget = net_fit() - wire_bytes(with_items([]))
    end = offset
    for item in items[offset:]:
        budget -= wire_bytes(item) + 1
        if budget < 0:
            break
        end += 1
    if end == offset < total:               # one item alone over the bound: paging would never move on
        raise JobFailed('stats.cached: one entry too large')
    shown = with_items(items[offset:end])
    return shown, ({'offset': end, 'total': total} if end < total else None)


def host_columns(core, provider: str, table_id) -> list:
    """ indexes of the address columns of a table (column id an address key: 'host'), from the provider's
    TableDef; [] for a table it does not declare """
    from core.ui_port.leaks import ADDR_KEY
    describe = getattr(_hub(core), 'describe', None)
    desc = (describe(provider) if callable(describe) else None) or {}
    for tdef in desc.get('tables') or []:
        if isinstance(tdef, dict) and tdef.get('id') == table_id:
            return [i for i, col in enumerate(tdef.get('columns') or [])
                    if isinstance(col, dict) and ADDR_KEY.search(str(col.get('id') or ''))]
    return []


def mask_columns(plain, cols):
    """ a plain table with the cells of cols '***' (an empty cell stays empty: 'no host'); new containers,
    the memo's plain stays as it is """
    if not cols or not isinstance(plain, dict) or not isinstance(plain.get('rows'), list):
        return plain
    from core.ui_port.leaks import REDACTED

    def row_of(row):
        if not isinstance(row, list):
            return row
        return [REDACTED if i in cols and cell not in (None, '') else cell for i, cell in enumerate(row)]
    return dict(plain, rows=[row_of(r) for r in plain['rows']])


def _plain_ok(core, client) -> bool:
    from core.security.net_mask import plain_ok
    return plain_ok(core, client)


def _net_rows(value):
    """ the first part of net_cut (route audit window, TW-P147-5/-8) """
    return net_cut(value)[0]


def _coarser(kind: str, provider: str, hargs: dict, plain, core, max_age):
    """ a series too big for a net client: the same query one resolution coarser (day at most).
        (plain, size, pending) """
    from core.statistics.types import RESOLUTIONS
    first = plain.get('resolution') if isinstance(plain, dict) else None
    res, size = first, None
    while res in RESOLUTIONS[:-1]:
        res = RESOLUTIONS[RESOLUTIONS.index(res) + 1]
        args2 = dict(hargs, query=dataclasses.replace(hargs['query'], resolution=res))
        value, _pending = lookup(core, kind, provider, args2, max_age=max_age)
        if value is None:
            return None, None, True
        plain, size = plain_sized(value)
        if size <= net_fit():
            break
    if isinstance(plain, dict) and first and plain.get('resolution') != first:
        plain = dict(plain, coarsened_from=first)
        size = None
    return plain, size, False


@query('stats.cached', role='operator', local_only=True, with_client=True,
       args={'kind': str, 'provider': (str, ''), 'args': (dict, {}), 'max_age': (float, CACHE_MAX_AGE),
             'offset': (int, 0)})
def _cached(core, kind, provider, args, max_age, offset=0, client=None):
    """ the last result of a hub request at once: {value, pending}; pending: a refresh runs, the event
        stats_ready(kind, provider) follows when it is done (then ask again). A net client gets at most net_fit()
        bytes: a series coarser, the long list cut with 'more' (TW-P147-5) """
    if kind not in KINDS:
        raise ValueError(f'kind one of {", ".join(KINDS)}')
    if len(provider) > 64:
        raise ValueError('provider too long')
    if not MAX_AGE_MIN <= max_age <= MAX_AGE_MAX:
        raise ValueError(f'max_age {MAX_AGE_MIN:g}..{MAX_AGE_MAX:g} s')
    if not 0 <= offset <= OFFSET_MAX:
        raise ValueError(f'offset 0..{OFFSET_MAX}')
    # max_age 0 (fresh data after a new packet, DEV-APRS): still one refresh per key at a time (hub queue)
    hargs = hub_args(kind, args)
    value, pending = lookup(core, kind, provider, hargs, max_age=float(max_age))
    if value is None or not _from_net(core, client):
        return {'value': plain_of(value), 'pending': bool(pending)}
    plain, size = plain_sized(value)
    if kind == 'table' and not _plain_ok(core, client):        # point 6: hosts '***' without standing
        cols = host_columns(core, provider, hargs.get('table_id'))
        if cols:
            plain, size = mask_columns(plain, cols), None
    if kind == 'series' and size > net_fit() and getattr(hargs.get('query'), 'resolution', '') != 'day':
        plain, size, waiting = _coarser(kind, provider, hargs, plain, core, float(max_age))
        if waiting:                         # the coarser one is on its way: stats_ready follows, ask again
            return {'value': None, 'pending': True}
    plain, more = net_cut(plain, offset, size=size)
    if more is None and wire_bytes(plain) > net_fit():     # nothing to cut (audit, snapshot, ...): a clean no
        raise JobFailed(f'stats.cached {kind}: result too large, choose a shorter range')
    out = {'value': plain, 'pending': bool(pending)}
    if more is not None:
        out['more'] = more
    return out


@command('stats.port_reset', role='admin', local_only=True, args={}, key='')
def _port_reset(core):
    """ clears the port statistics of the MH (MH.PortStat_reset) """
    get = getattr(core, 'get_mh', None)
    mh = get() if callable(get) else None
    if mh is None or not callable(getattr(mh, 'PortStat_reset', None)):
        raise JobFailed('no MH list')
    mh.PortStat_reset()


@command('stats.audit_export_restart', role='admin', slow=True, local_only=True, args={}, key='')
def _audit_export_restart(core):
    """ stops the audit file export and starts it again as configured; none running afterwards (export off)
        is no error """
    _hub(core).restart_audit_export()
