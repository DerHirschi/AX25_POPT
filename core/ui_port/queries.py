"""
S2 (Fern-GUI, M1): queries - what a user interface may read from the core. Always copies of plain data; a query
never reads live core data in the caller's thread.

Two kinds:
  * snapshot  hot state (channels, ports, alarms, counters). Built in the core tasker round, only when something
              changed (marked dirty by UI events, or every REFRESH_S as a fallback), as a frozen copy whose reference
              is swapped atomically: any thread reads it without a lock. Every new version publishes
              snapshot_changed(name, version).
  * job       everything else. Runs as a short job of the core's JobRunner: in the core tasker thread at once,
              from another thread the caller waits at most JOB_WAIT_S (QueryTimeout after that).

    @snapshot('channels', dirty_on=('channel_changed', 'livepath'))
    def _channels(core): return {...}

    @query('channel', args={'ch_id': int})
    def _channel(core, ch_id): return {...}

  * slow      (KOORDINATION>CORE-94) a job query with slow=True: DB reads, large tables. It runs in the JobRunner's
              worker thread, never in the caller's thread nor in the core round. query() returns the job id at
              once; the answer comes as job_done(name, ok, error, id, tag, result) - only to the asking client's
              subscriptions (tag), plain data of at most RESULT_MAX_BYTES in the wire form (JobFailed above).
              The token pattern (a slow command + a '<name>_result(token)' query, wizard.apply_result) stays valid.
              A network client's slow queries run in their own worker (jobs.py): they never hold up the local
              ones. At most RESULTS_WAITING_MAX results wait unread per subscription (events.py); a further one
              comes as ok=False 'result not delivered ...'. After a 'resync' a result may be lost: ask again.

Secrets (SECURITY>KOORDINATION-421, fern_gui.md 8): every answer to a network client - snapshot, job, slow,
async - goes through leaks.redact_result. A query whose answer is a secret by itself (the SYS password of
userdb.access, the passwords in cfg.get) carries secret_result=True and is refused for the network before it runs
(commands.refuse_secret), until secret_read exists.

    @query('userdb.search', role='operator', args={'text': str}, slow=True)
    def _search(core, text): return [...]          # in the worker thread: no live core objects without a lock

Tk-free, standard library only (Python >= 3.8).
"""
import datetime
import itertools
import logging
import threading
import time

from cfg.log_helpers import log_throttled
from cfg.logger_config import logger
from cli.conv_detect import conv_state
from core.ui_port import leaks, secret_gate
from core.ui_port.commands import (SECRET_REDACT, Command, CommandRefused, check_client, local_only_for,
                                   refuse_secret, role_rank)
from core.ui_port.jobs import JobFailed
from core.ui_port.jobs import _log_failure as _log_job_failure
from core.ui_port.plain import freeze, plain

JOB_WAIT_S = 0.5            # a local caller waits at most this long for a job query
# query_async, local (R73 PRIO, live: the routing window stayed empty): nobody waits blocked for an async answer, so
# its deadline is not JOB_WAIT_S (the limit of a blocking wait in the Tk thread) - a core round of 2.5 s let every
# answer run out at 0.5 s. A job query's answer may take this long (a core round over it is stuck anyway)
ASYNC_DEADLINE_S = 20.0
SLOW_DEADLINE_S = 60.0         # query_async (S3.4c): a slow query's answer on the client side at the latest
SNAP_NAMES_MAX = 64            # snapshot_versions (fern_gui.md 5.1b): names per call
REFRESH_S = 1.0             # snapshots without a dirty mark are built again after this long (counters, states)
RESULT_MAX_BYTES = 192 * 1024   # a slow query's result in the wire form (one wire message is at most 256 KiB)
_slow_numbers = itertools.count(1)


class QueryRefused(CommandRefused):
    """ unknown query, role too low, wrong arguments """


class QueryTimeout(TimeoutError):
    """ the core tasker did not answer within JOB_WAIT_S (busy or stopped) """


NET_ERROR = 'the query failed (details in the log of the station)'     # S1, off since 29.12. (error_text)


class _Query(Command):
    __slots__ = ('kind', 'dirty_on', 'refresh_s', 'any_thread')


SNAPSHOTS = {}      # name -> _Query (kind 'snapshot')
QUERIES = {}        # name -> _Query (kind 'snapshot' or 'job')


def _register(name, fnc, kind, role, args, dirty_on=(), local_only=None, refresh_s=None, slow=False,
              with_client=False, secret_result=False, any_thread=False):
    if name in QUERIES:
        raise ValueError(f'query {name!r} registered twice')
    if any_thread and (kind == 'snapshot' or slow):
        raise ValueError(f'{name!r}: any_thread is for short job queries only')
    role_rank(role)
    if with_client and kind == 'snapshot':
        raise ValueError(f'{name!r}: a snapshot is built once for every client - with_client is for queries only')
    q = _Query(name, fnc, role, slow, local_only_for(name, local_only), args, (fnc.__doc__ or '').strip(),
               with_client=with_client, secret_result=secret_result)
    q.kind, q.dirty_on, q.any_thread = kind, tuple(dirty_on), bool(any_thread)
    q.refresh_s = REFRESH_S if refresh_s is None else float(refresh_s)
    QUERIES[name] = q
    if kind == 'snapshot':
        SNAPSHOTS[name] = q
    return fnc


def snapshot(name: str, role: str = 'viewer', dirty_on=(), local_only=None, refresh_s=None,
             secret_result: bool = False):
    """ fnc(core) -> plain data; built in the core tasker round when marked dirty or after refresh_s (default
    REFRESH_S); the version goes up only when the value changed. local_only: None = local only, False = also from
    the network (S6, fail-closed since R66). secret_result: never to the network (421) """
    return lambda fnc: _register(name, fnc, 'snapshot', role, None, dirty_on, local_only, refresh_s,
                                 secret_result=secret_result)


def query(name: str, role: str = 'viewer', args=None, local_only=None, slow=False, with_client: bool = False,
          secret_result: bool = False, any_thread: bool = False):
    """ fnc(core, **args) -> plain data; runs as a short job in the core tasker round. local_only: None = local only (R66).
    slow=True: in the worker thread, the caller gets the job id and the answer as job_done.result (module text).
    with_client: fnc(core, client=id, **args) with the id of the asking client, from the dispatcher (R62b).
    secret_result: the answer is a secret by itself - refused for the network before it runs (421) """
    return lambda fnc: _register(name, fnc, 'job', role, args, local_only=local_only, slow=slow,
                                 with_client=with_client, secret_result=secret_result, any_thread=any_thread)


# R73 PRIO (routing window empty): queries that only copy data a worker published as a whole and never changes
# afterwards - safe in any thread. A local caller gets the answer at once in its own thread, not after the next
# core round. Every name here was checked for that; the flag on any other query is refused by a test.
ANY_THREAD_QUERIES = frozenset({'routing.status', 'routing.health', 'routing.snapshot', 'routing.link_addresses'})


def _any_thread(q, origin) -> bool:
    """ the query runs in the caller's thread: flagged, checked, and asked locally (the network keeps the job way
    and its wire form) """
    return origin == 'local' and bool(getattr(q, 'any_thread', False)) and q.name in ANY_THREAD_QUERIES


def _run_here(core, origin, rec, q, args, gate):
    """ an any_thread query in the caller's thread: the rate bucket of a snapshot, then the answer as a job gives
    it """
    refused = rec.take_rate()
    if refused:
        raise QueryRefused(f'{q.name}: {refused}')
    return _sized(q.name, _answer(origin, f'{rec.id}:?{q.name}', lambda: q.call(core, rec.id, args), gate),
                  _wire_bound(q, origin))


SNAPSHOT_SLOW_S = 0.1      # F6 (live log 2.127.88): a snapshot build over this is logged with its name
REFRESH_BUDGET_S = 0.1     # F6 step 2: snapshot builds per core round (the rest in the next round)


class Snapshots:
    """ name -> (version, frozen value). Written only by the core tasker (refresh), read by any thread """

    def __init__(self, core, events=None):
        self._core = core
        self._events = events
        self._data = {}                 # replaced as a whole: readers need no lock
        self._dirty = set(SNAPSHOTS)
        self._built_at = {}
        self._sub = None
        self.failed = 0

    def get(self, name: str) -> tuple:
        """ (version, frozen value); version 0 and None before the first build """
        return self._data.get(name, (0, None))

    def mark_dirty(self, name: str = None):
        if name is None:
            self._dirty.update(SNAPSHOTS)
        else:
            self._dirty.add(name)

    def _on_event(self, kind, fields):
        for name, q in SNAPSHOTS.items():
            if kind in q.dirty_on:
                self._dirty.add(name)
        if kind == 'resync':
            self.mark_dirty()

    def prime(self) -> int:
        """ builds the snapshots that have none yet, in the caller's thread and without subscribing to the bus
        (PoPTCore.set_gui: windows read them while they are built, before the first core round;
        GUI>KOORDINATION-295 a). Publishes nothing; the first round builds them all again. Number built """
        built = 0
        for name in sorted(SNAPSHOTS):
            if name in self._data:
                continue
            try:
                value = freeze(plain(SNAPSHOTS[name].fnc(self._core)))
            except Exception as ex:
                self.failed += 1
                log_throttled(logger, logging.ERROR, ('ui_snapshot', name), f"UI queries: snapshot '{name}' "
                              f"not built at the start: {ex!r}", exc_info=True)
                continue
            if name in self._data:      # a core round was quicker
                continue
            data = dict(self._data)
            data[name] = (1, value)
            self._data = data
            built += 1
        return built

    def refresh(self, now: float = None, budget_s: float = None) -> int:
        """ core tasker round: builds the dirty and the stale snapshots; number of new versions.
        F6 step 2: at most REFRESH_BUDGET_S per round (at least one snapshot). The one waiting longest (built
        longest ago, then by name) comes first; what the budget leaves stays due for the next round, so every due
        snapshot is built within len(SNAPSHOTS) rounds - a snapshot made dirty every round cannot starve the others """
        if self._sub is None and self._events is not None:
            kinds = {k for q in SNAPSHOTS.values() for k in q.dirty_on}
            # owner: the thread of the core round (refresh runs there); ui_task drains it (drain_owned) before
            # refresh - follow_round: also after the beat moved to another thread (R81, live v.100 queue full)
            self._sub = self._events.subscribe(self._on_event, name='snapshots', kinds=kinds, follow_round=True)
        now = time.monotonic() if now is None else now
        due = {n for n, q in SNAPSHOTS.items() if now - self._built_at.get(n, -1e9) >= q.refresh_s} | self._dirty
        self._dirty = set()
        changed = 0
        budget = REFRESH_BUDGET_S if budget_s is None else float(budget_s)
        order = sorted((n for n in due if n in SNAPSHOTS), key=lambda n: (self._built_at.get(n, -1e9), n))
        start = time.monotonic()
        for done, name in enumerate(order):
            if done and time.monotonic() - start >= budget:
                self._dirty.update(order[done:])        # the next round, first (they have the oldest builds)
                break
            self._built_at[name] = now
            began = time.monotonic()
            try:
                value = freeze(plain(SNAPSHOTS[name].fnc(self._core)))
            except Exception as ex:
                self.failed += 1
                log_throttled(logger, logging.ERROR, ('ui_snapshot', name), f"UI queries: snapshot '{name}' "
                              f"not built: {ex!r}", exc_info=True)
                continue
            finally:
                took = time.monotonic() - began
                if took >= SNAPSHOT_SLOW_S:     # F6: which snapshot holds the core round (throttled per name)
                    log_throttled(logger, logging.WARNING, ('ui_snapshot_slow', name),
                                  f"UI queries: snapshot '{name}' took {took:.2f} s in the core tasker")
            version, old = self._data.get(name, (0, None))
            if version and old == value:
                continue
            data = dict(self._data)
            data[name] = (version + 1, value)
            self._data = data
            changed += 1
            if self._events is not None:
                self._events.publish('snapshot_changed', name=name, version=version + 1)
        return changed

    def close(self):
        sub, self._sub = self._sub, None
        if sub is not None and self._events is not None:
            self._events.unsubscribe(sub)


def _check(core, origin, role, name, args, client, reveal=False):
    """ the checks of every query before anything runs (QueryRefused): client (M2), name, role, local_only from
    'net' (fail-closed), arguments, then the gate of a reveal (S4 secret_read: step-up, brake). query and
    query_async share them (S3.4c). Returns (rec, q, args, gate); gate None: no reveal (redacted for 'net') """
    try:
        rec = check_client(core, origin, role, client)
    except CommandRefused as ex:
        raise QueryRefused(str(ex)) from None
    q = QUERIES.get(name)
    if q is None:
        raise QueryRefused(f'unknown query {name!r}')
    if role_rank(role) < role_rank(q.role):
        raise QueryRefused(f"{name}: needs role '{q.role}'")
    from core.ui_port import net_admin
    if q.local_only and origin != 'local' and role_rank(role) < role_rank('admin'):
        raise QueryRefused(f'{name}: {net_admin.LOCAL_TEXT}')
    try:
        args = q.check_args(args, origin)
        why = net_admin.refusal(q, origin, role, args, rec)
        if why:
            raise QueryRefused(f'{name}: {why}')
        need = net_admin.step_up_need(q, args, rec) if origin != 'local' else ''
        if (need == 'always' or (need == 'switch' and secret_gate.step_up_on())) and not secret_gate.step_up_ok(rec):
            raise QueryRefused(f'{secret_gate.STEP_UP_REQUIRED}: {name}: enter the password again')
        gate = secret_gate.open_gate(rec, origin, role, q, args, reveal=reveal)
        refuse_secret(q, origin, gate)
        if gate is None:
            gate = secret_gate.standing(rec, origin, role)      # PRIO 137: an admin on a safe transport: plain
            if gate is not None and q.secret_result == SECRET_REDACT:
                gate = secret_gate.MASKED       # WEB>CORE-20: plain but the secrets ('***' until a reveal)
    except (CommandRefused, secret_gate.Refused) as ex:
        raise QueryRefused(str(ex)) from None
    return rec, q, args, gate


def snapshot_versions(core, origin: str, role: str, names) -> dict:
    """ fern_gui.md 5.1b: {name: version} of the snapshots this origin and role may read; a name that is unknown,
    no snapshot, local_only for this origin or above the role is missing (no hint why). ValueError for more than
    SNAP_NAMES_MAX names or not a list/tuple of str. Never waits; a check that raises leaves the name out """
    if not isinstance(names, (list, tuple)) or len(names) > SNAP_NAMES_MAX \
            or not all(type(n) is str for n in names):
        raise ValueError(f'snapshot_versions: a list of at most {SNAP_NAMES_MAX} names')
    snaps = getattr(core, 'ui_snapshots', None)
    out = {}
    for name in names:
        try:
            if not may_read_snapshot(name, origin, role):
                continue
            out[name] = int(snaps.get(name)[0]) if snaps is not None else 0
        except Exception as ex:     # noqa: BLE001  fail-closed: the name is left out
            logger.debug(f'UI snapshot_versions: {name} left out: {ex!r}')
    return out


def may_read_snapshot(name, origin: str, role: str) -> bool:
    """ may a client of this origin and role read the snapshot name (the checks of _check that need no
    arguments: role, local_only - shut below admin, the net_admin table for a network admin -, no secret answer
    to the net). snapshot_versions and snapshot_changed (events, GCV-26) share it: who may read a snapshot also
    learns of its new versions, nobody else. Unknown name, any error: False """
    try:
        q = SNAPSHOTS.get(name) if isinstance(name, str) else None
        if q is None or role_rank(role) < role_rank(getattr(q, 'role', None) or 'admin') \
                or _net_refused(q, origin, role):
            return False
        return not (getattr(q, 'secret_result', None) and origin != 'local')
    except Exception:       # noqa: BLE001  fail-closed
        return False


_async_numbers = itertools.count(1)


def submit_query(core, origin: str, role: str, name: str, args=None, client: str = '', deliver=None,
                 reveal: bool = False, marks: dict = None):
    """ S3.4c query_async, core side: the same checks as run_query (QueryRefused before anything runs), then the
    query is queued and never waited for. A snapshot: ('value', frozen value) at once; R73: a local any_thread
    query ('value', answer) or ('failed', error text) at once, in the caller's thread. Else ('job', job id):
    deliver(ok, error, value) is called once from the job's thread (LocalClient), or - deliver None (the network)
    - the answer goes out as job_done with result to this client only (tag = client id). At most
    clients.MAX_OPEN_ASYNC open per client, a result at most RESULT_MAX_BYTES (not a local_only one asked here,
    _wire_bound); over the net only general error
    texts (S1). reveal: S4 secret_read (secret_gate) - a granted one sends job_done with secret=True. marks: see
    _mark """
    rec, q, args, gate = _check(core, origin, role, name, args, client, reveal)
    _mark(marks, gate)
    if q.kind == 'snapshot':
        refused = rec.take_rate()
        if refused:
            raise QueryRefused(f'{name}: {refused}')
        snaps = getattr(core, 'ui_snapshots', None)
        if snaps is None:
            raise QueryRefused(f'{name}: the core keeps no snapshots')
        return 'value', _for(origin, snaps.get(name)[1], gate)
    if _any_thread(q, origin):
        try:
            return 'value', _run_here(core, origin, rec, q, args, gate)
        except QueryRefused:
            raise
        except JobFailed as ex:
            return 'failed', str(ex)
        except Exception as ex:         # noqa: BLE001  as a failed job: logged (first time with traceback), not raised
            _log_job_failure(f'{rec.id}:?{name}', ex)
            return 'failed', f'{type(ex).__name__}: {ex}'
    jobs = getattr(core, 'ui_jobs', None)
    if jobs is None:
        raise QueryRefused(f'{name}: the core takes no queries (no job runner)')
    refused = rec.take_async()
    if refused:
        # SOLL 3: only a name of the registry (q.name), keyed per account and name - both bounded
        log_throttled(logger, logging.WARNING, ('ui_async_full', rec.origin, rec.account, q.name),
                      f"UI queries: '{q.name}' of {rec.id} refused: {refused}")
        raise QueryRefused(f'{name}: {refused}')
    label = f'{rec.id}:?{name}:a{next(_async_numbers)}'
    bound = _wire_bound(q, origin)
    ended = []
    key = []                            # (client id, job id) in _OPEN_ASYNC once queued (give_up)

    def end(ok, error, value):
        with _OPEN_ASYNC_LOCK:
            if ended:
                return
            ended.append(True)
            if key:
                _OPEN_ASYNC.pop(key[0], None)
        rec.async_done()
        if deliver is not None:
            try:
                deliver(ok, error, value)
            except Exception as ex:     # the client's own fault: never into the job runner
                logger.error(f"UI queries: delivery of '{label}' failed: {ex!r}", exc_info=True)

    def job():
        if deliver is None:
            try:
                value = _sized(name, _answer(origin, label, lambda: q.call(core, rec.id, args), gate), bound,
                               limit=_limit_of(rec))
                _still_allowed(core, rec, q)
                return value
            finally:
                end(True, '', None)
        try:
            value = _sized(name, _answer(origin, label, lambda: q.call(core, rec.id, args), gate), bound,
                           limit=_limit_of(rec))
        except JobFailed as ex:
            end(False, str(ex), None)
        except Exception as ex:         # local: the text as for a failed job (for the sysop)
            end(False, f'{type(ex).__name__}: {ex}', None)
        else:
            end(True, '', value)
    job.on_drop = lambda: end(False, 'not run (shutdown)', None)
    job.secret = gate is not None       # job_done carries secret=True (S4: the client caches and logs it never)
    job_id = jobs.submit(label, job, slow=bool(q.slow), tag=rec.id, lane=origin, notify=deliver is None,
                         with_result=deliver is None)
    if not job_id:
        rec.async_done()
        raise QueryRefused(f'{name}: not queued (queue full or shutdown)')
    if deliver is not None:
        with _OPEN_ASYNC_LOCK:
            if not ended:               # it may have run already (a worker thread)
                key.append((rec.id, job_id))
                _OPEN_ASYNC[key[0]] = (jobs, label, end)
    return 'job', job_id


# R69 (Testwache 7796faf54, smoke 'too many open queries' of the local GUI): a LocalClient that gives a query_async
# ticket up (its deadline, cancel, close) frees the core's place too - the job still waiting is taken out of the
# queue. Before, the client's ticket was free at once, the core's place only when the busy job runner reached the
# job: the core counted more open queries than the client knew of and refused. Only for this process' clients
# (deliver); a network client's job_done goes out by itself (its limits stay as they are, Security)
_OPEN_ASYNC = {}                        # (client id, job id) -> (job runner, job name, end)
_OPEN_ASYNC_LOCK = threading.Lock()
GIVEN_UP = 'given up by the client'


def give_up(client_id: str, job_id: int) -> bool:
    """ the client no longer wants the answer of its query_async job: a job still waiting is taken out of the
    queue and its open place freed (True); a running or ended one ends by itself (False). Never raises """
    with _OPEN_ASYNC_LOCK:
        entry = _OPEN_ASYNC.get((client_id, job_id))
    if entry is None:
        return False
    jobs, label, end = entry
    try:
        taken = bool(jobs.discard(label))
    except Exception as ex:     # noqa: BLE001  the place is freed when the job ends: only logged
        log_throttled(logger, logging.WARNING, ('ui_async_give_up',), f'UI queries: give_up {label!r}: {ex!r}')
        return False
    if taken:
        end(False, GIVEN_UP, None)      # the ticket is gone already: the delivery is dropped by the book
    return taken


def _mark(marks, gate):
    """ R78 (GUI-2>KOORDINATION-259, KOORDINATION>CORE-166): marks['secret'] from the very gate that decides what
    the answer shows - the listener marks an answer that went out plain (not redacted) as secret (never cached or
    logged by the client). Taken here, not decided a second time: a step-up that ends between two decisions must
    not let a plain answer go out unmarked. A gate that cannot be read counts as secret (fail-closed) """
    if marks is None:
        return
    try:
        marks['secret'] = gate is not None and getattr(gate, 'secret', True) is not False
    except Exception:       # noqa: BLE001  fail-closed: marked
        marks['secret'] = True


def run_query(core, origin: str, role: str, name: str, args=None, client: str = '', reveal: bool = False,
              marks: dict = None):
    """ the query's answer (plain data, a snapshot frozen). Refused before anything runs (QueryRefused): an unknown
    client (M2), name, role, local_only from 'net', arguments, too many open or too many queries of this client (M3).
    QueryTimeout after JOB_WAIT_S: the job is then dropped, not run later. An error of the query reaches a local
    caller as it is; a network caller gets JobFailed with a general text, the details go to the local log (S1).
    reveal (S4 secret_read, net admin): the answer unredacted but for leaks.NEVER_READ, audited; refused by the gate
    (StepUpRequired, brake) like the other checks. A slow query's job_done then carries secret=True. marks (a dict,
    the listener): 'secret' set from the gate of this answer (_mark) """
    rec, q, args, gate = _check(core, origin, role, name, args, client, reveal)
    _mark(marks, gate)
    if q.kind == 'snapshot':
        refused = rec.take_rate()
        if refused:
            raise QueryRefused(f'{name}: {refused}')
        snaps = getattr(core, 'ui_snapshots', None)
        if snaps is None:
            raise QueryRefused(f'{name}: the core keeps no snapshots')
        return _for(origin, snaps.get(name)[1], gate)
    if q.slow:
        return _run_slow(core, origin, rec, q, args, gate)
    if _any_thread(q, origin):
        return _run_here(core, origin, rec, q, args, gate)
    if threading.current_thread() is getattr(core, 'ui_tasker_thread', None):
        return _answer(origin, f'{rec.id}:?{name}', lambda: q.call(core, rec.id, args), gate)
    jobs = getattr(core, 'ui_jobs', None)
    if jobs is None:
        raise QueryRefused(f'{name}: the core takes no queries (no job runner)')
    refused = rec.take_query()
    if refused:
        raise QueryRefused(f'{name}: {refused}')
    done, box, lock = threading.Event(), {'expired': False, 'freed': False}, threading.Lock()

    def free():
        """ the open place goes back once: at the timeout at once, else when the job ended (CORE-109: a query
        that gave up held its place until the core reached the job) """
        with lock:
            if box['freed']:
                return
            box['freed'] = True
        rec.query_done()

    def job():
        try:
            if box['expired']:          # the caller gave up: do not run it any more (M3)
                return
            box['value'] = _answer(origin, f'{rec.id}:?{name}', lambda: q.call(core, rec.id, args), gate)
        except Exception as ex:         # handed to the caller, not logged as a failed job
            box['error'] = ex
        finally:
            free()
            done.set()
    job.on_drop = free
    label = f'{rec.id}:?{name}:{id(done)}'
    job_id = jobs.submit(label, job, notify=False, lane=origin)
    if not job_id:
        free()
        raise QueryRefused(f'{name}: not queued (queue full or shutdown)')
    if not done.wait(JOB_WAIT_S):
        box['expired'] = True
        free()
        # CORE-112: out of the queue too - else one account fills the shared net queue with jobs nobody waits for
        # and locks the other accounts out (429); a job already running ends by itself and is not counted
        jobs.discard(label)
        raise QueryTimeout(f'{name}: no answer from the core within {JOB_WAIT_S} s')
    if 'error' in box:
        raise box['error']
    if 'value' not in box:              # the job ended without an answer (a BaseException in the core tasker)
        raise QueryRefused(f'{name}: no answer')
    return box['value']


def _run_slow(core, origin, rec, q, args, gate=None) -> int:
    """ queues a slow query on the worker thread; its job id. The answer goes out as job_done.result """
    jobs = getattr(core, 'ui_jobs', None)
    if jobs is None:
        raise QueryRefused(f'{q.name}: the core takes no queries (no job runner)')
    refused = rec.take_query()          # open until the job ended: a client's slow queries count as open (M3)
    if refused:
        raise QueryRefused(f'{q.name}: {refused}')
    name = f'{rec.id}:?{q.name}:{next(_slow_numbers)}'

    def job():
        try:
            value = _sized(q.name, _answer(origin, name, lambda: q.call(core, rec.id, args), gate),
                           _wire_bound(q, origin), limit=_limit_of(rec))
            if origin != 'local':
                _still_allowed(core, rec, q)    # SECURITY>CORE-49: the rights at the result, not only at the start
            return value
        finally:
            rec.query_done()
    job.on_drop = rec.query_done        # dropped at shutdown, never run: free the open count (Security-261 S2)
    job.secret = gate is not None       # job_done carries secret=True (S4)
    job_id = jobs.submit(name, job, slow=True, tag=rec.id, lane=origin, with_result=True)
    if not job_id:
        rec.query_done()
        raise QueryRefused(f'{q.name}: not queued (queue full or shutdown)')
    return job_id


def _still_allowed(core, rec, q):
    """ SECURITY>CORE-48 MUSS 3: at the delivery the login must still be there (logout, account off, role change
    end its record) and its role must still cover the name - else no result goes out """
    from core.ui_port.clients import registry
    cur = registry(core).get(rec.id)
    if cur is not rec or role_rank(cur.role) < role_rank(q.role) or _net_refused(q, rec.origin, cur.role):
        raise JobFailed('no longer allowed')


def names_for(origin: str, role: str) -> list:
    """ the queries a client of this origin and role may ask (the checks of _check that need no arguments: role,
    local_only, the net_admin table); sorted. The remote GUI gets them with its login: its own process has only the
    base queries in QUERIES (the core loads the area modules, core/ui_port/areas.py), so has_query asks this list """
    out = []
    for name, q in QUERIES.items():
        try:
            if role_rank(role) < role_rank(q.role):
                continue
        except CommandRefused:
            continue
        if _net_refused(q, origin, role):     # local_only: shut below admin, the net_admin table for admin
            continue
        out.append(name)
    return sorted(out)


def _net_refused(q, origin, role) -> bool:
    """ local_only for this origin and role (S4 net_admin: open for a network admin but for the core's table;
    the argument rules ran at the start) """
    if not q.local_only or origin == 'local':
        return False
    from core.ui_port import net_admin
    return bool(net_admin.refusal(q, origin, role, probe=True))


def _wire_bound(q, origin) -> bool:
    """ PRIO 131 (live: routing.snapshot of ~150 NET/ROM nodes, 260 KB, failed without a log line - the routing
    window's network view stayed empty): a local_only query asked in this process never goes on the wire, its
    answer needs no wire bound (and no wire form built only to measure it) """
    return not (origin == 'local' and getattr(q, 'local_only', False))


def _limit_of(rec) -> int:
    """ fern_gui.md §5.3: a remote login that fetches large results in parts takes a slow result up to its
    result_max (set by the listener at the login); everyone else RESULT_MAX_BYTES """
    got = getattr(rec, 'result_max', None)
    if isinstance(got, bool) or not isinstance(got, int) or got <= RESULT_MAX_BYTES:
        return RESULT_MAX_BYTES
    return got


def _sized(name, value, bound: bool = True, limit=None):
    """ the answer, if its wire form fits into limit (RESULT_MAX_BYTES) - else JobFailed (no partial answer);
    bound False: as it is (_wire_bound) """
    if not bound:
        return value
    from core.ui_port import wire
    limit = RESULT_MAX_BYTES if limit is None else limit
    size = len(wire.dumps(value).encode('utf-8'))
    if size > limit:
        # KOORDINATION P131: every 'result too large' in the log (name and size), once a minute per name - the
        # callers gave it to the client only, the routing window dropped it without a word
        log_throttled(logger, logging.WARNING, ('ui_result_too_large', name),
                      f"UI queries: '{name}' result too large ({size} bytes, at most {limit})")
        raise JobFailed(f'{name}: result too large ({size} bytes, at most {limit})')
    return value


def _for(origin, value, gate=None):
    """ 421: what a network client gets - secret and address values redacted (leaks.redact_result); local as it is.
    gate (S4 secret_read): unredacted but for leaks.NEVER_READ, with its audit line """
    if origin == 'local':
        return value
    return gate.out(plain(value)) if gate is not None else leaks.redact_result(value)


def _answer(origin, label, fnc, gate=None):
    """ plain copy of the answer; for 'net' redacted (421; a granted reveal: gate.out); an error as locally
    ('Type: text', secret values '***': leaks.error_text - S1 off by the user's decision, KOORDINATION>CORE-205;
    addresses '***' too without a gate only with gui.error_addresses_plain off, KOORDINATION>CORE-216) """
    if origin == 'local':
        return plain(fnc())
    try:
        value = plain(fnc())
        return gate.out(value) if gate is not None else leaks.redact_result(value)
    except JobFailed:
        raise
    except Exception as ex:
        from core.ui_port.jobs import expected_refusal
        if not expected_refusal(ex):     # a wanted refusal (QueryRefused / CommandRefused): INFO by the job runner
            log_throttled(logger, logging.ERROR, ('ui_net_query', label), f"UI queries: '{label}' failed: {ex!r}",
                          exc_info=True)
        raise JobFailed(leaks.error_text(ex, plain=gate is not None or _err_addresses_plain())) from None


def _err_addresses_plain() -> bool:
    """ KOORDINATION>CORE-216: the switch gui.error_addresses_plain (default on: addresses in error texts plain) """
    from core.ui_port import net_admin
    return net_admin.error_addresses_plain()


# ---------------------------------------------------------------------------------------------- the queries
# First examples (S2 Auftrag 1); the window orders add theirs here, grouped by area.

def _conn_port_id(conn):
    port_id = getattr(conn, 'port_id', None)
    if port_id is None:
        port_id = getattr(getattr(conn, 'own_port', None), 'port_id', None)
    return port_id


def _epoch(value):
    if isinstance(value, datetime.datetime):
        return value.timestamp()
    return float(value) if type(value) in (int, float) else None


def _conn_row(ch_id, conn) -> dict:
    link = getattr(conn, 'LINK_Connection', None)
    return {
        'ch_id': int(ch_id),
        'my_call': str(getattr(conn, 'my_call_str', '') or ''),
        'to_call': str(getattr(conn, 'to_call_str', '') or ''),
        'port_id': _conn_port_id(conn),
        'is_link': bool(getattr(conn, 'is_link', False)),
        'digi_call': str(getattr(conn, 'digi_call', '') or ''),
        'cli_type': str(getattr(conn, 'cli_type', '') or ''),
        'bell': bool(getattr(conn, 'noty_bell', False)),
        'rnr': bool(getattr(conn, 'is_RNR', False)),
        # GUI>KOORDINATION-294 Q1: channel buttons, side frame, channel switch
        'time_start': _epoch(getattr(getattr(conn, 'cli', None), 'time_start', None)),
        'link_ch': int(getattr(link, 'ch_index', 0) or 0) if link is not None else None,
        'pipe': getattr(conn, 'pipe', None) is not None,
        # no UserDB name here (KOORDINATION, 24.12.): user data, not for net viewers - channel_detail has it
        'port_name': str(getattr(conn, 'port_name', '') or ''),
        # GUI>KOORDINATION-301 (3): the QSO lines of a connection without channel/channel_detail jobs
        'uid': str(getattr(conn, 'uid', '') or ''),
        'gen': _conn_gen(conn),         # P151: this connection object (a reconnect of the same pair: a new gen)
        'incoming': _incoming(conn),
        # PRIO 113 (R75): the remote station in a converse - 'detected' (its node), 'here' (ours), '' none
        'conv': conv_state(conn),
    }


def _conn_gen(conn) -> int:
    from core.ui_port.conn_gen import gen
    return gen(conn)


def _incoming(conn):
    """ True incoming, False outgoing, None unknown: the property is_incoming_conn, not the method
    is_incoming_connection() (AX25Conn: l3_state_id == 1, R68); the rule of core/connection_manager.conn_incoming """
    value = getattr(conn, 'is_incoming_conn', None)
    if value is None:
        value = getattr(conn, 'is_incoming_connection', None)
        value = value() if callable(value) else value
    return value if isinstance(value, bool) else None


@snapshot('channels', local_only=False, dirty_on=('channel_changed', 'livepath', 'alarm'))
def _channels(core):
    """ {ch_id: row} of the channels with a connection (row: calls, port, link, digi, cli, bell, rnr, start time
        (epoch), channel of the linked connection, pipe, the station's name from the UserDB, port name; path: the live
        path [{call, kind, proven, since}] of the channel, NETZ_LAGEBILD 4.2 D1) """
    store = getattr(core, 'net_live', None)
    out = {}
    for ch_id, conn in sorted(core.get_all_connections().items()):
        if conn is not None:
            out[ch_id] = row = _conn_row(ch_id, conn)
            row['path'] = store.path(ch_id) if store is not None else []
    return out


@snapshot('ports', local_only=False, dirty_on=('port_block_hit',))
def _ports(core):
    """ {port_id: row} of the ports (row: name, type, running, virtual: no radio port - Telnet, TNC2 emulation,
        internal; connections: number (a restart disconnects them), multi_ch_master: the master port of a Multi-CH
        slave else None, dual_primary, mcast: the port of the MCast server; radio: a radio channel (not AXIP/
        Telnet), baud, calls: the own station calls on the port; device_state (running/reconnecting/failed/closed,
        '' unknown) and device_retries: reconnect attempts after a device loss) """
    out = {}
    get_mcast = getattr(core, 'get_mcast_server', None)
    mcast = get_mcast() if callable(get_mcast) else None
    get_mcast_id = getattr(mcast, 'get_mcast_port_id', None)
    mcast_id = get_mcast_id() if callable(get_mcast_id) else None
    for port_id, port in sorted(getattr(core.port_manager, 'ax25_ports', {}).items()):
        if port is None:
            continue
        cfg = getattr(port, '_port_cfg', None)
        cfg = cfg if isinstance(cfg, dict) else {}
        is_primary = getattr(port, 'is_dualPort_primary', None)
        conns = getattr(port, 'connections', None)
        out[int(port_id)] = {'port_id': int(port_id), 'name': str(getattr(port, 'portname', '') or ''),
                             'type': str(getattr(port, 'port_typ', '') or ''),
                             'running': bool(getattr(port, 'device_is_running', False)),
                             'virtual': getattr(port, 'is_virtual_port', False) is True,
                             'connections': len(conns) if isinstance(conns, dict) else 0,
                             'multi_ch_master': (int(cfg.get('parm_kiss_multi_master', -1))
                                                 if cfg.get('parm_kiss_multi_ch', False) is True else None),
                             'dual_primary': callable(is_primary) and is_primary() is True,
                             'mcast': mcast_id is not None and mcast_id == port_id,
                             'radio': str(cfg.get('parm_PortTyp', getattr(port, 'port_typ', '')) or '').upper()
                             not in ('AXIP', 'TELNET'),
                             'baud': _baud(cfg.get('parm_baud', 1200)),
                             'calls': _port_calls(core, port_id)}
        out[int(port_id)].update(_device(port))
    return out


def _device(port) -> dict:
    """ GUI>KOORDINATION-302 (4): the device state of a port (ax25Port.device_status: plain attributes) """
    fnc = getattr(port, 'device_status', None)
    try:
        st = fnc() if callable(fnc) else {}
    except Exception:       # noqa: a snapshot row never fails on one port
        st = {}
    st = st if isinstance(st, dict) else {}
    retries = st.get('retries', 0)
    return {'device_state': str(st.get('state', '') or ''),
            'device_retries': retries if type(retries) is int and retries > 0 else 0}


def _baud(value) -> int:
    return value if isinstance(value, int) and not isinstance(value, bool) and value > 0 else 1200


def _port_calls(core, port_id) -> list:
    """ the own station calls on a port (monitor port filter, UI send targets) """
    try:
        calls = core.api.get_stat_calls_fm_port(port_id)
        return [str(c) for c in calls] if isinstance(calls, (list, tuple)) else []
    except Exception:       # noqa: a snapshot row never fails on one port
        return []


@query('channel', local_only=False, args={'ch_id': int})
def _channel(core, ch_id):
    """ one channel in more detail (PacLen, MaxFrame, incoming); None without a connection """
    conn = core.get_all_connections().get(ch_id)
    if conn is None:
        return None
    row = _conn_row(ch_id, conn)
    row.update({'pac_len': int(getattr(conn, 'parm_PacLen', 0) or 0),
                'max_frame': int(getattr(conn, 'parm_MaxFrame', 0) or 0)})
    row['incoming'] = _incoming(conn)
    return row
