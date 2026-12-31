"""
    PoPT - statistics hub: one entry point for all statistics, providers plug in.

    The hub knows the providers by factory path ('core.statistics.port_provider:make') or as
    objects, imports them on first use and asks them for metrics, series, tables, KPIs, events
    and snapshots. It copies no data: providers keep their own storage. Errors of a provider are
    caught and logged throttled; the caller gets None/[] ('not available').

    Threads
      * direct calls (series/table/kpis/events/snapshot) run in the caller's thread - fine for
        background threads, the CLI worker or tests
      * cached(...) returns at once (last result or None) and refreshes in the hub thread;
        the GUI uses it so the Tk thread never waits for a database (callback runs in the hub
        thread: hand over with after())
      * start()/stop(timeout): hub thread, named 'StatisticsHub', registered at the core's thread
        manager (thread_manager.add_thread, which starts it); stop() returns within timeout

    Spec: doc/specs/statistics_provider.txt
"""
import importlib
import logging
import queue
import threading
import time

from cfg.log_helpers import log_throttled
from cfg.logger_config import logger
from core.statistics import audit, audit_export, csv_export
from core.statistics.periods import auto_resolution, period
from core.statistics.provider import StatProvider
from core.statistics.types import Condition, Query

# providers known to the core (factory paths); areas add theirs here or via register()
DEFAULT_PROVIDERS = (
    'core.statistics.port_provider:make',
    'core.statistics.portgroup_provider:make',  # D3: who is heard on which member of a port group
    'ax25.ax25_ports.mcast.stat_provider:make',
    'core.routing.stat_provider:make',
    'core.security.stat_provider:make',
    'core.statistics.mesh_provider:make',       # mesh ports (Meshtastic/MeshCore): messages, nodes
    'core.statistics.ft_provider:make',         # file transfer: transfers, bytes, aborts per protocol
    'core.statistics.tnc_provider:make',        # TNC2 emulator ports: clients, channels, frames
    'core.statistics.bbs_provider:make',        # BBS forward per partner: mails, NO/REJ, aborts
    'core.statistics.automation_provider:make',  # automation rules: fired, actions, send brake
    'core.statistics.sched_provider:make',      # B28 A4: planner runs failed or refused (events only)
    'core.statistics.extproc_provider:make',    # external programs (Dire Wolf ...): starts, crashes, runtime
    'ax25aprs.aprs_stat_provider:make',         # DEV-APRS PRIO 23: weather stations (G1), monitor (G5)
    'core.statistics.aprs_provider:make',       # APRS packets, stations, messages, IGate, digi (no weather)
    'automation.stat_provider:make',            # DEV-Automation S3b: sensors
    'core.statistics.log_provider:make',        # PRIO 71 A2: warnings/errors of the log (cleaned ring)
    'core.statistics.ax25_routes_provider:make',  # PRIO 73 R1: AX.25 routes (route audit window)
    'core.statistics.bbs_routes_provider:make',  # PRIO 87: BBS forward routes (route audit window)
    'core.routing.route_stat_provider:make',    # PRIO 73 R3: NET/ROM routes (DEV-NetRom)
    'ax25aprs.aprs_route_provider:make',        # PRIO 73 R4: APRS routes (DEV-APRS)
    'core.net_inventory.calls_provider:make',   # R41 S5 / D2: call audit from the network inventory (DEV-UserDB)
    'core.statistics.db_provider:make',         # L18: database there? connection history cut without it
)
CACHE_MAX_AGE = 30.0
POLL_S = 60.0          # L18: providers with poll() are asked this often while the hub is idle
# L18: providers that watch a state on their own; the idle hub loads only these (not the whole list) for poll()
POLL_FACTORIES = ('core.statistics.db_provider:make',)
CACHE_MAX_KEYS = 200


class StatisticsHub:
    def __init__(self, popt_core=None, factories=DEFAULT_PROVIDERS):
        self._popt = popt_core
        self._lock = threading.RLock()
        self._pending = list(factories or [])    # not yet imported/created
        self._providers = {}                     # id -> StatProvider
        self._failed = {}                        # factory -> error text
        self._cache = {}                         # key -> (time, result)
        self._snap = {}                          # provider id -> (time, Snapshot)
        self._jobs = queue.Queue()
        self._queued = {}                   # key of a queued job -> callbacks waiting for it
        self._thread = None
        self._running = False
        # audit export without GUI (U8, core/statistics/audit_export.py): only with a core and if configured
        self._export = audit_export.maybe_start(self, popt_core) if popt_core is not None else None
        self.route_audit = None             # core/route_audit/engine.RouteAuditEngine, created on first use
        self._auto_report = None            # core/route_audit/sysop_report.AutoReporter (PRIO 89), with a core only
        if popt_core is not None:
            # L18 (KOORDINATION>STATISTIK-49): headless nobody asks the hub, so its thread (idle: one wake-up per
            # POLL_S) runs from the core's start on - the database provider reports to Notify without a window
            self._ensure_thread()

    # ================================================================ providers
    def register(self, provider_or_factory):
        """ provider object, or factory path 'module:function' (function(popt_core) -> provider) """
        with self._lock:
            if isinstance(provider_or_factory, StatProvider):
                self._add(provider_or_factory)
            else:
                self._pending.append(str(provider_or_factory))

    def _add(self, provider):
        pid = str(provider.id)
        if not pid:
            raise ValueError('statistics provider without id')
        self._providers[pid] = provider

    def _load_pending(self, only=None):
        """ import and create the pending providers; only: just these factory paths (the rest stays pending) """
        with self._lock:
            if only is None:
                pending, self._pending = self._pending, []
            else:
                pending = [p for p in self._pending if p in only]
                self._pending = [p for p in self._pending if p not in only]
            for path in pending:
                try:
                    mod_name, func_name = path.split(':', 1)
                    factory = getattr(importlib.import_module(mod_name), func_name)
                    provider = factory(self._popt)
                    if provider is not None:
                        self._add(provider)
                except ModuleNotFoundError as ex:
                    self._failed[path] = repr(ex)
                    if ex.name != mod_name:
                        logger.exception(f'Statistics: provider {path} could not be loaded')
                    else:               # the module comes with another branch (e.g. not merged yet)
                        logger.info(f'Statistics: provider module {mod_name} not present')
                except Exception as ex:
                    self._failed[path] = repr(ex)
                    logger.exception(f'Statistics: provider {path} could not be loaded')

    def get_provider(self, provider_id: str):
        self._load_pending()
        with self._lock:
            return self._providers.get(provider_id)

    def providers(self) -> list:
        """ [{id, title_key, order, public, area, available, reason}] sorted by order """
        self._load_pending()
        with self._lock:
            provs = list(self._providers.values())
        out = []
        for prov in provs:
            res = self._call(prov, 'available')
            ok, reason = res if isinstance(res, tuple) else (False, 'stat_not_available')
            out.append({'id': prov.id, 'title_key': prov.title_key, 'order': prov.order,
                        'public': bool(prov.public), 'area': getattr(prov, 'area', 'stats') or 'stats',
                        'available': bool(ok), 'reason': reason})
        return sorted(out, key=lambda e: (e['order'], e['id']))

    def describe(self, provider_id: str):
        prov = self.get_provider(provider_id)
        return self._call(prov, 'describe') if prov else None

    # ================================================================ queries (caller's thread)
    def _call(self, prov, method, *args, **kwargs):
        try:
            return getattr(prov, method)(*args, **kwargs)
        except Exception:
            log_throttled(logger, logging.WARNING, ('stat', getattr(prov, 'id', '?'), method),
                          f'Statistics: provider {getattr(prov, "id", "?")}.{method}() failed', exc_info=True)
            return None

    def routes(self, provider_id: str, start: float, end: float, filters=None):
        """ Table of a route provider (core/statistics/provider.ROUTE_COLUMNS), None if not available """
        prov = self.get_provider(provider_id)
        return self._call(prov, 'routes', start, end, filters) if hasattr(prov, 'routes') else None

    def route_detail(self, provider_id: str, route_id: str, start: float, end: float):
        prov = self.get_provider(provider_id)
        return self._call(prov, 'route_detail', route_id, start, end) if hasattr(prov, 'route_detail') else None

    def coverage(self, provider_id: str) -> dict:
        """ {resolution: oldest epoch second with data} of a provider ({} if unknown or failing) """
        prov = self.get_provider(provider_id)
        return (self._call(prov, 'coverage') if prov else None) or {}

    def resolve_resolution(self, provider_id: str, query: Query) -> str:
        if query.resolution != 'auto':
            return query.resolution
        prov = self.get_provider(provider_id)
        oldest = (self._call(prov, 'coverage') if prov else None) or {}
        return auto_resolution(query.start, query.end, oldest)

    def series(self, provider_id: str, query: Query):
        prov = self.get_provider(provider_id)
        if prov is None:
            return None
        query.resolution = self.resolve_resolution(provider_id, query)
        return self._call(prov, 'series', query)

    def table(self, provider_id: str, table_id: str, start: float, end: float, entity_ids=None, limit: int = 200):
        prov = self.get_provider(provider_id)
        if prov is None:
            return None
        return self._call(prov, 'table', table_id, start, end, entity_ids=entity_ids, limit=limit)

    def entities(self, provider_id: str, entity_type: str, start: float, end: float) -> list:
        prov = self.get_provider(provider_id)
        return (self._call(prov, 'entities', entity_type, start, end) if prov else None) or []

    def kpis(self, start: float, end: float, provider_id: str = None, public_only: bool = False,
             none_if_unanswered: bool = False):
        """ [(provider id, Kpi)] of one or all available providers. none_if_unanswered (one provider): None
            when it gave no answer (None: snapshot not ready, failed) - the route audit keeps its tiles then """
        out = []
        for info in self.providers():
            if provider_id and info['id'] != provider_id:
                continue
            if not info['available'] or (public_only and not info['public']):
                continue
            got = self._call(self.get_provider(info['id']), 'kpis', start, end)
            if got is None and provider_id and none_if_unanswered:
                return None
            for kpi in got or []:
                if public_only and not kpi.public:
                    continue
                out.append((info['id'], kpi))
        return out

    def events(self, start: float, end: float, kinds=None, public_only: bool = False, provider_id: str = None) -> list:
        """ [(provider id, Event)] of one or all available providers, oldest first """
        out = []
        for info in self.providers():
            if provider_id and info['id'] != provider_id:
                continue
            if not info['available'] or (public_only and not info['public']):
                continue
            for ev in self._call(self.get_provider(info['id']), 'events', start, end, kinds) or []:
                out.append((info['id'], ev))
        return sorted(out, key=lambda e: e[1].ts)

    def snapshot(self, provider_id: str, max_age: float = 5.0):
        """ State NOW; asks the provider only if the buffered one is older than max_age seconds. """
        now = time.monotonic()
        with self._lock:
            hit = self._snap.get(provider_id)
        if hit is not None and now - hit[0] <= max_age:
            return hit[1]
        prov = self.get_provider(provider_id)
        snap = self._call(prov, 'snapshot') if prov else None
        with self._lock:
            self._snap[provider_id] = (now, snap)
        return snap

    # ================================================================ states NOW (conditions / ack)
    SEV_ORDER = {'alarm': 0, 'warn': 1, 'info': 2, 'ok': 3}

    def conditions(self, provider_id: str = None, public_only: bool = False) -> list:
        """ [(provider id, Condition)] of one or all available providers: worst first, then the oldest.
        A provider failing or returning something else gives nothing (logged throttled). """
        out = []
        for info in self.providers():
            if provider_id and info['id'] != provider_id:
                continue
            if not info['available'] or (public_only and not info['public']):
                continue
            for cond in self._call(self.get_provider(info['id']), 'conditions') or []:
                if isinstance(cond, Condition):
                    out.append((info['id'], cond))
        return sorted(out, key=lambda c: (self.SEV_ORDER.get(c[1].severity, 2), c[1].since or 0.0, c[0],
                                          c[1].key))

    def can_ack(self, provider_id: str) -> bool:
        """ True: the provider keeps its own acknowledgement ('seen' in the window calls ack()) """
        return bool(getattr(self.get_provider(provider_id), 'acks', False))

    def ack(self, provider_id: str, keys, who: str = 'GUI') -> int:
        """ acknowledge conditions at their owner; 0 for providers without own acknowledgement or on error.
        The only change the statistics/audit windows make (doc/specs/statistics_provider.txt section 10). """
        prov = self.get_provider(provider_id)
        if prov is None or not getattr(prov, 'acks', False):
            return 0
        keys = [str(k) for k in (keys or []) if str(k)]
        if not keys:
            return 0
        done = self._call(prov, 'ack', keys, str(who or 'GUI'))
        try:
            return max(0, int(done or 0))
        except (TypeError, ValueError):
            return 0

    @staticmethod
    def notice_counts():
        """ (open, open alarm) security notices from the engine's cheap state(); None without a running
        security system (NullSecurity: level 'none') """
        from core.security import get_security
        state = get_security().state() or {}
        if state.get('level', 'none') == 'none':
            return None
        return int(state.get('notices_open', 0) or 0), int(state.get('notices_alarm', 0) or 0)

    @staticmethod
    def period(name: str, now: float = None):
        """ '1h' '24h' '7d' '30d' '1y' -> (start, end) epoch seconds, local time """
        return period(name, now)

    # ================================================================ cached (hub thread)
    def cached(self, kind: str, provider_id: str, callback=None, max_age: float = CACHE_MAX_AGE, **args):
        """ Non-blocking: returns the last result (or None) at once; if it is missing or older
        than max_age, a refresh runs in the hub thread and callback(result) is called there.
        kind: 'series' (args: query) | 'table' (table_id, start, end, entity_ids, limit) |
              'kpis' (start, end, public_only) | 'events' (start, end, kinds, public_only) |
              'entities' (entity_type, start, end) | 'snapshot' |
              'audit' (start, end: events of all providers + open security notices, core/statistics/audit.py) |
              'routes' (start, end, filters) | 'route_detail' (route_id, start, end): route audit providers |
              'conditions' (public_only): states NOW |
              'suggestions' (force, with_hidden): route audit suggestions (R6, core/route_audit/engine.py)
        kpis/events/conditions: provider_id '' = all providers """
        return self.lookup(kind, provider_id, callback, max_age, **args)[0]

    def lookup(self, kind: str, provider_id: str, callback=None, max_age: float = CACHE_MAX_AGE, **args):
        """ As cached(), returns (result or None, queued). queued True: a refresh is running and
        callback(result) follows exactly once in the hub thread (None if the provider failed; nothing
        after stop()). queued False: the result is fresh, callback is not called. """
        key = self._cache_key(kind, provider_id, args)
        now = time.monotonic()
        with self._lock:
            hit = self._cache.get(key)
            fresh = hit is not None and now - hit[0] <= max_age
            if not fresh:
                waiting = self._queued.get(key)
                if waiting is None:
                    self._queued[key] = waiting = []
                    self._jobs.put((key, kind, provider_id, args))
                if callback is not None:
                    waiting.append(callback)        # same request twice: every caller gets the result
        if not fresh:
            self._ensure_thread()
        return (hit[1] if hit is not None else None), not fresh

    @staticmethod
    def _cache_key(kind, provider_id, args):
        def norm(val):
            if hasattr(val, 'to_dict'):
                val = val.to_dict()
            if isinstance(val, dict):
                return tuple(sorted((k, norm(v)) for k, v in val.items()))
            if isinstance(val, (list, tuple)):
                return tuple(norm(v) for v in val)
            return val
        return kind, provider_id, norm(args)

    def run_job(self, kind, provider_id, args):
        if kind == 'series':
            return self.series(provider_id, args['query'])
        if kind == 'table':
            return self.table(provider_id, args['table_id'], args['start'], args['end'],
                              args.get('entity_ids'), args.get('limit', 200))
        if kind == 'kpis':
            return self.kpis(args['start'], args['end'], provider_id or None, args.get('public_only', False),
                             none_if_unanswered=True)
        if kind == 'events':
            return self.events(args['start'], args['end'], args.get('kinds'), args.get('public_only', False),
                               provider_id or None)
        if kind == 'entities':
            return self.entities(provider_id, args['entity_type'], args['start'], args['end'])
        if kind == 'snapshot':
            return self.snapshot(provider_id, max_age=0.0)
        if kind == 'routes':
            return self.routes(provider_id, args['start'], args['end'], args.get('filters'))
        if kind == 'route_detail':
            return self.route_detail(provider_id, args['route_id'], args['start'], args['end'])
        if kind == 'conditions':
            return self.conditions(provider_id or None, args.get('public_only', False))
        if kind == 'audit':
            return audit.collect(self, args['start'], args['end'], self.notice_counts)
        if kind == 'suggestions':          # route audit R6 (core/route_audit/engine.py)
            from core.route_audit.engine import get_engine
            return get_engine(self).suggestions(force=bool(args.get('force')),
                                                with_hidden=bool(args.get('with_hidden')),
                                                with_resolved=bool(args.get('with_resolved')))
        raise ValueError(f'unknown kind {kind!r}')

    def _ensure_thread(self):
        with self._lock:
            if self._running and self._thread is not None and self._thread.is_alive():
                return
            self._running = True
            self._thread = threading.Thread(target=self._worker, name='StatisticsHub', daemon=True)
            thread_manager = getattr(self._popt, 'thread_manager', None) if self._popt is not None else None
            registered = False
            if thread_manager is not None and hasattr(thread_manager, 'add_thread'):
                registered = thread_manager.add_thread(self._thread) is True      # starts the thread
            if not registered and not self._thread.is_alive():
                self._thread.start()

    def start(self):
        self._ensure_thread()
        logger.info('Statistics: hub started')

    def restart_audit_export(self, timeout: float = 2.0) -> bool:
        """ After the settings 'stat_audit_export' changed (GUI, B9): stop the running file export and start it
        again as configured. Returns True if it runs now. Without a core (tests, tools) there is none. """
        with self._lock:
            old, self._export = self._export, None
        if old is not None:
            old.stop(timeout=timeout)
        if self._popt is None:
            return False
        export = audit_export.maybe_start(self, self._popt)
        with self._lock:
            self._export = export
        return export is not None

    def audit_export_running(self) -> bool:
        """ test helper (audit export tests): the file export of audit lines is on """
        return self._export is not None

    def stop(self, timeout: float = 2.0) -> bool:
        """ Stops the hub thread; returns within timeout (True if the thread ended). """
        with self._lock:
            self._running = False
            thread = self._thread
        if self._export is not None:
            self._export.stop(timeout=timeout)
        self._jobs.put(None)
        if thread is not None:
            thread.join(timeout=timeout)
            if thread.is_alive():
                logger.warning('Statistics: hub thread still busy at stop')
                return False
        logger.info('Statistics: hub stopped')
        return True

    def _poll(self):
        """ L18: providers that watch a state (poll()) notice it without anybody looking (Notify). Loads only
        POLL_FACTORIES: headless the other providers are not created by this """
        self._load_pending(only=POLL_FACTORIES)
        with self._lock:
            provs = [p for p in self._providers.values() if callable(getattr(p, 'poll', None))]
        for prov in provs:
            self._call(prov, 'poll')

    def _report_tick(self):
        """ PRIO 89: automatic reports to the sysops of other BBS (off by default; checked at most hourly) """
        if self._popt is None:
            return
        try:
            if self._auto_report is None:
                from core.route_audit.sysop_report import AutoReporter
                self._auto_report = AutoReporter()
            popt = self._popt

            def cfg_get():
                from cfg.popt_config import POPT_CFG
                return POPT_CFG.get_CFG_by_key('route_audit_cfg')
            self._auto_report.tick(self, cfg_get, lambda: popt.get_bbs(),
                                   lambda: getattr(popt, 'get_userDB', lambda: None)())
        except Exception:
            log_throttled(logger, logging.WARNING, ('stat', 'sysop_report'),
                          'Statistics: automatic sysop report failed', exc_info=True)

    def _worker(self):
        while self._running:
            try:
                job = self._jobs.get(timeout=POLL_S)
            except queue.Empty:
                self._poll()
                self._report_tick()
                continue
            if job is None:
                break
            self._report_tick()
            key, kind, provider_id, args = job
            try:
                result = self.run_job(kind, provider_id, args)
            except Exception:
                log_throttled(logger, logging.WARNING, ('stat-job', kind, provider_id),
                              f'Statistics: {kind} job for {provider_id} failed', exc_info=True)
                result = None
            with self._lock:
                callbacks = self._queued.pop(key, [])
                self._cache[key] = (time.monotonic(), result)
                if len(self._cache) > CACHE_MAX_KEYS:
                    for old in sorted(self._cache, key=lambda k: self._cache[k][0])[:len(self._cache) - CACHE_MAX_KEYS]:
                        del self._cache[old]
            for callback in callbacks if self._running else ():
                try:
                    callback(result)
                except Exception:
                    log_throttled(logger, logging.WARNING, ('stat-cb', kind, provider_id),
                                  f'Statistics: callback for {kind}/{provider_id} failed', exc_info=True)

    # ================================================================ export
    @staticmethod
    def export_csv(fileobj, data, dialect: str = 'rfc4180', labels: dict = None):
        """ SeriesSet or Table to CSV (dialect 'rfc4180' or 'excel_de'), see csv_export """
        return csv_export.write(fileobj, data, dialect=dialect, labels=labels)
