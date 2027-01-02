"""
Planner: one place for everything that runs on a time plan (PRIO 69, DEV-Scheduler, step S1).
Sketch: DEV-Scheduler/berichte/SKIZZE_SCHEDULER.md, tests: TESTMATRIX_S0_S2.md (P-xx). Tk-free, Python 3.8.

Owner thread: only the core tasker changes the planner (tick()). Other threads (GUI, PRP, wizard) put
commands into a queue, the next tick runs them; reading is a copy taken under the lock. A call from the
owner thread itself runs at once (W4). While the core does not tick (is_ticking() false: GUI exit,
stop, before the first round) commands from other threads are refused (REASON_NOT_RUNNING).

Providers register their entries: the scheduler tasks (beacon, APRS beacon, forward, AutoMail; from S2
on) run here ('run'); automation rules and system jobs only show their next date and report their
result ('observe'). A provider is an object with
    source: str
    entries() -> [dict(eid, kind, title, target='', port_ids=(), rule=None, mode='run', enabled=True,
                       action=None, gate=None, conf=None)]
    action(spec, trigger) -> None | (result, reason)     run it (in the core thread)
    gate(spec) -> (ok, reason)                           may it run now? (beacon switch, NOCALL, ...)

Gates and plan (F10): like the scheduler of today, a closed gate does not move the plan on; when it
opens, the entry runs once at once (catch-up). Option gate_advances: the plan moves on anyway.
A suspended entry moves on and its runs are skipped (suspend means "leave these runs out").

Nothing is sent from here before S2: no provider is registered in S1.
"""
import collections
import copy
import logging
import threading
import time
from typing import Callable, Optional

from cfg.log_helpers import log_throttled
from cfg.logger_config import logger
from schedule.plan_brake import make_brake
from schedule.plan_ids import conf_hash
from schedule.plan_rules import KIND_DUE, KIND_EVENT, KIND_IMPOSSIBLE
from schedule.planner_const import ERROR, MODE_OBSERVE, MODE_RUN, OK, SKIPPED  # noqa: F401  (the old names)

LOG_TAG = 'Planner: '

KIND_NONE = 'none'                  # next_kind of an entry that is off

KIND_BEACON, KIND_APRS, KIND_FWD, KIND_MAIL = 'BEACON', 'APRS-BEACON', 'FWD', 'MAIL'
KIND_CMD, KIND_RULE, KIND_JOB, KIND_MAILBEACON = 'CMD', 'RULE', 'JOB', 'MAIL-BEACON'
KIND_PLOT = 'PLOT'                  # PRIO 184 rest e: timed plot export (core/plot_export.py)
ALLOWED_KINDS = (KIND_BEACON, KIND_APRS, KIND_FWD, KIND_MAIL, KIND_CMD, KIND_RULE, KIND_JOB, KIND_MAILBEACON,
                 KIND_PLOT)
OBSERVE_ONLY_KINDS = (KIND_RULE, KIND_JOB, KIND_MAILBEACON)

# reason codes (texts for GUI/CLI later through string_tab)
REASON_SCHEDULE = 'schedule'
REASON_WINDOW = 'window'
REASON_SUSPENDED = 'suspended'
REASON_PAUSED = 'paused'             # GUI-103: the whole planner held (emergency brake)
REASON_DISABLED = 'disabled'
REASON_UNKNOWN = 'unknown_entry'
REASON_OBSERVE = 'observe_only'
REASON_NOT_RUNNING = 'not_running'
REASON_REMOTE_FORBIDDEN = 'remote_forbidden'
REASON_CMD_DISABLED = 'cmd_disabled'
REASON_NO_ACTION = 'no_executor'
REASON_QUEUED = 'queued'
REASON_GATE = 'gate'
REASON_EXCEPTION = 'exception'

TRIGGER_CATCHUP = 'catchup'
CATCHUP_BY = 'catchup:planner'      # caller name for the send brake
CATCHUP_SCAN_S = 120.0              # L5: only entries seen in the first 2 min after the start are caught up
CLOCK_FWD_SLACK_S = 600.0           # hunt R43: wall clock ahead of the monotonic clock by more within one tick
CATCHUP_SPREAD_MIN_S = 30.0         # L5: gap between two caught-up runs when burst_spread_s is 0 (default)
REMOTE_PREFIXES = ('prp:', 'mqtt:', 'cli:')
_ROW_REASONS = (REASON_WINDOW, REASON_PAUSED, REASON_SUSPENDED)     # recorded once per row, counted every time
LOCAL_ORIGINS = (None, '', 'local')
RESUME_LOCAL = ('gui', 'local')         # resume_all: these and 'cli:<CALL>' after SYS (SECURITY>SCHEDULER-3)
QUEUE_MAX = 500                     # commands waiting for the next tick; more are refused


def getNew_planner_cfg() -> dict:
    """ planner_cfg (POPT_CFG section from S2 on; schema and remote flags with DEV-Config/DEV-PRP).
    Local only: history_file, history_file_max_kb, cmd_enabled. """
    return dict(
        history_max=500,            # records kept in memory (50..5000)
        history_file=False,         # F1: keep the history over a restart (S1b)
        history_file_max_kb=256,    # rotation limit of the history file (16..4096)
        log_skips=True,             # skipped runs into the history (False: counters only)
        gate_advances=False,        # F10: a closed gate moves the plan on (False = as before)
        catchup='none',             # F4: 'none' | 'once' (S7)
        catchup_max_min=10,         # 1..1440
        burst_spread_s=0,           # F6: spread radio entries due at once (0..300, S7)
        gui_refresh_s=1,            # 1..10
        status_next=False,          # S4e: 'Next: ...' in the lower status bar (DEV-GUI), off by default
        cmd_enabled=False,          # F9: connect + command entries (local only)
    )


_LIMITS = dict(history_max=(50, 5000), history_file_max_kb=(16, 4096), catchup_max_min=(1, 1440),
               burst_spread_s=(0, 300), gui_refresh_s=(1, 10))
_BOOLS = ('history_file', 'log_skips', 'gate_advances', 'cmd_enabled', 'status_next')     # R43: interval_grid,
                                                                    # max_search_years gone (no reader)


def normalize_planner_cfg(cfg) -> dict:
    """ -> complete planner_cfg; numbers clamped to their range, wrong types -> default (logged) """
    result = getNew_planner_cfg()
    if not isinstance(cfg, dict):
        return result
    for key, (low, high) in _LIMITS.items():
        if key not in cfg:
            continue
        try:
            value = int(cfg[key])
        except (TypeError, ValueError):
            logger.warning(LOG_TAG + f"planner_cfg.{key}: {cfg[key]!r} is no number, default {result[key]}")
            continue
        if not low <= value <= high:
            logger.warning(LOG_TAG + f"planner_cfg.{key}: {value} out of {low}..{high}, limited")
        result[key] = max(low, min(high, value))
    for key in _BOOLS:
        if key in cfg:
            result[key] = bool(cfg[key])
    if cfg.get('catchup') in ('none', 'once'):
        result['catchup'] = cfg['catchup']
    return result


def is_remote(by: str = '', origin=None) -> bool:
    """ a trigger from outside: by 'prp:<CALL>' / 'mqtt:<name>' / 'cli:<CALL>', or a rule whose event came
    from outside (origin other than None/'local'); unknown origins count as remote (fail closed) """
    by = str(by or '')
    if any(by.startswith(p) for p in REMOTE_PREFIXES):
        return True
    return origin not in LOCAL_ORIGINS


class _Entry:
    __slots__ = ('eid', 'source', 'kind', 'title', 'target', 'port_ids', 'rule', 'mode', 'enabled', 'action',
                 'gate', 'hash', 'suspended_until', 'last_run', 'last_result', 'run_count', 'skip_count',
                 'error_count', 'blocked_due', 'spec')

    def __init__(self, source, spec: dict):
        self.eid = str(spec['eid'])
        self.source = source
        self.kind = str(spec.get('kind', ''))
        self.title = str(spec.get('title', '') or self.eid)
        self.target = str(spec.get('target', '') or '')
        self.port_ids = tuple(spec.get('port_ids', ()) or ())
        self.rule = spec.get('rule')
        self.mode = MODE_OBSERVE if spec.get('mode') == MODE_OBSERVE or self.kind in OBSERVE_ONLY_KINDS else MODE_RUN
        self.enabled = bool(spec.get('enabled', True))
        self.action = spec.get('action')
        self.gate = spec.get('gate')
        conf = spec.get('conf', getattr(self.rule, 'conf', None))
        self.hash = conf_hash([type(self.rule).__name__ if self.rule is not None else None, conf])
        self.suspended_until = None
        self.last_run = None
        self.last_result = ''
        self.run_count = self.skip_count = self.error_count = 0
        self.blocked_due = None
        self.spec = spec

    def take_state(self, old: '_Entry', keep_rule: bool):
        if keep_rule:
            self.rule = old.rule
        self.suspended_until = old.suspended_until
        self.last_run, self.last_result = old.last_run, old.last_result
        self.run_count, self.skip_count, self.error_count = old.run_count, old.skip_count, old.error_count
        self.blocked_due = old.blocked_due if keep_rule else None

    def next_due(self) -> Optional[float]:
        return self.rule.next_due() if self.rule is not None else None

    def next_kind(self) -> str:
        if not self.enabled:
            return KIND_NONE
        if self.rule is None:
            return KIND_EVENT
        return self.rule.next_kind()

    def public(self, now: float) -> dict:
        nxt = self.next_due() if self.enabled else None     # R83-1 C18: an entry 'off' has no date (next_kind none)
        return dict(eid=self.eid, source=self.source, kind=self.kind, title=self.title, target=self.target,
                    port_ids=self.port_ids, mode=self.mode, enabled=self.enabled, next_due=nxt,
                    next_kind=self.next_kind(), in_s=(nxt - now) if nxt is not None else None,
                    rule_text=self.rule.describe() if self.rule is not None else '',
                    rule_text_en=self.rule.describe('en') if self.rule is not None else '',   # CLI>SCHEDULER-5
                    suspended_until=self.suspended_until, last_run=self.last_run, last_result=self.last_result,
                    run_count=self.run_count, skip_count=self.skip_count, error_count=self.error_count)


class Planner:
    def __init__(self, cfg=None, clock: Callable[[], float] = time.time, is_ticking: Optional[Callable] = None,
                 remote_brake: Optional[Callable] = None, mono: Optional[Callable[[], float]] = None):
        """ clock: wall clock (tests: fake). is_ticking: core_tasker.is_ticking (None = always).
        mono: monotonic clock to see wall clock jumps (hunt R43); None = time.monotonic with the real wall clock,
        else the fake clock itself (no jumps seen).
        remote_brake: the send brake of remote triggers (schedule/plan_brake.py); None = RemoteBrake (fail closed,
        R42 security MUSS), an object with peek/take, or a callable (eid, by) -> (ok, reason, retry_in_s). """
        self._lock = threading.RLock()
        self._clock = clock
        self._mono = mono or (time.monotonic if clock is time.time else clock)
        self._is_ticking = is_ticking
        self._remote_brake = make_brake(remote_brake, clock)
        self._cfg = normalize_planner_cfg(cfg)
        self._providers = {}
        self._entries = collections.OrderedDict()           # eid -> _Entry
        self._history = collections.deque(maxlen=self._cfg['history_max'])
        self._queue = collections.deque()
        self._owner = None                                  # thread ident of the core tasker (first tick)
        self._generation = 0
        self._listeners = []
        self._late_max = 0.0
        self._stats = {}                                    # kind -> {ok, skipped, error}
        self._paused_by = None                              # GUI-103: who paused all; runtime only (a restart ends it)
        self._start_mono = self._mono()                      # L5 catchup: only right after the start (a clock
                                                            # jump must not stretch the window, hunt R43)
        self._catchup_seen = set()                          # eids looked at (once per start)
        self._catchup_q = []                                # [run_at, eid, missed_ts], by run_at
        self._catchup_last = -CATCHUP_SPREAD_MIN_S * 1e6    # run time of the last catchup (spread)
        self.on_catchup = None                              # callable(title, missed_ts): the monitor line
        self._last_tick = None                              # (wall, monotonic) of the last tick: clock jumps
        self._port_last = {}                                # F6: port id -> monotonic time of the last planned send

    # ------------------------------------------------------------------ config
    def set_cfg(self, cfg):
        with self._lock:
            self._cfg = normalize_planner_cfg(cfg)
            if self._history.maxlen != self._cfg['history_max']:
                self._history = collections.deque(self._history, maxlen=self._cfg['history_max'])
            self._changed()

    def cfg(self) -> dict:
        with self._lock:
            return dict(self._cfg)

    # ------------------------------------------------------------------ threads
    def bind_owner(self, ident=None):
        """ the core tasker thread; tick() binds itself on its first call """
        self._owner = ident if ident is not None else threading.get_ident()

    def _in_owner(self) -> bool:
        return self._owner is not None and threading.get_ident() == self._owner

    def _ticking(self) -> bool:
        if self._owner is None:
            return False                                    # before the first round
        if self._is_ticking is None:
            return True
        try:
            return bool(self._is_ticking())
        except Exception as ex:
            log_throttled(logger, logging.ERROR, 'planner_is_ticking', LOG_TAG + f"is_ticking: {ex!r}")
            return False

    def is_ticking(self) -> bool:
        """ True while the core round runs the planner (GUI: hint 'planner not running', S4d) """
        return self._ticking()

    def _command(self, fnc, *args, structural=False):
        """ -> (accepted, reason): run at once in the owner thread, else queue it for the next tick.
        structural (register/refresh/unregister): before the first tick it runs at once (start, no core
        thread yet), later it is queued even while the core does not tick. Other commands are refused
        while the core does not tick (REASON_NOT_RUNNING). """
        if self._in_owner() or (structural and self._owner is None):
            return fnc(*args)
        if not structural and not self._ticking():
            return False, REASON_NOT_RUNNING
        with self._lock:
            if len(self._queue) >= QUEUE_MAX:
                log_throttled(logger, logging.WARNING, 'planner_queue', LOG_TAG + "command queue full, refused")
                return False, REASON_NOT_RUNNING
            self._queue.append((fnc, args))
        return True, REASON_QUEUED

    def _drain(self):
        """ runs the commands that were queued when the tick began (new ones wait for the next tick,
        so threads that keep queueing cannot hold the tick) """
        with self._lock:
            count = len(self._queue)
        for _ in range(count):
            with self._lock:
                if not self._queue:
                    return
                fnc, args = self._queue.popleft()
            try:
                fnc(*args)
            except Exception as ex:
                logger.error(LOG_TAG + f"command {getattr(fnc, '__name__', fnc)} failed: {ex!r}", exc_info=True)

    # ------------------------------------------------------------------ providers
    def register(self, provider) -> bool:
        source = str(getattr(provider, 'source', '') or '')
        if not source:
            logger.error(LOG_TAG + "provider without source refused")
            return False
        with self._lock:
            if source in self._providers and self._providers[source] is not provider:
                logger.error(LOG_TAG + f"provider {source!r} already registered, refused")
                return False
            self._providers[source] = provider
        self.refresh(source)
        return True

    def unregister(self, source: str):
        def _do():
            with self._lock:
                self._providers.pop(source, None)
                for eid in [e for e, ent in self._entries.items() if ent.source == source]:
                    del self._entries[eid]
                self._changed()
            return True, ''
        return self._command(_do, structural=True)

    def refresh(self, source: str):
        """ the provider delivers its entries again (instead of reinit_*). An entry whose plan did not
        change keeps its rule and with it its timing; state (counters, suspended) stays per eid. """
        return self._command(self._refresh, source, structural=True)

    def _refresh(self, source: str):
        provider = self._providers.get(source)
        if provider is None:
            return False, REASON_UNKNOWN
        try:
            specs = list(provider.entries() or [])
        except Exception as ex:
            logger.error(LOG_TAG + f"provider {source!r} entries failed: {ex!r}", exc_info=True)
            return False, REASON_EXCEPTION
        new = collections.OrderedDict()
        for spec in specs:
            entry = self._build(source, spec)
            if entry is None or entry.eid in new:
                if entry is not None:
                    logger.error(LOG_TAG + f"{source}: eid {entry.eid!r} twice, second one left out")
                continue
            new[entry.eid] = entry
        with self._lock:
            for eid, entry in new.items():
                old = self._entries.get(eid)
                if old is not None:
                    entry.take_state(old, keep_rule=(old.hash == entry.hash))
            for eid in [e for e, ent in self._entries.items() if ent.source == source and e not in new]:
                del self._entries[eid]
            self._entries.update(new)
            self._changed()
        return True, ''

    def _build(self, source, spec) -> Optional[_Entry]:
        try:
            entry = _Entry(source, spec)
        except (KeyError, TypeError, ValueError) as ex:
            logger.error(LOG_TAG + f"{source}: bad entry {spec!r:.80}: {ex!r}")
            return None
        if entry.kind not in ALLOWED_KINDS:
            logger.error(LOG_TAG + f"{source}: kind {entry.kind!r} not allowed ({entry.eid}), refused")
            return None
        if entry.kind == KIND_CMD and not self._cfg['cmd_enabled']:
            logger.warning(LOG_TAG + f"{source}: {entry.eid} refused ({REASON_CMD_DISABLED})")
            return None
        return entry

    # ------------------------------------------------------------------ commands
    def trigger_now(self, eid: str, by: str = 'gui', origin=None):
        """ run an entry now: through its gate (not its time window); the plan's gap starts again.
        -> (accepted, reason); from another thread (True, 'queued') and the result goes to the history """
        ok, reason = self._precheck(eid, by, origin)
        if not ok:
            return ok, reason
        return self._command(self._trigger, eid, by, origin)

    def _precheck(self, eid, by, origin):
        with self._lock:
            entry = self._entries.get(eid)
            if entry is None:
                return False, REASON_UNKNOWN
            if entry.mode != MODE_RUN:
                return False, REASON_OBSERVE
            if self._paused_by is not None:
                return False, REASON_PAUSED
            if entry.kind == KIND_CMD:
                if not self._cfg['cmd_enabled']:
                    return False, REASON_CMD_DISABLED
                if is_remote(by, origin):
                    return False, REASON_REMOTE_FORBIDDEN
        return True, ''

    def _trigger(self, eid, by, origin=None):
        ok, reason = self._precheck(eid, by, origin)
        now = self._clock()
        with self._lock:
            entry = self._entries.get(eid)
        if not ok:
            if entry is not None:
                self._record(entry, now, f'manual:{by}', SKIPPED, reason)
            return ok, reason
        gate_ok, gate_reason = self._gate(entry)
        if not gate_ok:
            self._record(entry, now, f'manual:{by}', SKIPPED, gate_reason)
            return False, gate_reason
        if is_remote(by, origin):
            brake_ok, brake_reason = self._brake_take(eid, by)        # counts here, in the owner thread (R42)
            if not brake_ok:
                self._record(entry, now, f'manual:{by}', SKIPPED, brake_reason)
                return False, brake_reason
        if entry.rule is not None and not getattr(entry.rule, 'self_polled', False):
            entry.rule.restart(now)                       # a self-polled action restarts its own plan
        return self._run(entry, now, f'manual:{by}', 0.0)

    def check_remote_trigger(self, eid: str, by: str, origin=None):
        """ Q5: may a remote trigger run now? -> (ok, reason, retry_in_s). Reads only, uses up nothing;
        trigger_now checks again in the tick. """
        if not self._ticking():
            return False, REASON_NOT_RUNNING, None
        ok, reason = self._precheck(eid, by, origin)
        if not ok:
            return False, reason, None
        with self._lock:
            entry = self._entries.get(eid)
            if entry.kind == KIND_CMD:
                return False, REASON_REMOTE_FORBIDDEN, None
            if entry.suspended_until is not None and entry.suspended_until > self._clock():
                return False, REASON_SUSPENDED, None
        gate_ok, gate_reason = self._gate(entry)
        if not gate_ok:
            return False, gate_reason, None
        try:
            return tuple(self._remote_brake.peek(eid, by))
        except Exception as ex:
            log_throttled(logger, logging.ERROR, 'planner_remote_brake', LOG_TAG + f"remote brake: {ex!r}")
            return False, REASON_EXCEPTION, None

    def _brake_take(self, eid, by):
        """ -> (ok, reason); an error in the brake refuses (fail closed) """
        try:
            ok, reason, _retry = tuple(self._remote_brake.take(eid, by))[:3]
            return bool(ok), str(reason or '')
        except Exception as ex:
            log_throttled(logger, logging.ERROR, 'planner_remote_brake', LOG_TAG + f"remote brake: {ex!r}")
            return False, REASON_EXCEPTION

    def brake_denied(self) -> int:
        """ remote triggers refused by the send brake since start (statistics) """
        return int(getattr(self._remote_brake, 'denied', 0))

    def suspend(self, eid: str, until: Optional[float] = None, by: str = 'gui'):
        """ leave out the runs of an entry until 'until' (epoch), None = until resume(). Runtime only. """
        return self._command(self._suspend, eid, until, by)

    def _suspend(self, eid, until, by):
        with self._lock:
            entry = self._entries.get(eid)
            if entry is None:
                return False, REASON_UNKNOWN
            if entry.mode != MODE_RUN:
                return False, REASON_OBSERVE
            if entry.kind == KIND_CMD and is_remote(by):
                return False, REASON_REMOTE_FORBIDDEN        # S1 (DEV-Security): CMD only by the local sysop
            entry.suspended_until = float('inf') if until is None else float(until)
            self._changed()
        logger.info(LOG_TAG + f"{eid} suspended by {by}")
        return True, ''

    def resume(self, eid: str, by: str = 'gui'):
        return self._command(self._resume, eid, by)

    def _resume(self, eid, by):
        with self._lock:
            entry = self._entries.get(eid)
            if entry is None:
                return False, REASON_UNKNOWN
            if entry.kind == KIND_CMD and is_remote(by):
                return False, REASON_REMOTE_FORBIDDEN        # S1: a remote admin never restarts a held CMD entry
            if entry.suspended_until is not None:
                entry.suspended_until = None
                self._changed()
                logger.info(LOG_TAG + f"{eid} resumed by {by}")
        return True, ''

    # ------------------------------------------------------------ GUI-103: hold everything (emergency brake)
    def pause_all(self, by: str = 'gui'):
        """ hold every run entry (beacons, APRS beacons, forward, AutoMail, commands): due runs are used up and
        recorded SKIPPED 'paused', manual and remote triggers are refused. Observe entries (rules, system jobs) run
        on their own and are not touched. Runtime only: a restart ends the pause. A remote caller may pause (it only
        stops sending; CLI SCHED PAUSE needs SYS, CLI>SCHEDULER-10) but not resume. Any thread; takes effect at the
        next tick. """
        with self._lock:
            if self._paused_by is None:
                self._paused_by = str(by or 'gui')
                self._changed()
                logger.warning(LOG_TAG + f"all runs paused by {by}")
        return True, ''

    def resume_all(self, by: str = 'gui'):
        """ only what the pause held goes on (suspended entries stay so; the held runs were used up, no catch-up
        burst). Remote: only CLI after SYS ('cli:<CALL>', SECURITY>SCHEDULER-3); PRP, MQTT, web and other
        origins stay refused. The CLI checks sysop_right before it calls this. """
        by_s = str(by or '')
        if by_s not in RESUME_LOCAL and not by_s.startswith('cli:'):      # fail closed: unknown origins refused
            return False, REASON_REMOTE_FORBIDDEN
        with self._lock:
            if self._paused_by is not None:
                self._paused_by = None
                self._changed()
                logger.warning(LOG_TAG + f"all runs resumed by {by}")
        return True, ''

    def is_paused_all(self) -> bool:
        """ no lock: one attribute read (the Tk thread asks every second) """
        return self._paused_by is not None

    def paused_by(self) -> Optional[str]:
        return self._paused_by

    def report(self, eid: str, result: str, reason: str = '', ts: Optional[float] = None, trigger: str = REASON_SCHEDULE):
        """ result of an observe entry (rule, system job): into the history; its next date is computed
        again after ts (Q1) """
        return self._command(self._report, eid, result, reason, ts, trigger)

    def _report(self, eid, result, reason, ts, trigger):
        with self._lock:
            entry = self._entries.get(eid)
        if entry is None:
            return False, REASON_UNKNOWN
        ts = self._clock() if ts is None else float(ts)
        if result not in (OK, SKIPPED, ERROR):
            result = ERROR
        self._record(entry, ts, trigger, result, reason)
        if entry.rule is not None and hasattr(entry.rule, 'advance'):
            entry.rule.advance(ts)
        with self._lock:
            self._changed()
        return True, ''

    # ------------------------------------------------------------------ tick
    def tick(self, now: Optional[float] = None):
        """ core tasker round (from S2 on every scheduler round, 1.5 s like today) """
        if self._owner is None:
            self.bind_owner()
        self._drain()
        now = self._clock() if now is None else now
        with self._lock:
            entries = list(self._entries.values())
        self._check_jump(entries, now)
        try:
            self._catchup(entries, now)
        except Exception as ex:
            log_throttled(logger, logging.ERROR, 'planner_catchup', LOG_TAG + f"catchup: {ex!r}", exc_info=True)
        for entry in entries:
            try:
                if entry.mode == MODE_RUN and entry.enabled:
                    self._tick_run(entry, now)
                elif entry.mode == MODE_OBSERVE and entry.rule is not None:
                    nxt = entry.rule.next_due()
                    if nxt is not None and nxt < now and hasattr(entry.rule, 'advance'):
                        entry.rule.advance(now)           # passed without a report: show the next date
                        if entry.rule.next_due() != nxt:  # an open window keeps its start: no change
                            with self._lock:
                                self._changed()
            except Exception as ex:
                log_throttled(logger, logging.ERROR, ('planner_tick', entry.eid),
                              LOG_TAG + f"tick {entry.title}: {ex!r}", exc_info=True)

    def _tick_run(self, entry: _Entry, now: float):
        rule = entry.rule
        if rule is None:
            return
        if getattr(rule, 'self_polled', False):         # its poll() checks a clock jump back itself
            self._tick_self_polled(entry, now)
            return
        check = getattr(rule, 'check_clock', None)
        if check is not None:
            check()                                     # hunt R42: clock jump back (NTP) recalculates the plan
        due_at = rule.next_due()
        if due_at is None or now < due_at:
            return
        held = self._held(entry, now)
        if held:
            if rule.poll(now) is not None:
                self._record(entry, now, REASON_SCHEDULE, SKIPPED, held)
            return
        if not self._cfg['gate_advances']:
            ok, reason = self._gate(entry)
            if not ok:                                  # F10: as before, the plan waits for the gate
                if entry.blocked_due != due_at:
                    entry.blocked_due = due_at
                    self._record(entry, now, REASON_SCHEDULE, SKIPPED, reason)
                return
            entry.blocked_due = None
            if self._spread_wait(entry):
                return                                  # F6: stays due until the port's gap has passed
            res = rule.poll(now)
            if res is None:
                return
            if res is False:
                self._record(entry, now, REASON_SCHEDULE, SKIPPED, REASON_WINDOW)
                return
            self._run(entry, now, REASON_SCHEDULE, now - due_at)
            return
        if self._spread_wait(entry):
            return                                      # F6 (also with gate_advances): stays due, the gap first
        res = rule.poll(now)
        if res is None:
            return
        if res is False:
            self._record(entry, now, REASON_SCHEDULE, SKIPPED, REASON_WINDOW)
            return
        ok, reason = self._gate(entry)
        if not ok:
            self._record(entry, now, REASON_SCHEDULE, SKIPPED, reason)
            return
        self._run(entry, now, REASON_SCHEDULE, now - due_at)

    def _check_jump(self, entries, now: float):
        """ hunt R43: the wall clock went forward by far more than the monotonic clock between two ticks (NTP
        on a Pi without RTC, set by hand, suspend): the dates jumped over are not sent late """
        mono = self._mono()
        last, self._last_tick = self._last_tick, (now, mono)
        if last is None or (now - last[0]) - (mono - last[1]) <= CLOCK_FWD_SLACK_S:
            return
        logger.warning(LOG_TAG + f"clock went forward by {int(now - last[0])} s: jumped-over dates are not sent")
        for entry in entries:
            jumped = getattr(entry.rule, 'clock_jumped', None) if entry.mode == MODE_RUN else None
            if callable(jumped):
                try:
                    jumped()
                except Exception as ex:
                    log_throttled(logger, logging.ERROR, ('planner_jump', entry.eid),
                                  LOG_TAG + f"clock jump {entry.title}: {ex!r}")
        with self._lock:
            self._changed()

    # ------------------------------------------------------------------ L5 catchup
    def _catchup(self, entries, now: float):
        """ L5 (decision KOORDINATION R43): with catchup 'once' and the history file on, a calendar date (minute
        raster) missed while PoPT was down runs once right after the start, if it is at most catchup_max_min
        old and the history holds no record since it. At most one catchup per entry; several are spread by
        burst_spread_s; radio entries go through the send brake. Off by default. """
        cfg = self._cfg
        early = self._mono() - self._start_mono <= CATCHUP_SCAN_S
        if cfg['catchup'] == 'once' and cfg['history_file'] and early:
            span = cfg['catchup_max_min'] * 60.0
            for entry in entries:
                if entry.eid in self._catchup_seen or entry.mode != MODE_RUN or not entry.enabled:
                    continue
                self._catchup_seen.add(entry.eid)
                sched = getattr(entry.rule, '_sched', None)
                finder = getattr(sched, 'last_date_before', None)
                missed = finder(now, span) if callable(finder) else None
                if missed is None or self._ran_since(entry.eid, missed):
                    continue
                gap = max(float(cfg['burst_spread_s']), CATCHUP_SPREAD_MIN_S)
                base = self._catchup_q[-1][0] + gap if self._catchup_q else self._catchup_last + gap
                self._catchup_q.append([max(now, base), entry.eid, missed])
        while self._catchup_q and self._catchup_q[0][0] <= now:
            _run_at, eid, missed = self._catchup_q.pop(0)
            self._catchup_last = now
            with self._lock:
                entry = self._entries.get(eid)
            if entry is not None and entry.enabled and entry.mode == MODE_RUN:
                self._catchup_run(entry, now, missed)

    def _ran_since(self, eid: str, ts: float) -> bool:
        with self._lock:
            return any(r.get('eid') == eid and float(r.get('ts') or 0) >= ts - 1.0 for r in self._history)

    def _catchup_run(self, entry: _Entry, now: float, missed: float):
        held = self._held(entry, now)
        if held:
            self._record(entry, now, TRIGGER_CATCHUP, SKIPPED, held)
            return
        ok, reason = self._gate(entry)
        if ok and entry.port_ids:                           # radio: through the send brake
            ok, reason = self._brake_take(entry.eid, CATCHUP_BY)
        if not ok:
            self._record(entry, now, TRIGGER_CATCHUP, SKIPPED, reason)
            return
        done, _reason = self._run(entry, now, TRIGGER_CATCHUP, now - missed)
        if done and callable(self.on_catchup):
            try:
                self.on_catchup(entry.title, missed)
            except Exception as ex:
                log_throttled(logger, logging.WARNING, 'planner_catchup_note', LOG_TAG + f"catchup note: {ex!r}")

    def _held(self, entry: _Entry, now: float) -> str:
        """ '' = may run; else the reason of a skipped run: paused (all) or suspended (this entry). An ended
        suspension is cleared here. """
        if self._paused_by is not None:
            return REASON_PAUSED
        if entry.suspended_until is not None:
            if entry.suspended_until > now:
                return REASON_SUSPENDED
            entry.suspended_until = None
        return ''

    def _tick_self_polled(self, entry: _Entry, now: float):
        """ S2 facade: the action itself decides whether it is due and gated (the old tasker start functions,
        so the send times stay exactly as before). It returns None (nothing to do), (result, reason) or
        any other value (ran). A gated run is recorded once per due date, like the F10 path above. """
        due_at = entry.rule.next_due()                   # called every round, like the old tasker
        held = self._held(entry, now)
        if held:
            if due_at is not None and now >= due_at and entry.rule.poll(now) is not None:   # used up, skipped
                self._record(entry, now, REASON_SCHEDULE, SKIPPED, held)
            return
        if due_at is not None and now >= due_at and self._spread_wait(entry):
            return                                      # F6: the port sent a planned run just now; stays due
        start = time.monotonic()
        try:
            res = entry.action(entry.spec, REASON_SCHEDULE)
        except Exception as ex:
            log_throttled(logger, logging.ERROR, ('planner_action', entry.eid),
                          LOG_TAG + f"{entry.title}: action failed: {ex!r}", exc_info=True)
            self._record(entry, now, REASON_SCHEDULE, ERROR, f'{REASON_EXCEPTION}: {type(ex).__name__}',
                         (time.monotonic() - start) * 1000.0, 0.0)
            return
        if res is None:
            return
        result, reason = (res[0], str(res[1] if len(res) > 1 else '')) if isinstance(res, tuple) else (OK, '')
        if result not in (OK, SKIPPED, ERROR):
            result = OK
        if result == OK:
            self._spread_note(entry)
        if result == SKIPPED and reason != REASON_WINDOW and entry.rule.next_due() == due_at:
            if entry.blocked_due == due_at:              # still gated, same due date: recorded already
                return
            entry.blocked_due = due_at
        else:
            entry.blocked_due = None
        late = (now - due_at) if due_at is not None else 0.0
        self._record(entry, now, REASON_SCHEDULE, result, reason, (time.monotonic() - start) * 1000.0, late)

    def _spread_wait(self, entry: _Entry) -> bool:
        """ F6 (burst_spread_s, R43): radio entries due at the same time are spread per port; one that would
        send on a port that sent a planned run less than burst_spread_s ago waits (stays due). 0 = off.
        A tasker task waits only with a due date (next_due() not None); without one (_next_run 0 or inf) its
        PoPTSchedule never says it is due, so it does not run either (no unthrottled run). """
        gap = self._cfg['burst_spread_s']
        if gap <= 0 or not entry.port_ids:
            return False
        mono = self._mono()
        return any(mono - self._port_last[p] < gap for p in entry.port_ids if p in self._port_last)

    def _spread_note(self, entry: _Entry):
        if entry.port_ids:
            mono = self._mono()
            for p in entry.port_ids:
                self._port_last[p] = mono

    def _gate(self, entry: _Entry):
        if not entry.enabled:
            return False, REASON_DISABLED
        if entry.gate is None:
            return True, ''
        try:
            res = entry.gate(entry.spec)
        except Exception as ex:
            log_throttled(logger, logging.ERROR, f'planner_gate_{entry.eid}', LOG_TAG + f"gate {entry.eid}: {ex!r}")
            return False, f'{REASON_EXCEPTION}: {type(ex).__name__}'
        if isinstance(res, tuple):
            return bool(res[0]), str(res[1] if len(res) > 1 else '') or REASON_GATE
        return bool(res), '' if res else REASON_GATE

    def _run(self, entry: _Entry, now: float, trigger: str, late: float):
        if entry.action is None:
            self._record(entry, now, trigger, SKIPPED, REASON_NO_ACTION)
            return False, REASON_NO_ACTION
        start = time.monotonic()
        try:
            res = entry.action(entry.spec, trigger)
        except Exception as ex:
            log_throttled(logger, logging.ERROR, ('planner_action', entry.eid),
                          LOG_TAG + f"{entry.title}: action failed: {ex!r}", exc_info=True)
            self._record(entry, now, trigger, ERROR, f'{REASON_EXCEPTION}: {type(ex).__name__}',
                         (time.monotonic() - start) * 1000.0, late)
            return False, REASON_EXCEPTION
        result, reason = OK, ''
        if isinstance(res, tuple) and res:
            result = res[0] if res[0] in (OK, SKIPPED, ERROR) else OK
            reason = str(res[1]) if len(res) > 1 else ''
        self._record(entry, now, trigger, result, reason, (time.monotonic() - start) * 1000.0, late)
        if result == OK:
            self._spread_note(entry)                    # F6: also a run by hand or a catchup used the port
        return result == OK, reason

    # ------------------------------------------------------------------ history
    def _record(self, entry: _Entry, ts: float, trigger: str, result: str, reason: str = '',
                duration_ms: float = 0.0, late: float = 0.0):
        rec = dict(ts=ts, eid=entry.eid, kind=entry.kind, title=entry.title, target=entry.target,
                   port_ids=entry.port_ids, trigger=trigger, result=result, reason=reason,
                   duration_ms=round(duration_ms, 1), late_s=round(max(0.0, late), 3))
        with self._lock:
            # a run held by the window, a pause or a suspension is recorded once per row of such skips: a 1-min
            # beacon outside its window pushed every real record out of the history within hours (hunt R42)
            repeat = result == SKIPPED and reason in _ROW_REASONS and entry.last_result == f'{result}: {reason}'
            if result == OK:
                entry.run_count += 1
            elif result == SKIPPED:
                entry.skip_count += 1
            else:
                entry.error_count += 1
            if result == OK or entry.mode == MODE_OBSERVE:
                entry.last_run = ts
            entry.last_result = result if not reason else f'{result}: {reason}'
            st = self._stats.setdefault(entry.kind, {OK: 0, SKIPPED: 0, ERROR: 0})
            st[result] = st.get(result, 0) + 1
            self._late_max = max(self._late_max, rec['late_s'])
            kept = result != SKIPPED or (self._cfg['log_skips'] and not repeat)
            if kept:
                self._history.append(rec)
            self._changed()
            listeners = list(self._listeners) if kept else []     # the history file holds what the history holds
        if result == ERROR and entry.mode == MODE_RUN and not str(reason).startswith(REASON_EXCEPTION):
            # an error answer without an exception (that path logs itself) was only in the history (log audit R39);
            # observe entries report through report(), their sources log their own errors (SCHEDULER>LOGS-1)
            log_throttled(logger, logging.WARNING, ('planner_result', entry.eid),
                          LOG_TAG + f"{entry.title}: {trigger} run failed ({reason or 'no reason'})")
        for cb in listeners:
            try:
                cb(dict(rec))
            except Exception as ex:
                log_throttled(logger, logging.ERROR, f'planner_listener_{id(cb)}', LOG_TAG + f"listener: {ex!r}")

    def add_listener(self, cb):
        """ cb(record) in the core thread; a GUI takes it over through its own queue """
        with self._lock:
            if cb not in self._listeners:
                self._listeners.append(cb)

    def remove_listener(self, cb):
        with self._lock:
            if cb in self._listeners:
                self._listeners.remove(cb)

    def load_history(self, records):
        """ S1b: records of the history file (oldest first) go before the ones of this run """
        with self._lock:
            keep = list(self._history)
            self._history.clear()
            for rec in list(records or ())[-(self._history.maxlen or 0):]:
                if isinstance(rec, dict):
                    self._history.append(dict(rec))
            for rec in keep:
                self._history.append(rec)
            self._changed()

    def clear_history(self):
        with self._lock:
            self._history.clear()
            self._changed()

    # ------------------------------------------------------------------ read (any thread, copies)
    def _changed(self):
        self._generation += 1

    def generation(self) -> int:
        return self._generation

    def upcoming(self, n: int = 20, kinds=None, now: Optional[float] = None, include_disabled: bool = False) -> list:
        now = self._clock() if now is None else now
        with self._lock:
            rows = [e.public(now) for e in self._entries.values() if not kinds or e.kind in kinds]
        if not include_disabled:
            rows = [r for r in rows if r['enabled'] and not (r['suspended_until'] is not None
                                                             and r['suspended_until'] > now)]
        order = {KIND_DUE: 0, KIND_EVENT: 1, KIND_IMPOSSIBLE: 2, KIND_NONE: 3}
        rows.sort(key=lambda r: (r['next_due'] is None, r['next_due'] or 0.0, order.get(r['next_kind'], 9), r['eid']))
        return rows[:max(0, int(n))]

    def history(self, limit: int = 100, kinds=None, results=None, since: Optional[float] = None, eid=None) -> list:
        with self._lock:
            recs = list(self._history)
        out = []
        for rec in reversed(recs):
            if kinds and rec['kind'] not in kinds:
                continue
            if results and rec['result'] not in results:
                continue
            if since is not None and rec['ts'] < since:
                continue
            if eid is not None and rec['eid'] != eid:
                continue
            out.append(dict(rec))
            if len(out) >= limit:
                break
        return out

    def entry(self, eid: str) -> Optional[dict]:
        now = self._clock()
        with self._lock:
            e = self._entries.get(eid)
            if e is None:
                return None
            row = e.public(now)
        row['recent'] = self.history(10, eid=eid)
        return row

    def stats(self) -> dict:
        with self._lock:
            per_kind = {}
            for e in self._entries.values():
                per_kind[e.kind] = per_kind.get(e.kind, 0) + 1
            return dict(entries=per_kind, results=copy.deepcopy(self._stats), history=len(self._history),
                        history_max=self._history.maxlen, late_max_s=self._late_max, queued=len(self._queue))
