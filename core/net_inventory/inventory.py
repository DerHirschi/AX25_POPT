"""Network inventory: NetInventory - collects what suppliers saw and writes it throttled into the store.

PRIO 63 part B (owner DEV-UserDB), planung/NETZ_LAGEBILD/SKIZZE.md section 5. Tk-free, own daemon thread.
* Suppliers register take_fn() -> [batch, ...] (register_source) or push with sight()/link(); never blocking.
* One tick: pull all enabled suppliers, check, buffer, then write the buffer in transactions of at most
  tx_max_items stations with tx_pause_ms between them. No inventory code runs under a supplier's lock.
* Each chunk is one transaction over all tables (store.net_inventory_write). A store failure puts the rest of
  the tick back once; a second failure drops it and counts it. The worker never dies.
B1: the store is any object with the store interface (memory_store.MemoryStore in tests). B2 connects the
DB methods of DEV-DB and starts the worker from the core.
"""
import logging
import threading
import time
from collections import Counter

from cfg.log_helpers import Throttle, log_throttled
from cfg.logger_config import logger
from core.net_inventory import catalog as cat
from core.net_inventory.buffer import InventoryBuffer
from core.net_inventory.merge import PositionGuard, add_links, build_plan, Plan
from core.net_inventory import profiles as prof
from core.net_inventory.validate import CheckResult, check_batch, normalize_call

WARN_EVERY_S = 60.0         # one WARNING per reason and source at most this often
REJECT_WARN_EVERY_S = 3600.0    # rejected entries: the same reason and source at most once an hour (USERDB-55)
BAD_CALLS_LOGGED_MAX = 500  # rejected call values named once on INFO per run, at most this many
DAILY_FIRST_S = 600        # daily jobs (add_daily): first run this long after the start, then every DAILY_S
DAILY_S = 86400
_WRITE_ORDER = ('net_station', 'net_seen_day', 'net_pos_hist', 'net_event')
_LINK_ORDER = ('net_link', 'net_link_day')


class NetInventory:
    def __init__(self, store, cfg: dict = None, clock=time.time, sleep=time.sleep, ports=None, own_calls=None,
                 own_bases=None):
        """ store: store interface; cfg: overrides of catalog.DEFAULTS; ports: () -> {port_id: name} or None;
            own_calls: () -> iterable of own calls (exact, with SSID), merged with the suppliers' own;
            own_bases: () -> iterable of own base calls (config stations: every SSID is own, like MH). """
        self.cfg = dict(cat.DEFAULTS)
        self.cfg.update(cfg or {})
        self.store = store
        self._clock, self._sleep = clock, sleep
        self._ports_fn, self._own_fn, self._own_bases_fn = ports, own_calls, own_bases
        self._sources = {}              # src -> take_fn
        self._profile_feed = None       # T1: profiles from own connections (profiles.FEED)
        self._own_sources = {}          # src -> own_calls_fn
        self.buffer = InventoryBuffer(self.cfg['buffer_max'])
        self.guard = PositionGuard()
        self.counts = Counter()         # accepted / rejected:<reason> / own / dropped:<reason> / written
        self.last_write = None          # (time, seconds, stations)
        self._warn_throttle = Throttle(WARN_EVERY_S, clock=lambda: self._clock())   # own clock: tests
        self._reject_throttle = Throttle(REJECT_WARN_EVERY_S, clock=lambda: self._clock())
        self._bad_calls_logged = set()  # (src, value) named on INFO already
        self._unknown_logged = set()
        self._retry = False
        self._lock = threading.Lock()   # tick against tick (worker vs. direct call in tests)
        self._stop = threading.Event()
        self._thread = None
        self._stop_hooks = []           # callables run once by stop() (suppliers stop collecting)
        self._daily = []                # [fn, next run]: jobs once a day while the inventory runs (B18 WX aging)

    # ---- suppliers
    def register_source(self, src: str, take_fn, own_calls_fn=None) -> bool:
        """ take_fn() -> [batch, ...] from any thread without a lock; own_calls_fn() -> iterable of own calls. """
        if src not in cat.SRC or not callable(take_fn):
            return False
        self._sources[src] = take_fn
        if callable(own_calls_fn):
            self._own_sources[src] = own_calls_fn
        return True

    def sight(self, src: str, entry: dict):
        """ Push one sighting (suppliers without own worker). Never blocks for long. """
        self._accept(dict(src=src, sights=[entry], links=[]), src)

    def link(self, src: str, entry: dict):
        self._accept(dict(src=src, sights=[], links=[entry]), src)

    def _enabled(self, src) -> bool:
        if not self.cfg.get('enabled', True):
            return False
        switch = cat.SRC_SWITCH.get(src)
        return switch is None or bool(self.cfg.get(switch, True))

    def _own_calls(self) -> tuple:
        """ (exact own calls, own base calls) """
        calls, bases = set(), set()
        fns = [(f, calls) for f in self._own_sources.values()]
        fns += [(self._own_fn, calls)] if self._own_fn else []
        fns += [(self._own_bases_fn, bases)] if self._own_bases_fn else []
        for fn, target in fns:
            try:
                target.update(c for c in (normalize_call(x) for x in (fn() or ())) if c)
            except Exception as ex:
                self._warn('own_calls', 'core', f"own calls not readable: {ex!r}")
        return frozenset(calls), frozenset(c.split('-', 1)[0] for c in bases)

    @staticmethod
    def _is_own(call, own) -> bool:
        return call in own[0] or call.split('-', 1)[0] in own[1]

    def _ports(self):
        if self._ports_fn is None:
            return None
        try:
            return set(self._ports_fn() or {})
        except Exception as ex:
            self._warn('ports', 'core', f"port list not readable: {ex!r}")
            return None

    def _accept(self, batch, src, own=None, ports=None):
        if not self._enabled(src):
            return
        res = check_batch(batch, self._clock(), ports, self.cfg['batch_max_items'], default_src=src)
        own = self._own_calls() if own is None else own
        sights = [s for s in res.sights if not self._is_own(s['call'], own)]
        if len(sights) != len(res.sights):
            self.counts['own'] += len(res.sights) - len(sights)
        self.counts['accepted'] += len(sights) + len(res.links)
        self._note_rejects(res, src)
        before = Counter(self.buffer.dropped)
        self.buffer.add(sights, res.links)
        lost = sum((self.buffer.dropped - before).values())
        if lost:
            self.counts['dropped:buffer_full'] += lost
            self._warn('buffer_full', src, f"buffer full ({self.cfg['buffer_max']}), {lost} entries dropped")

    def _note_rejects(self, res: CheckResult, src):
        for reason, n in res.rejected.items():
            self.counts['rejected:' + reason] += n
            log_throttled(logger, logging.WARNING, ('net_inventory', 'rejected', reason, src),
                          f"NetInventory: {n} entries of source {src} rejected ({reason})",
                          throttle=self._reject_throttle, stacklevel=2)
        for value in res.bad_calls:     # which calls: each one once per run (KOORDINATION>USERDB-55)
            key = (src, value)
            if key in self._bad_calls_logged or len(self._bad_calls_logged) >= BAD_CALLS_LOGGED_MAX:
                continue
            self._bad_calls_logged.add(key)
            logger.info(f"NetInventory: source {src}: call {value} rejected (no AX.25 call)")
        new_keys = {k for k in res.unknown_keys if (src, k) not in self._unknown_logged}
        for key in sorted(new_keys):
            self._unknown_logged.add((src, key))
            logger.info(f"NetInventory: source {src} sends unknown key '{key}' (ignored)")

    def _warn(self, reason, src, text):
        """ WARNING at most once per WARN_EVERY_S and (reason, source), with the count of suppressed ones
            (CLEANUP>USERDB-2 U1: the common log_throttled instead of an own counter) """
        log_throttled(logger, logging.WARNING, ('net_inventory', reason, src), f"NetInventory: {text}",
                      throttle=self._warn_throttle, stacklevel=3)

    # ---- one tick
    def pull(self):
        """ Takes the batches of all enabled suppliers into the buffer. """
        own, ports = self._own_calls(), self._ports()
        for src, take in list(self._sources.items()):
            if not self._enabled(src):
                continue                # not called: the supplier's feed stops by itself (INVENTORY_IDLE)
            try:
                batches = take() or []
            except Exception as ex:
                self._warn('take', src, f"source {src} failed: {ex!r}")
                continue
            for batch in batches:
                try:
                    self._accept(batch, src, own, ports)
                except Exception as ex:     # H48F-CORE-7: a broken batch never stops the other sources
                    self.counts['rejected:batch_error'] += 1
                    self._warn('batch_error', src, f"batch of source {src} dropped: {ex!r}")

    def write(self) -> bool:
        """ Writes the buffer; True if everything was written (or there was nothing). """
        drained = self.buffer.drain()
        if not drained.stations and not drained.links:
            return True
        start, now = self._clock(), self._clock()
        calls = drained.calls()
        step = max(1, int(self.cfg['tx_max_items']))
        pause = max(0, self.cfg['tx_pause_ms']) / 1000.0
        done = set()
        try:
            for i in range(0, len(calls), step):
                chunk = calls[i:i + step]
                current = self.store.net_station_get(chunk) or {}
                plan = build_plan(drained, current, now, self.cfg, self.guard, calls=chunk)
                self._write_plan(plan, _WRITE_ORDER)
                done.update(chunk)
                if pause and i + step < len(calls):
                    self._sleep(pause)
            keys = sorted(drained.links)
            for i in range(0, len(keys), step):
                part = Plan()
                add_links(drained, part, keys[i:i + step])
                self._write_plan(part, _LINK_ORDER)
                for key in keys[i:i + step]:
                    del drained.links[key]          # written, never twice
        except Exception as ex:
            self._write_failed(drained, done, ex)
            return False
        self._retry = False
        self.counts['written'] += len(calls)
        self.last_write = (now, round(self._clock() - start, 3), len(calls))
        return True

    def _write_plan(self, plan: Plan, order):
        """ One chunk in ONE transaction (store.net_inventory_write), so a retry never counts twice. """
        tables = {name: getattr(plan, name) for name in order if getattr(plan, name)}
        if tables and self.store.net_inventory_write(tables) is None:
            raise RuntimeError('store not available (DB off)')     # DB>USERDB-4 point 1: None = not written

    def _write_failed(self, drained, done, ex):
        for key in [k for k in drained.stations if k[0] in done]:
            del drained.stations[key]               # those are written, never twice
        for call in done:
            drained.station_windows.pop(call, None)
        if self._retry:
            n = len({k[0] for k in drained.stations}) + len(drained.links)
            self.counts['dropped:store'] += n
            self._warn('store', 'core', f"store failed twice, {n} entries dropped: {ex!r}")
            self._retry = False
            return
        self._warn('store', 'core', f"store failed, retry next tick: {ex!r}")
        self.buffer.put_back(drained)
        self._retry = True

    def register_profiles(self, feed) -> bool:
        """ T1: takes profiles from feed (profiles.ProfileFeed) and switches the feed on. Needs a store with
            net_node_profile_get (DEV-DB); without it nothing is collected. """
        if not callable(getattr(self.store, 'net_node_profile_get', None)):
            logger.info("NetInventory: store without net_node_profile, profiles not collected")
            return False
        self._profile_feed = feed
        feed.active = True
        return True

    def unregister_profiles(self):
        if self._profile_feed is not None:
            self._profile_feed.active = False

    def write_profiles(self) -> int:
        """ Profiles of the feed -> net_node_profile (+ software_change events) in one transaction. A failed
            write drops them (one per own connection, the next connection brings them again). """
        feed = self._profile_feed
        if feed is None:
            return 0
        raw = feed.take()
        if feed.dropped:
            self.counts['dropped:profile_queue'] += feed.dropped
            self._warn('profile_queue', prof.SRC, f"profile queue full, {feed.dropped} dropped")
            feed.dropped = 0
        if not raw:
            return 0
        now, own = self._clock(), self._own_calls()
        obs = [o for o in (prof.observation(*item, now=now) for item in raw) if o is not None]
        self.counts['rejected:profile'] += len(raw) - len(obs)
        obs = [o for o in obs if not self._is_own(o['callsign'], own)]
        if not obs:
            return 0
        try:
            current = self.store.net_node_profile_get(sorted({o['callsign'] for o in obs})) or {}
            rows, events = prof.plan_profiles(obs, current)
            tables = {'net_node_profile': rows}
            if events:
                tables['net_event'] = events
            if self.store.net_inventory_write(tables) is None:
                raise RuntimeError('store not available (DB off)')
        except Exception as ex:
            self.counts['dropped:profile_store'] += len(obs)
            self._warn('profile_store', prof.SRC, f"profiles not written: {ex!r}")
            return 0
        self.counts['written:profile'] += len(rows)
        return len(rows)

    def tick(self):
        with self._lock:
            self.pull()
            self.write()
            self.write_profiles()

    def add_daily(self, fn):
        """ fn() once a day in the worker, the first time DAILY_FIRST_S after now; only while it runs """
        self._daily.append([fn, self._clock() + DAILY_FIRST_S])

    def run_daily(self):
        """ the daily jobs that are due; an error is logged, the job runs again the next day """
        now = self._clock()
        for job in self._daily:
            if now < job[1]:
                continue
            job[1] = now + DAILY_S
            try:
                job[0]()
            except Exception as ex:
                log_throttled(logger, logging.ERROR, ('net_inventory_daily', type(ex).__name__),
                              f"NetInventory: daily job failed: {ex!r}", exc_info=True,
                              throttle=self._warn_throttle)

    # ---- worker
    def start(self):
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name='NetInventory', daemon=True)
        self._thread.start()

    def stop(self, timeout: float = 5.0):
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout)
        try:
            self.tick()                 # last tick: nothing seen is lost on a clean stop
        except Exception as ex:
            logger.error(f"NetInventory: last tick failed: {ex!r}")
        self.unregister_profiles()      # no more profiles collected after the stop
        hooks, self._stop_hooks = self._stop_hooks, []
        for hook in hooks:
            try:
                hook()
            except Exception as ex:
                logger.error(f"NetInventory: stop hook failed: {ex!r}")

    def _run(self):
        if self._ports_fn is not None:
            try:
                self.store.net_port_sync(self._ports_fn() or {})
            except Exception as ex:
                self._warn('ports', 'core', f"port names not written: {ex!r}")
        while not self._stop.wait(max(5, int(self.cfg['pull_s']))):
            try:
                self.tick()
            except Exception as ex:     # every pull_s: a lasting error must not flood the log (CLEANUP R39)
                log_throttled(logger, logging.ERROR, ('net_inventory_tick', type(ex).__name__),
                              f"NetInventory: tick failed: {ex!r}", exc_info=True)
            self.run_daily()

    # ---- diagnosis
    def summary(self) -> dict:
        """ Counters for the diagnosis (section 7 summary(), part of the inventory). """
        return dict(sources=sorted(self._sources) + ([prof.SRC] if self._profile_feed is not None else []),
                    buffer=len(self.buffer), counts=dict(self.counts),
                    last_write=self.last_write, pending_positions=len(self.guard.pending),
                    running=bool(self._thread and self._thread.is_alive()))


def register_netrom(inventory: NetInventory, handler) -> bool:
    """ NET/ROM as supplier (decision (a), KOORDINATION R38): the routing engine lives the whole run time.
        Without an engine both functions give nothing. own_calls() comes with N2 (DEV-NetRom). """
    def engine():
        get = getattr(handler, 'get_routing_engine', None)
        return get() if callable(get) else None

    def take():
        eng = engine()
        return eng.take_inventory() if eng is not None else []

    def own():
        eng = engine()
        fn = getattr(eng, 'own_calls', None)
        return fn() if callable(fn) else ()
    return inventory.register_source('NR', take, own)


APRS_SOURCES = ('ARF', 'AIS')


def register_aprs(inventory: NetInventory, handler) -> bool:
    """ APRS as supplier (R41 S4, DEV-APRS ax25aprs/aprs_inventory.AprsInventoryFeed): two sources, APRS over
        radio ('ARF') and APRS-IS ('AIS'), each with its own switch. The feed is looked up on every take
        (handler.get_aprs_ais().inventory_feed()), so a restart of the APRS part loses nothing; no APRS object
        gives nothing. feed.set_sources(active) tells the feed which sources to collect at all: the switched-on
        ones, again for every new feed object, and none after stop(). The feed itself keeps the IS limits
        (catalog.AIS_*, and set_ais_day_max(cfg 'ais_day_max') if the feed has it); APRS-IS never raises an alarm
        (user decision F2), that is the feed's part too. APRS-IS is off by default (src_aprs_is). """
    active = frozenset(src for src in APRS_SOURCES if inventory._enabled(src))
    state = {'feed': None}

    def feed():
        try:
            ais = handler.get_aprs_ais()
            fd = ais.inventory_feed() if ais is not None else None
        except AttributeError:
            fd = None
        if fd is not None and fd is not state['feed']:
            fd.set_sources(set(active))
            day_max = getattr(fd, 'set_ais_day_max', None)
            if callable(day_max):
                day_max(int(inventory.cfg.get('ais_day_max', cat.AIS_DAY_MAX)))
            state['feed'] = fd
        return fd

    def taker(src):
        def take():
            fd = feed()
            if fd is None:
                return []
            return [b for b in (fd.take(src) or []) if isinstance(b, dict) and b.get('src', src) == src]
        return take

    def own():
        fd = feed()
        return fd.own_calls() if fd is not None else ()

    def stop():
        fd = state['feed']
        if fd is not None:
            fd.set_sources(set())

    ok = all(inventory.register_source(src, taker(src), own) for src in APRS_SOURCES)
    inventory._stop_hooks.append(stop)
    feed()
    return ok
