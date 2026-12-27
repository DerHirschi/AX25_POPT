"""
Stall watch of the core tasker (live log 2.127.88, KOORDINATION R71): a task that holds the core thread for
STALL_S seconds or more (AX.25 timers, T1 and the QSO drain stand still meanwhile) is caught while it still runs:
one WARNING with the task name and the stack of the core thread at that moment, at most once per task run and
throttled per task name. The overload line of the tasker names only the slowest task after the round; this names
the line it hangs in.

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
        self.reports = 0
        self.throttle = Throttle(REPORT_EVERY_S, clock=clock)

    def begin(self, name: str):
        self._task = [str(name), self._clock(), threading.get_ident(), False]
        if self._thread is None and not self._stop.is_set():
            self._thread = threading.Thread(target=self._run, name='CoreStallWatch', daemon=True)
            self._thread.start()

    def end(self):
        self._task = None

    def stop(self):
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
        self.reports += 1
        log_throttled(logger, logging.WARNING, ('core_stall', task[0]),
                      f'Core-Tasker: {task[0]} runs for {took:.1f} s, core thread now in:\n{stack}',
                      throttle=self.throttle)
        return True
