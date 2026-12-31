"""
The statistics window's view of the StatisticsHub through the S2 facade (Fern-S2 order 8 l/m, KOORDINATION>GUI-2-62;
names and fields from DEV-Statistik, STATISTIK>GUI-2-4/5, core/statistics/stats_ui_port.py).

FacadeHub offers what the window and its model use of the hub - providers(), describe(), cached(kind, provider,
callback, **args), restart_audit_export() - and asks stats.providers, stats.describe and stats.cached instead. The
plain answers become the types of core/statistics/types again (from_plain), so the panels need no change.

stats.cached answers at once {value, pending}. pending: a refresh runs in the hub thread. The window learns that it
is done from the event stats_ready (DEV-Core, STATISTIK>CORE-20) or, as long as that is not there, by asking again:
poll() (Tk thread, from the window's poll) asks for the open requests every POLL_S and hands the value to their
callback once it is no longer pending. Tk-free, Python >= 3.8.

S3.4b point 3: stats.providers and stats.describe are kept (gui/guiMain/ui_query_cache.QueryCache) - the model reads
them on every view change. The event stats_ready makes them invalid and asks again at once over query_async (S3.4c,
when the hub has an owner to reach the client's collector through); MAX_AGE_S is only the fall-back.
R68 (DEV-GUI, PRIO 98 rest): with an owner the kept answers live on the main window (shared_kept), one cache for
every statistics window of that client - a window opened again reads them at once instead of waiting in the Tk
thread for each provider (stats.describe was the longest wait left in the 200 ms smoke). A new client starts empty.

PRIO 98 (200 ms bar): with an owner, stats.cached goes over query_async too - cached() answers None at once and the
callback gets the result in a later collector round (a value while a refresh is pending first, the final one when
it is done); poll() asks the open requests again without waiting, every POLL_S until stats_ready was seen, then
every EVENT_FALLBACK_S (the event asks at once). Without an owner (or a client without query_async) as before.
"""
import time
from collections.abc import Mapping
from types import SimpleNamespace

from cfg.logger_config import logger
from core.statistics.types import (Condition, Entity, Event, Kpi, Query, Series, SeriesSet, Snapshot, Table)
from core.ui_port.plain import thaw
from gui.guiMain.ui_query_cache import QueryCache

POLL_S = 0.1            # open requests asked again at most this often (a cache read in the core)
PENDING_MAX_S = 60.0    # a request still pending after this long is given up (callback(None), as a failed refresh)
EVENT_FALLBACK_S = 1.0  # PRIO 98: once stats_ready came, open requests are asked again only this often without it
PAGES_MAX = 64          # R77: a long list a net client gets in parts (stats.cached 'more'): at most this many parts
SYNC_BUDGET_S = 0.05    # GUI-2-112 / audit 122 B6: without query_async waiting stats.cached in one poll only within
                        # this time - the first always; a slow line (100 ms per ask) one per poll, a fast one
                        # (local) all at once (KOORDINATION R79, Testwache P147: one per poll cost 270-540 ms)
_wall = time.perf_counter   # the real time of the asks (not the hub's clock: a test clock stands still meanwhile)
ASYNC_MAX = 16          # PRIO 98: stats.cached on their way at a time; the rest waits here, not in the Tk thread
                        # (the client allows MAX_OPEN_ASYNC['local'] = 32 for the whole window, a big view needs more)


def _obj(cls, raw):
    """ dataclass cls from a plain dict; unknown keys dropped (a newer core may send more) """
    if not isinstance(raw, dict):
        return None
    names = getattr(cls, '__dataclass_fields__', {})
    try:
        return cls(**{k: v for k, v in raw.items() if k in names})
    except TypeError:
        return None


def _pairs(cls, raw) -> list:
    """ [(provider id, cls)] from [[pid, {...}]] """
    out = []
    for item in raw or []:
        if isinstance(item, (list, tuple)) and len(item) == 2:
            obj = _obj(cls, item[1])
            if obj is not None:
                out.append((str(item[0]), obj))
    return out


def _table(raw):
    table = _obj(Table, raw)
    if table is not None:
        table.rows = [list(r) if isinstance(r, (list, tuple)) else r for r in table.rows or []]
        total = raw.get('rows_total')               # TW-P147-5: a net client got the first rows of this many
        table.rows_total = total if isinstance(total, int) and not isinstance(total, bool) else None
    return table


def _long_list(value):
    """ (list, key) of the long list stats.cached cuts for a net client: a list, 'rows' or 'series' """
    if isinstance(value, list):
        return value, None
    if isinstance(value, Mapping):
        for key in ('rows', 'series'):
            if isinstance(value.get(key), list):
                return value[key], key
    return None, None


def join_part(whole, part):
    """ the value of one more part (offset) added to the parts before; None: the parts do not fit together """
    items, key = _long_list(whole)
    more, key2 = _long_list(part)
    if items is None or more is None or key != key2:
        return None
    if key is None:
        return list(items) + list(more)
    out = dict(whole)
    out[key] = list(items) + list(more)
    return out


def from_plain(kind: str, value):
    """ the result of hub.cached(kind) from the plain answer of stats.cached """
    if value is None:
        return None
    if kind == 'series':
        sset = _obj(SeriesSet, value)
        if sset is not None:
            sset.series = [s for s in (_obj(Series, raw) for raw in sset.series or []) if s is not None]
        return sset
    if kind in ('table', 'routes'):     # routes: a Table too (StatisticsHub.routes, route audit window R64)
        return _table(value)
    if kind == 'kpis':
        return _pairs(Kpi, value)
    if kind == 'events':
        return _pairs(Event, value)
    if kind == 'entities':
        return [e for e in (_obj(Entity, raw) for raw in value or []) if e is not None]
    if kind == 'conditions':
        return _pairs(Condition, value)
    if kind == 'snapshot':
        snap = _obj(Snapshot, value)
        if snap is not None:
            snap.kpis = [k for k in (_obj(Kpi, raw) for raw in snap.kpis or []) if k is not None]
            snap.tables = [t for t in (_table(raw) for raw in snap.tables or []) if t is not None]
        return snap
    if kind == 'audit':
        if not isinstance(value, dict):
            return None
        notices = value.get('notices')
        return {'events': _pairs(Event, value.get('events')),
                'notices': tuple(notices) if isinstance(notices, list) else notices,
                'since': dict(value.get('since') or {})}
    if kind == 'suggestions':
        return _suggestions(value)
    return value            # route_detail: plain as the core sends it


def _suggestions(value):
    """ {open, hidden, ...} of the route audit (core/route_audit.rules.Suggestion as plain dicts): each suggestion
        with attribute access again (sug.id, sug.risk ...) for the route audit window; the rest as it came (R64) """
    if not isinstance(value, dict):
        return value
    out = dict(value)
    for key in ('open', 'hidden', 'resolved'):
        if isinstance(out.get(key), list):
            out[key] = [SimpleNamespace(**raw) if isinstance(raw, dict) else raw for raw in out[key]]
    return out


def plain_args(kind: str, args: dict) -> dict:
    """ the args of stats.cached: Query as a dict, tuples as lists; max_age is the core's business """
    out = {}
    for key, value in args.items():
        if key == 'max_age':
            continue
        if isinstance(value, Query):
            value = value.to_dict()
        elif isinstance(value, tuple):
            value = list(value)
        out[key] = value
    return out


SHARED_ATTR = '_stats_kept'       # on the main window: (client, QueryCache) of stats.providers / stats.describe


def shared_kept(owner, clock=time.monotonic):
    """ the QueryCache of the main window owner for its client (created on the first call); None without a
    client. A new client closes the old cache: nothing of it is shown """
    from gui.guiMain import ui_access
    client = ui_access.client_of(owner)
    if client is None:
        return None
    got = getattr(owner, SHARED_ATTR, None)
    if got is not None and got[0] is client:
        return got[1]
    if got is not None:
        got[1].close()

    def ask(name, default, **args):
        value = ui_access.core_query(owner, name, **args)
        return default if value is None else value

    def ask_async(name, args, done):
        return ui_access.core_query_async(owner, name, done, **args)

    def cancel(ticket):
        ui_access.core_query_cancel(owner, ticket)
    cache = QueryCache(ask, ask_async, cancel, clock=clock)
    try:
        setattr(owner, SHARED_ATTR, (client, cache))
    except (AttributeError, TypeError):
        pass                    # an owner without attributes: this hub's own cache only
    return cache


class FacadeHub:
    """ hub stand-in for the statistics window (Tk thread only) """

    KEPT = ('stats.providers', 'stats.describe')     # S3.4b point 3: read often, change seldom

    def __init__(self, ui, clock=time.monotonic, owner=None):
        """ owner: the main window - with it the kept answers are renewed over query_async (S3.4c) """
        self._ui = ui
        self._clock = clock
        self._open = {}             # (kind, provider, repr(args)) -> [kind, provider, args, callbacks, since]
        self._next = 0.0
        self._failed = set()
        self._owner = owner
        shared = shared_kept(owner, clock) if owner is not None else None
        self._shared = shared is not None
        self._kept = shared if shared is not None else QueryCache(
            self._ask, self._ask_async if owner is not None else None, self._cancel if owner is not None else None,
            clock=clock)
        self._flight = {}           # key of _open -> query_async ticket of stats.cached on its way (PRIO 98)
        self._hit = set()           # keys of _open whose first value went to the callbacks already
        self._parts = {}            # key -> plain value of the parts so far, the next part on its way (R77)
        self._events = False        # stats_ready seen: the slow fall-back poll

    # ------------------------------------------------------------ as the hub
    def providers(self) -> list:
        """ GUI-2-112: with query_async the first read never waits - [] until the answer is there (loading) """
        if self._warm('stats.providers', []):
            return []
        return list(self._kept.get('stats.providers', []) or [])

    def describe(self, provider_id: str):
        """ GUI-2-112: with query_async the first read of a provider never waits - None until its answer is there
        (the window opened with 15 providers waited for 15 round trips: 1.7 s at 100 ms) """
        if not provider_id:
            return None
        if self._warm('stats.describe', None, provider=str(provider_id)):
            return None
        return self._kept.get('stats.describe', None, provider=str(provider_id))

    def answers(self) -> int:
        """ GUI-2-112: how many kept answers (providers, descriptions) came so far - the window rebuilds its
        navigation when this grows """
        return int(getattr(self._kept, 'answers', 0) or 0)

    def _warm(self, name, default, **args) -> bool:
        """ True: no answer yet, its query is on the way (prime) - the caller shows 'loading'. False: kept
        already (read it), or no async way - then the first read asks as before """
        if self._owner is None or self._kept.has(name, **args):
            return False
        return self._kept.prime(name, default, **args)

    def cached(self, kind: str, provider_id: str, callback=None, **args):
        """ the last result at once (or None); pending: callback(result) follows from poll(). With an owner
        (PRIO 98): None at once, callback(result) follows in a later collector round """
        args = plain_args(kind, args)
        key = (kind, str(provider_id or ''), repr(sorted(args.items())))
        if callback is not None and self._owner is not None and self._cached_async(key, kind, args, callback):
            return None
        answer = self._ask('stats.cached', None, kind=kind, provider=str(provider_id or ''), args=args)
        if not isinstance(answer, dict):
            return None
        if answer.get('pending') and callback is not None:
            entry = self._open.setdefault(key, [kind, str(provider_id or ''), args, [], self._clock()])
            entry[3].append(callback)
        return from_plain(kind, self._rest(kind, str(provider_id or ''), args, answer))

    def restart_audit_export(self) -> bool:
        """ the audit export settings changed: the core restarts the export (command stats.audit_export_restart,
        ordered from DEV-Statistik); refused or not there yet: logged, the export runs on as configured before """
        try:
            self._ui.call('stats.audit_export_restart')
            return True
        except Exception as ex:     # noqa: BLE001 - not there yet / no right: the settings are stored anyway
            logger.warning(f"Statistics window: audit export not restarted: {ex}")
            return False

    # ------------------------------------------------------------ Tk thread
    def has_open(self) -> bool:
        return bool(self._open)

    def poll(self, force: bool = False) -> int:
        """ ask again for the open requests (every POLL_S); returns how many got their result """
        now = self._clock()
        if not self._open or (now < self._next and not force):
            return 0
        done = 0
        waited = 0
        t_sync = _wall()
        self._next = now + (EVENT_FALLBACK_S if self._events else POLL_S)
        for key, entry in list(self._open.items()):
            # GUI-2-118 (user, remote GUI): an entry has a 6th field once its parts are fetched (_next_part, count
            # of parts) - 'too many values to unpack' stopped every poll of the statistics and route audit window
            kind, provider, args, callbacks, since = entry[:5]
            if key in self._flight:
                continue                    # its answer is on the way
            if self._owner is not None and len(self._flight) >= ASYNC_MAX:
                continue                    # no place: the next round
            if self._owner is not None and self._send(key, kind, provider, args):
                continue
            if self._owner is not None and self._async_way():
                continue                    # audit 122 B6: not sent now (gate full) - the next round, never waiting
            if waited and _wall() - t_sync >= SYNC_BUDGET_S:
                break                       # audit 122 B6: without query_async the waiting asks of one poll within
                                            # SYNC_BUDGET_S, not one per open request (the rest in the next rounds)
            waited += 1
            answer = self._ask('stats.cached', None, kind=kind, provider=provider, args=args)
            gave_up = now - since > PENDING_MAX_S
            if isinstance(answer, dict) and answer.get('pending') and not gave_up:
                continue
            self._open.pop(key, None)
            value = from_plain(kind, self._rest(kind, provider, args, answer)) if isinstance(answer, dict) else None
            for callback in callbacks:
                callback(value)
            done += 1
        return done

    def on_ready(self, kind: str, provider: str):
        """ event stats_ready: the next poll asks at once; the kept provider list and this provider's description
        are invalid at once and renewed on their next read without waiting (the event comes after every refresh of
        stats.cached: renewing every description each time cost 84 jobs in the smoke test) """
        self._events = True
        if any(k[0] == kind and k[1] == (provider or '') for k in self._open):
            self._next = 0.0
        self._kept.invalidate('stats.providers', now=False)
        if provider:
            self._kept.invalidate('stats.describe', now=False, provider=str(provider))

    def close(self):
        """ the window closes: its own cache closed, a late answer is dropped; the main window's shared cache stays
        for the next statistics window """
        if not self._shared:
            self._kept.close()
        for ticket in self._flight.values():
            self._cancel(ticket)
        self._flight.clear()
        self._open.clear()
        self._hit.clear()
        self._parts.clear()

    # ------------------------------------------------------------ stats.cached over query_async (PRIO 98)
    def _cached_async(self, key, kind, args, callback) -> bool:
        """ the request joins the open ones and is sent unless already on its way; False: no query_async """
        entry = self._open.get(key)
        if entry is not None:
            entry[3].append(callback)
            return key in self._flight or self._send(key, *entry[:3])
        self._open[key] = [kind, key[1], args, [callback], self._clock()]
        if len(self._flight) >= ASYNC_MAX:
            self._next = min(self._next, self._clock() + POLL_S)
            return True                 # queued: poll() sends it when an answer frees a place
        if self._send(key, kind, key[1], args):
            return True
        self._open.pop(key, None)       # the old way: cached() asks and waits
        return False

    def _next_part(self, key, entry, answer) -> bool:
        """ the answer names more parts: the next one is sent, the parts so far kept; False: it is complete """
        more = answer.get('more')
        if not isinstance(more, Mapping) or not isinstance(more.get('offset'), int) or answer.get('value') is None:
            return False
        count = entry[5] if len(entry) > 5 else 0
        if count >= PAGES_MAX:
            return False
        if len(entry) > 5:
            entry[5] = count + 1
        else:
            entry.append(1)
        self._parts[key] = answer['value']
        if self._send(key, entry[0], entry[1], entry[2], offset=more['offset']):
            return True
        self._parts.pop(key, None)
        return False

    def _send(self, key, kind, provider, args, offset=0) -> bool:
        call = {'kind': kind, 'provider': provider, 'args': args}
        if offset:
            call['offset'] = offset
        ticket = self._ask_async('stats.cached', call,
                                 lambda ok, _error, value, k=key: self._answered(k, ok, value))
        if ticket:
            self._flight[key] = ticket
        return bool(ticket)

    def _answered(self, key, ok, answer):
        """ collector round (Tk thread): a value while pending goes to the callbacks once, the final one ends it """
        self._flight.pop(key, None)
        if len(self._open) > len(self._flight) + 1:
            self._next = 0.0            # a place is free: the queued ones go at the next poll
        entry = self._open.get(key)
        if entry is None:
            return                      # closed meanwhile
        gave_up = self._clock() - entry[4] > PENDING_MAX_S
        answer = thaw(answer) if isinstance(answer, Mapping) else answer    # frozen answer like a dict (GUI-2>GUI-48)
        if key in self._parts:              # R77: one more part of a long list
            whole = self._parts.pop(key)
            joined = join_part(whole, answer.get('value')) if ok and isinstance(answer, dict) else None
            answer = dict(answer, value=joined if joined is not None else whole, pending=False)
            ok = True
        if ok and isinstance(answer, dict) and not answer.get('pending') and self._next_part(key, entry, answer):
            return
        pending = ok and isinstance(answer, dict) and bool(answer.get('pending')) and not gave_up
        value = from_plain(entry[0], answer.get('value')) if ok and isinstance(answer, dict) else None
        if pending:
            if value is not None and key not in self._hit:
                self._hit.add(key)
                self._call(entry[3], value)
            return
        self._open.pop(key, None)
        self._hit.discard(key)
        self._call(entry[3], value)

    @staticmethod
    def _call(callbacks, value):
        for callback in list(callbacks):
            callback(value)

    def _cancel(self, ticket: int):
        from gui.guiMain import ui_access
        ui_access.core_query_cancel(self._owner, ticket)

    def _ask_async(self, name, args, done) -> int:
        from gui.guiMain import ui_access
        return ui_access.core_query_async(self._owner, name, done, **args)

    def _rest(self, kind, provider, args, answer):
        """ R77: a net client got a long list in parts ('more': {offset, total}): the rest asked part by part
            (the Tk thread waits as for the first part - only the old way without query_async) """
        value = answer.get('value')
        more = answer.get('more')
        for _ in range(PAGES_MAX):
            if not isinstance(more, Mapping) or not isinstance(more.get('offset'), int):
                break
            nxt = self._ask('stats.cached', None, kind=kind, provider=provider, args=args, offset=more['offset'])
            if not isinstance(nxt, Mapping) or nxt.get('value') is None:
                break
            joined = join_part(value, nxt.get('value'))
            if joined is None:
                break
            value, more = joined, nxt.get('more')
        return value

    def _async_way(self) -> bool:
        """ the main window's client can query_async (the remote GUI and the local one) """
        from gui.guiMain import ui_access
        return self._owner is not None and ui_access.can_query_async(self._owner)

    def _ask(self, name, default, **args):
        try:
            value = self._ui.query(name, **args)
        except Exception as ex:     # noqa: BLE001 - refused (role), not there, core gone: as an empty hub
            if name not in self._failed:
                self._failed.add(name)
                logger.warning(f"Statistics window: {name}: {ex}")
            return default
        self._failed.discard(name)
        return value
