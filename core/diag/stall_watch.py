"""
Stall watch of the core tasker (live log 2.127.88, KOORDINATION R71): a task that holds the core thread for
STALL_S seconds or more (AX.25 timers, T1 and the QSO drain stand still meanwhile) is caught while it still runs:
one WARNING with the task name and the stack of the core thread at that moment, at most once per task run and
throttled per task name. The overload line of the tasker names only the slowest task after the round; this names
the line it hangs in. BBS>CORE-24: also the innermost frames of every other thread (a lock or the GIL held
elsewhere) and the time of full GC collections (gc.callbacks, generation 2) during the task.

    watch = StallWatch()
    watch.begin('_routing_task')    # core thread, before the task
    watch.end()                     # core thread, after it
    watch.stop()

The watcher is one daemon thread, started at the first begin(). Cheap: begin/end only set two values.
Stack lines are relative to the program folder (no home path in the log).
"""
import logging
import os
import sys
import threading
import time
import traceback

from cfg.log_helpers import Throttle, log_throttled
from cfg.logger_config import logger

STALL_S = 1.5           # s: a task running this long is reported with its stack
CHECK_S = 0.25          # s: how often the watcher looks
STACK_LINES = 25        # innermost frames shown
REPORT_EVERY_S = 600    # s: one report per task name in this time (the live case came every 30 min)
_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def _short(path: str) -> str:
    path = str(path or '')
    if path.startswith(_ROOT + os.sep):
        return path[len(_ROOT) + 1:]
    return os.path.basename(path)       # library or interpreter file: its name only


OTHER_LINES = 6         # innermost frames of every other thread


GC_SLOW_S = 0.5         # s: a GC collection this long is logged (any generation, throttled)


class GcClock:
    """ gc.callbacks: how long the collections of generation 2 took in total and the last one; a full
    collection holds every thread (BBS>CORE-24 suspicion (a)). A collection of any generation that takes
    GC_SLOW_S or more is logged with generation and time (throttled, KOORDINATION). Installed once per process. """
    def __init__(self, slow_s: float = GC_SLOW_S):
        self.slow_s = float(slow_s)
        self.start = None
        self.total = 0.0
        self.last = 0.0
        self.count = 0
        self._began = {}        # generation -> monotonic start
        self.throttle = Throttle(REPORT_EVERY_S)

    def __call__(self, phase, info):
        gen = info.get('generation')
        now = time.monotonic()
        if phase == 'start':
            self._began[gen] = now
            if gen == 2:
                self.start = now
            return
        began = self._began.pop(gen, None)
        took = now - began if began is not None else 0.0
        if gen == 2 and self.start is not None:
            self.last = took
            self.total += took
            self.count += 1
            self.start = None
        if took >= self.slow_s:
            # never logs from inside a collection that the log call could start again: a plain line, throttled
            log_throttled(logger, logging.WARNING, ('gc_slow', gen),
                          f'GC: collection of generation {gen} took {took:.2f} s '
                          f'(collected {info.get("collected", "?")}, uncollectable {info.get("uncollectable", "?")})',
                          throttle=self.throttle)


GC = GcClock()


def _install_gc_clock():
    import gc
    if GC not in gc.callbacks:
        gc.callbacks.append(GC)


def other_stacks(skip: int, limit: int = OTHER_LINES) -> str:
    """ the innermost frames of every other thread (BBS>CORE-24 (b): a handler lock or the GIL held elsewhere) """
    names = {th.ident: th.name for th in threading.enumerate()}
    out = []
    for ident, frame in sys._current_frames().items():     # noqa: SLF001  see stack_of
        if ident in (skip, threading.get_ident()):
            continue
        lines = [f'    {_short(i.filename)}:{i.lineno} {i.name}' for i in traceback.extract_stack(frame)[-limit:]]
        out.append(f'  [{names.get(ident, ident)}]\n' + '\n'.join(lines))
    return '\n'.join(out)


def stack_of(ident: int, limit: int = STACK_LINES) -> str:
    """ the stack of thread ident (innermost last), paths shortened; '' if the thread is gone """
    frame = sys._current_frames().get(ident)    # noqa: SLF001  the documented way to sample another thread
    if frame is None:
        return ''
    lines = []
    for item in traceback.extract_stack(frame)[-limit:]:
        lines.append(f'  {_short(item.filename)}:{item.lineno} {item.name}: {(item.line or "").strip()[:100]}')
    return '\n'.join(lines)


class StallWatch:
    def __init__(self, stall_s: float = STALL_S, check_s: float = CHECK_S, clock=time.monotonic):
        self.stall_s, self.check_s, self._clock = float(stall_s), float(check_s), clock
        self._task = None       # (name, start, thread ident, reported) of the running task, None between tasks
        self._stop = threading.Event()
        self._thread = None
        # begin() makes and starts the thread under it, stop() reads it under it: stop() never sees a thread that
        # is made but not started yet (join raised RuntimeError on a SIGTERM right after the start, R72 full run)
        self._start_lock = threading.Lock()
        self.reports = 0
        self.throttle = Throttle(REPORT_EVERY_S, clock=clock)

    def begin(self, name: str):
        self._task = [str(name), self._clock(), threading.get_ident(), False, GC.total]
        if self._thread is None and not self._stop.is_set():
            self._start_thread()

    def _start_thread(self):
        with self._start_lock:
            if self._thread is not None or self._stop.is_set():
                return
            _install_gc_clock()
            th = threading.Thread(target=self._run, name='CoreStallWatch', daemon=True)
            th.start()
            self._thread = th

    def end(self):
        self._task = None

    def stop(self):
        with self._start_lock:
            self._stop.set()
            th = self._thread
        if th is not None and th is not threading.current_thread():
            th.join(1.0)

    def _run(self):
        while not self._stop.wait(self.check_s):
            try:
                self.check()
            except Exception as ex:     # noqa: BLE001  the watch must never end the program or itself
                log_throttled(logger, logging.DEBUG, ('stall_watch',), f'Core stall watch: {ex!r}')

    def check(self) -> bool:
        """ True if it reported now (also for tests, without the thread) """
        task = self._task
        if task is None or task[3]:
            return False
        took = self._clock() - task[1]
        if took < self.stall_s:
            return False
        task[3] = True
        stack = stack_of(task[2])
        others = other_stacks(task[2])
        running = f', a full GC runs for {time.monotonic() - GC.start:.1f} s' if GC.start is not None else ''
        gc_text = f'full GC in this task {GC.total - task[4]:.2f} s{running}'
        self.reports += 1
        log_throttled(logger, logging.WARNING, ('core_stall', task[0]),
                      f'Core-Tasker: {task[0]} runs for {took:.1f} s ({gc_text}), core thread now in:\n{stack}'
                      f'\nother threads:\n{others}', throttle=self.throttle)
        return True
