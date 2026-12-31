"""
JobRunner: commands of a user interface that are more than a flag (thread rule 3, S1).

    runner.submit('port_reinit', fnc)              short job: runs in the next core tasker round (run_fast())
    runner.submit('db_query', fnc, slow=True)       long job (I/O, DB, port reinit): its own worker thread - one for
                                                    the local lane, one for 'net' (a network client's slow job never
                                                    holds up the local sysop's; SECURITY>KOORDINATION-261 S1)
    runner.submit('db_query:web7', fnc, tag='web7') returns the job id (0 = refused); job_done carries id and tag,
                                                    so a user interface finds the session that asked (WEB>CORE-5 W3)

submit() never blocks and never runs the job in the caller's thread. A job of the same name that still waits is
not queued twice (False). The result goes out as UI event job_done(name, ok, error), never as a return value:
with Tk the core tasker runs in the GUI thread, so a long job there would freeze the window.

Tk-free, standard library only (Python >= 3.8).
"""
import logging
import re
import threading
import time
from collections import deque

from cfg.log_helpers import Throttle, log_throttled
from cfg.logger_config import logger

JOBS_MAX = 50               # waiting jobs per queue
NET_JOBS_MAX = 24           # waiting jobs of network clients per queue (S2 security M3: the local sysop keeps room);
                            # an account holds at most 2 + 8, so two cannot fill it (SECURITY>CORE-52)
LANES = ('local', 'net')
FAST_BUDGET_S = 0.05        # run_fast(): at most this long per round
SLOW_IDLE_S = 30.0          # the worker thread ends after this long without work (started again on demand)
FAIL_REPEAT_S = 600.0       # a job that fails the same way again: one line (no traceback) per 10 min with a count
FAIL_KEYS_MAX = 500

_fail_seen = set()          # (job name, exception class) with a full traceback written already
_fail_throttle = Throttle(FAIL_REPEAT_S)


_RUN_NO = re.compile(r':a?\d+$')


def _log_failure(name: str, ex: Exception):
    """ live log: a UI query that always fails (every 0.5 s) wrote a full traceback each time. The first one per
    (name, exception class) in full, later ones throttled with a count and without the traceback. """
    # the key without the job's running number ('local1:?security.window:110', ':a7'): else every job of a query
    # that fails each 0.5 s is a new key and writes its full traceback (live log 26.12., 183 lines in 1 h 30 min)
    key = (_RUN_NO.sub('', str(name)), type(ex).__name__)
    if key not in _fail_seen:
        if len(_fail_seen) < FAIL_KEYS_MAX:
            _fail_seen.add(key)
        _fail_throttle.allow(('ui_job',) + key)     # starts the interval: the next line comes after it
        logger.error(f"UI jobs: '{name}' failed: {ex!r}", exc_info=True)
        return
    log_throttled(logger, logging.ERROR, ('ui_job',) + key, f"UI jobs: '{name}' failed again: {ex!r}",
                  throttle=_fail_throttle)


def expected_refusal(ex) -> bool:
    """ KOORDINATION (GCV-4 acceptance, class C): CommandRefused / QueryRefused raised inside a handler is a wanted
    refusal (the rule said no), logged like JobFailed - INFO, one line - never as a fault with a traceback """
    try:
        from core.ui_port.commands import CommandRefused
        from core.ui_port.queries import QueryRefused
    except Exception:       # noqa: BLE001  half-imported facade: count it as a fault (logged in full)
        return False
    return isinstance(ex, (CommandRefused, QueryRefused))


class JobFailed(Exception):
    """ an expected failure of a job (a stale config version, a refused value): job_done ok=False with str(ex) as
    error, logged as INFO without a traceback - not a fault of the core """


RESULT_LOST = 'ran, result not received'      # the caller's text: done(True, f'{RESULT_LOST}: {why}', None)


def lost_text(why) -> str:
    return f'{RESULT_LOST}: {why}' if why else RESULT_LOST


class ResultLost(Exception):
    """ fern_gui.md §5.3 M1 (TW-R77-2): the job ran, but its result cannot reach the caller (too large) - job_done
    keeps ok True, result None and result_lost says why; never ok False, which would invite sending it again """


class JobRunner:

    def __init__(self, events=None, maxlen: int = JOBS_MAX):
        self._events = events
        self._maxlen = int(maxlen)
        self._fast = deque()
        self._slow = deque()
        self._fast_net = deque()        # S2 M3: network clients wait in their own lane, after the local one
        self._slow_net = deque()
        self._net_maxlen = min(self._maxlen, NET_JOBS_MAX)
        self._names = set()             # names waiting in either queue
        self._lock = threading.Lock()
        self._wakes = {'local': threading.Event(), 'net': threading.Event()}
        self._threads = {'local': None, 'net': None}     # one slow worker per lane
        self._stopped = False
        self._next_id = 0
        # TB-FG-3 (WEB>CORE-22): called after a fast job was queued, from the submitting thread - the core tasker
        # without GUI wakes up for it (core_tasker.wake_ui) instead of finishing its 0.25 s sleep. Must not block
        self.on_fast = None

    # ------------------------------------------------------------ any thread
    def submit(self, name: str, fnc, slow: bool = False, tag=None, notify: bool = True, lane: str = 'local',
               with_result: bool = False) -> int:
        """ job id (> 0), or 0 when refused (same name still waiting, queue full, shutdown).
        notify=False: no job_done (S2 query jobs: the caller waits for the result itself).
        with_result: job_done carries result = what fnc returned (None when it failed; slow queries, CORE-94).
        lane 'net': a network client's job - its own, smaller queue, run after the local ones (S2 M3) """
        name = str(name)
        if lane not in LANES:
            raise ValueError(f'unknown job lane {lane!r}')
        net = lane == 'net'
        with self._lock:
            if self._stopped or name in self._names:
                return 0
            q = (self._slow_net if slow else self._fast_net) if net else (self._slow if slow else self._fast)
            if len(q) >= (self._net_maxlen if net else self._maxlen):
                full = True
            else:
                full = False
                self._next_id += 1
                job_id = self._next_id
                q.append((name, fnc, job_id, tag, notify, with_result))
                self._names.add(name)
                if slow:
                    self._ensure_worker('net' if net else 'local')
        if full:
            log_throttled(logger, logging.WARNING, ('ui_jobs_full', bool(slow), lane),
                          f"UI jobs: {lane} {'slow' if slow else 'fast'} queue full, '{name}' refused")
            return 0
        if slow:
            self._wakes['net' if net else 'local'].set()
        else:
            wake = self.on_fast
            if wake is not None:
                try:
                    wake()
                except Exception as ex:     # noqa: BLE001  the job is queued; the next round runs it anyway
                    log_throttled(logger, logging.WARNING, ('ui_jobs_wake',), f'UI jobs: wake-up failed: {ex!r}')
        return job_id

    def discard(self, name: str) -> bool:
        """ a waiting job taken out before it ran (its caller gave up: a query past JOB_WAIT_S). True if it was
        still waiting; it then counts nowhere any more, also not in the shared net queue (KOORDINATION>CORE-112) """
        name = str(name)
        with self._lock:
            if name not in self._names:
                return False
            for q in (self._fast_net, self._fast, self._slow_net, self._slow):
                for job in q:
                    if job[0] == name:
                        q.remove(job)
                        self._names.discard(name)
                        return True
        return False

    def waiting(self) -> int:
        return len(self._fast) + len(self._slow) + len(self._fast_net) + len(self._slow_net)

    # ------------------------------------------------------------ core tasker
    def run_fast(self, budget_s: float = FAST_BUDGET_S) -> int:
        deadline = time.monotonic() + budget_s
        n = 0
        while True:
            with self._lock:
                q = self._fast or self._fast_net      # local first (S2 M3)
                if not q:
                    break
                job = q.popleft()
                self._names.discard(job[0])
            self._run(*job)
            n += 1
            if time.monotonic() >= deadline:
                break
        return n

    # ------------------------------------------------------------ worker
    def _ensure_worker(self, lane: str):
        """ under _lock """
        th = self._threads[lane]
        if th is None or not th.is_alive():
            name = 'ui_jobs' if lane == 'local' else 'ui_jobs_net'
            th = self._threads[lane] = threading.Thread(target=self._worker, args=(lane,), name=name, daemon=True)
            th.start()

    def _worker(self, lane: str = 'local'):
        q, wake = (self._slow, self._wakes['local']) if lane == 'local' else (self._slow_net, self._wakes['net'])
        while True:
            with self._lock:
                job = q.popleft() if q else None
                if job is not None:
                    self._names.discard(job[0])
                elif self._stopped:
                    return
                else:
                    wake.clear()            # under the lock: a submit() after this sets it again
            if job is not None:
                self._run(*job)
                continue
            if not wake.wait(SLOW_IDLE_S):
                with self._lock:
                    if not q:
                        self._threads[lane] = None
                        return

    def _run(self, name: str, fnc, job_id: int = 0, tag=None, notify: bool = True, with_result: bool = False):
        ok, error, result, lost = True, '', None, ''
        try:
            result = fnc()
        except ResultLost as ex:
            lost = str(ex) or 'result not received'
            logger.info(f"UI jobs: '{name}' ran, result not received: {lost}")
        except JobFailed as ex:
            ok, error, result = False, str(ex), None
            logger.info(f"UI jobs: '{name}' refused: {error}")
        except Exception as ex:
            ok, error, result = False, f"{type(ex).__name__}: {ex}", None
            if expected_refusal(ex):
                logger.info(f"UI jobs: '{name}' refused: {error}")      # a wanted refusal: no ERROR, no traceback
            else:
                _log_failure(name, ex)
        if self._events is not None and notify:
            # error: 'Type: text' of the exception - for the sysop, it may name paths (W4)
            if with_result and lost:
                self._events.publish('job_done', name=name, ok=ok, error=error, id=job_id, tag=tag, result=None,
                                     result_lost=lost)
            elif with_result and getattr(fnc, 'secret', False):     # S4 secret_read: a revealed answer
                self._events.publish('job_done', name=name, ok=ok, error=error, id=job_id, tag=tag, result=result,
                                     secret=True)
            elif with_result:
                self._events.publish('job_done', name=name, ok=ok, error=error, id=job_id, tag=tag, result=result)
            else:
                self._events.publish('job_done', name=name, ok=ok, error=error, id=job_id, tag=tag)

    def stop(self, timeout: float = 2.0) -> bool:
        """ Shutdown: no new jobs; the slow jobs running now may finish within timeout; waiting ones are dropped
        (a job's on_drop() runs then: a slow query frees its client's open count; SECURITY>KOORDINATION-261 S2) """
        with self._lock:
            self._stopped = True
            dropped = [job for q in (self._slow, self._fast, self._slow_net, self._fast_net) for job in q]
            for q in (self._slow, self._fast, self._slow_net, self._fast_net):
                q.clear()
            self._names.clear()
            threads = [th for th in self._threads.values() if th is not None]
        for wake in self._wakes.values():
            wake.set()
        for job in dropped:
            on_drop = getattr(job[1], 'on_drop', None)
            if callable(on_drop):
                try:
                    on_drop()
                except Exception as ex:         # pragma: no cover - a counter, never fails
                    logger.warning(f"UI jobs: on_drop of '{job[0]}' failed: {ex!r}")
        if dropped:
            logger.info(f"UI jobs: {len(dropped)} waiting job(s) dropped at shutdown")
        ok = True
        deadline = time.monotonic() + timeout
        for th in threads:
            if th is threading.current_thread():
                continue
            th.join(max(0.0, deadline - time.monotonic()))
            if th.is_alive():
                logger.warning("UI jobs: a slow job is still running at shutdown")
                ok = False
        return ok
