"""Test dummy (KOORDINATION>APRS-48): the query stats.cached of DEV-Statistik as on feature/statistik-fern-s2
(core/statistics/stats_ui_port.py, 4e8e48750 + max_age 7629c5b3a) - signature, answer and event - over the base's
real StatisticsHub, registered only for one test (the real one comes with R54). Tk-free.

    stats.cached(kind, provider='', args={}, max_age=30.0) -> {'value': plain result or None, 'pending': bool}
    pending True: a refresh runs in the hub thread; when it is done the event stats_ready(kind, provider) follows
    (core.ui_events.publish; recorded in READY for tests that route it to the window themselves)

    register(test)                   in setUp: registered until the test's cleanup
"""
import dataclasses
import datetime
import threading

from core.ui_port.queries import QUERIES, query

READY = []                      # (kind, provider) of every stats_ready, in the hub thread's order
_lock = threading.Lock()
KINDS = ('series', 'table')     # what the WX window asks
ARGS = {'series': {'query'}, 'table': {'table_id', 'start', 'end', 'entity_ids', 'limit'}}


def to_plain(value):
    if value is None or type(value) in (bool, int, float, str):
        return value
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        value = {f.name: getattr(value, f.name) for f in dataclasses.fields(value)}
    if isinstance(value, datetime.datetime):
        return value.timestamp()
    if isinstance(value, dict):
        return {str(k): to_plain(v) for k, v in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [to_plain(v) for v in value]
    return str(value)


def _cached(core, kind, provider, args, max_age, offset=0):
    """ dummy of stats.cached (see the module text) """
    from core.statistics.types import Query
    if kind not in KINDS:
        raise ValueError(f'kind one of {", ".join(KINDS)}')
    if not 0 <= float(max_age) <= 3600:
        raise ValueError('max_age 0..3600')
    if set(args) - ARGS[kind]:
        raise ValueError(f'{kind}: unknown arguments')
    hargs = dict(args)
    if kind == 'series':
        hargs['query'] = Query(**args['query'])
    hub = core.get_statistics()
    events = getattr(core, 'ui_events', None)

    def ready(_result):
        with _lock:
            READY.append((kind, provider))
        if events is not None:
            events.publish('stats_ready', kind=kind, provider=provider)
    value, pending = hub.lookup(kind, provider, callback=ready, max_age=float(max_age), **hargs)
    return {'value': to_plain(value), 'pending': bool(pending)}


SPEC = {'kind': str, 'provider': (str, ''), 'args': (dict, {}), 'max_age': (float, 30.0), 'offset': (int, 0)}


def register(test):
    """ the dummy as stats.cached for this test only, also where the real one is registered already (R54: once any
    test imported core/statistics/stats_ui_port): put back in the cleanup. Every test starts with an empty READY,
    whatever ran before it (KOORDINATION>APRS-49) """
    real = QUERIES.pop('stats.cached', None)

    def restore():
        QUERIES.pop('stats.cached', None)
        if real is not None:
            QUERIES['stats.cached'] = real
    try:
        query('stats.cached', role='operator', local_only=True, args=dict(SPEC))(_cached)
    except Exception:
        restore()
        raise
    test.addCleanup(restore)
    with _lock:
        READY.clear()
