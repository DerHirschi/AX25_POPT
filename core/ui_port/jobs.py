"""
JobRunner: commands of a user interface that are more than a flag (thread rule 3, S1).

    runner.submit('port_reinit', fnc)              short job: runs in the next core tasker round (run_fast())
    runner.submit('db_query', fnc, slow=True)       long job (I/O, DB, port reinit): its own worker thread
    runner.submit('db_query:web7', fnc, tag='web7') returns the job id (0 = refused); job_done carries id and tag,
                                                    so a user interface finds the session that asked (WEB>CORE-5 W3)

submit() never blocks and never runs the job in the caller's thread. A job of the same name that still waits is
not queued twice (False). The result goes out as UI event job_done(name, ok, error), never as a return value:
with Tk the core tasker runs in the GUI thread, so a long job there would freeze the window.

Tk-free, standard library only (Python >= 3.8).
"""
import logging
import threading
import time
from collections import deque

from cfg.log_helpers import log_throttled
from cfg.logger_config import logger

JOBS_MAX = 50               # waiting jobs per queue
FAST_BUDGET_S = 0.05        # run_fast(): at most this long per round
SLOW_IDLE_S = 30.0          # the worker thread ends after this long without work (started again on demand)


class JobFailed(Exception):
    """ an expected failure of a job (a stale config version, a refused value): job_done ok=False with str(ex) as
    error, logged as INFO without a traceback - not a fault of the core """


class JobRunner:

    def __init__(self, events=None, maxlen: int = JOBS_MAX):
        self._events = events
        self._maxlen = int(maxlen)
        self._fast = deque()
        self._slow = deque()
        self._names = set()             # names waiting in either queue
        self._lock = threading.Lock()
        self._wake = threading.Event()
        self._thread = None
        self._stopped = False
        self._next_id = 0

    # ------------------------------------------------------------ any thread
    def submit(self, name: str, fnc, slow: bool = False, tag=None, notify: bool = True) -> int:
        """ job id (> 0), or 0 when refused (same name still waiting, queue full, shutdown).
        notify=False: no job_done (S2 query jobs: the caller waits for the result itself) """
        name = str(name)
        with self._lock:
            if self._stopped or name in self._names:
                return 0
            q = self._slow if slow else self._fast
            if len(q) >= self._maxlen:
                full = True
            else:
                full = False
                self._next_id += 1
                job_id = self._next_id
                q.append((name, fnc, job_id, tag, notify))
                self._names.add(name)
                if slow:
                    self._ensure_worker()
        if full:
            log_throttled(logger, logging.WARNING, ('ui_jobs_full', bool(slow)),
                          f"UI jobs: {'slow' if slow else 'fast'} queue full ({self._maxlen}), '{name}' refused")
            return 0
        if slow:
            self._wake.set()
        return job_id

    def waiting(self) -> int:
        return len(self._fast) + len(self._slow)

    # ------------------------------------------------------------ core tasker
    def run_fast(self, budget_s: float = FAST_BUDGET_S) -> int:
        deadline = time.monotonic() + budget_s
        n = 0
        while True:
            with self._lock:
                if not self._fast:
                    break
                job = self._fast.popleft()
                self._names.discard(job[0])
            self._run(*job)
            n += 1
            if time.monotonic() >= deadline:
                break
        return n

    # ------------------------------------------------------------ worker
    def _ensure_worker(self):
        """ under _lock """
        if self._thread is None or not self._thread.is_alive():
            self._thread = threading.Thread(target=self._worker, name='ui_jobs', daemon=True)
            self._thread.start()

    def _worker(self):
        while True:
            with self._lock:
                job = self._slow.popleft() if self._slow else None
                if job is not None:
                    self._names.discard(job[0])
                elif self._stopped:
                    return
                else:
                    self._wake.clear()      # under the lock: a submit() after this sets it again
            if job is not None:
                self._run(*job)
                continue
            if not self._wake.wait(SLOW_IDLE_S):
                with self._lock:
                    if not self._slow:
                        self._thread = None
                        return

    def _run(self, name: str, fnc, job_id: int = 0, tag=None, notify: bool = True):
        ok, error = True, ''
        try:
            fnc()
        except JobFailed as ex:
            ok, error = False, str(ex)
            logger.info(f"UI jobs: '{name}' refused: {error}")
        except Exception as ex:
            ok, error = False, f"{type(ex).__name__}: {ex}"
            log_throttled(logger, logging.ERROR, ('ui_job', name), f"UI jobs: '{name}' failed: {ex!r}",
                          exc_info=True)
        if self._events is not None and notify:
            # error: 'Type: text' of the exception - for the sysop, it may name paths (W4)
            self._events.publish('job_done', name=name, ok=ok, error=error, id=job_id, tag=tag)

    def stop(self, timeout: float = 2.0) -> bool:
        """ Shutdown: no new jobs; the slow job running now may finish within timeout; waiting ones are dropped """
        with self._lock:
            self._stopped = True
            dropped = len(self._slow) + len(self._fast)
            self._slow.clear()
            self._fast.clear()
            self._names.clear()
            th = self._thread
        self._wake.set()
        if dropped:
            logger.info(f"UI jobs: {dropped} waiting job(s) dropped at shutdown")
        if th is not None and th is not threading.current_thread():
            th.join(timeout)
            if th.is_alive():
                logger.warning("UI jobs: a slow job is still running at shutdown")
                return False
        return True
