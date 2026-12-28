"""
S2 facade of the statistics hub (core/ui_port/REGISTRIEREN.md; Fern-S2 order 8 l/m, KOORDINATION>STATISTIK-63,
GUI-2>KOORDINATION-118): what the statistics window and the route audit window read from the StatisticsHub.

    query   stats.providers                       viewer    [{id, title_key, order, public, area, available,
                                                            reason}]
    query   stats.describe(provider)              viewer    the provider's views, metrics, tables (plain) or None
    query   stats.cached(kind, provider, args,    operator  {'value': the last result or None, 'pending': bool}
                 max_age=30.0 s, 0..3600)                   max_age 0: fresh data (one refresh per key at a time)
                                                            pending True: a refresh runs in the hub thread; when it
                                                            is done the event stats_ready(kind, provider) follows
                                                            (registered by DEV-Core) - then ask again
                                                            a net client: rows of a table over NET_BUDGET of the
                                                            wire bound cut (newest first), rows_total (P147)
    command stats.port_reset                      admin     clears the port statistics of the MH (PortStat_reset)
    command stats.audit_export_restart            admin     restarts the audit file export after its settings
                                                            changed (slow: stopping waits up to 2 s)

hub.cached() never blocks: the query only reads the cache and queues a refresh. Results are dataclasses of
core/statistics/types (and the route audit Suggestion) - turned into plain dicts here. args: as for hub.cached(),
except that kind 'series' takes 'query' as a dict of types.Query. Everything local_only (S3: DEV-Security).
Tk-free, Python >= 3.8.
"""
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
        'conditions': {'public_only'}, 'suggestions': {'force', 'with_hidden', 'rev'}}
QUERY_KEYS = ('metric_ids', 'start', 'end', 'resolution', 'entity_ids')
READY_EVENT = 'stats_ready'
DEPTH_MAX = 12
MAX_AGE_MIN, MAX_AGE_MAX = 0.0, 3600.0   # stats.cached max_age (s); default the hub's CACHE_MAX_AGE
WAIT_MAX_S = 120.0               # a refresh not answered by then (hub stopped) no longer blocks a new callback
NET_BUDGET = 0.75                # P147: share of queries.RESULT_MAX_BYTES the rows of a table get for a net client

_waiting = weakref.WeakKeyDictionary()   # hub -> {cache key: monotonic time the callback was handed in}
_waiting_lock = threading.Lock()


def _hub(core):
    get = getattr(core, 'get_statistics', None)
    hub = get() if callable(get) else None
    if hub is None:
        raise JobFailed('no statistics')
    return hub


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


def _net_rows(value):
    """ TW-P147-5 (live: the route audit table 120 609 connections over 99 stations; x20 475 KB, the remote window
        lost its connection): the rows of a plain table (dict with a list 'rows', the providers give them most
        important first - the route audit newest first) cut to NET_BUDGET of RESULT_MAX_BYTES, rows_total = all of
        them. Each row is measured once; only left out, never changed. Local clients get every row (export) """
    if not isinstance(value, dict) or not isinstance(value.get('rows'), list):
        return value
    from core.ui_port import wire
    from core.ui_port.queries import RESULT_MAX_BYTES
    rows = value['rows']
    budget = int(RESULT_MAX_BYTES * NET_BUDGET) - len(wire.dumps(dict(value, rows=[])).encode('utf-8'))
    kept = 0
    for row in rows:
        budget -= len(wire.dumps(row).encode('utf-8')) + 1
        if budget < 0:
            break
        kept += 1
    if kept == len(rows):
        return value
    return dict(value, rows=rows[:kept], rows_total=len(rows))


@query('stats.cached', role='operator', local_only=True, with_client=True,
       args={'kind': str, 'provider': (str, ''), 'args': (dict, {}), 'max_age': (float, CACHE_MAX_AGE)})
def _cached(core, kind, provider, args, max_age, client=None):
    """ the last result of a hub request at once: {value, pending}; pending: a refresh runs, the event
        stats_ready(kind, provider) follows when it is done (then ask again). A net client gets the rows of a big
        table cut (_net_rows, TW-P147-5) """
    if kind not in KINDS:
        raise ValueError(f'kind one of {", ".join(KINDS)}')
    if len(provider) > 64:
        raise ValueError('provider at most 64 characters')
    if not MAX_AGE_MIN <= max_age <= MAX_AGE_MAX:
        raise ValueError(f'max_age {MAX_AGE_MIN:g}..{MAX_AGE_MAX:g} s')
    # max_age 0 (fresh data after a new packet, DEV-APRS): still one refresh per key at a time (hub queue)
    value, pending = lookup(core, kind, provider, hub_args(kind, args), max_age=float(max_age))
    value = to_plain(value)
    if _from_net(core, client):
        value = _net_rows(value)
    return {'value': value, 'pending': bool(pending)}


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
