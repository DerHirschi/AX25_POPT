"""
Teardown steps of services at port reinit and PoPT exit (user decisions Q17-Q19, N3 J3).

Services that need their own teardown (BBS forward, later NET/ROM circuits,
port disconnects, ...) register a ShutdownStep. The ShutdownCoordinator starts
all steps, waits at most a fixed deadline (5 s) and reports progress as events
for the splash screen / status frame: what is going on and why PoPT waits.
After the deadline the remaining steps are ended hard (force).

Event (dict) for listeners:
    phase:     'begin' | 'wait' | 'force' | 'done'
    scope:     None (whole PoPT) or port_id (port reinit)
    step:      name of the step ('' for the summary events)
    texts:     list of short texts of the step (open items, e.g. "Forward an MD1ABC")
    remaining: seconds until the deadline (float, >= 0)

No Tk dependency, stdlib only (Python >= 3.8).
"""
import time
from threading import RLock

from cfg.logger_config import logger

SHUTDOWN_DEADLINE = 5.0     # default, user decision Q19 (a step may bring its own, PRIO 34)
SHUTDOWN_POLL     = 0.5


class ShutdownStep:
    """ Base class. port_id None = PoPT exit, else reinit/close of that port """
    name = ''

    def begin(self, port_id=None):
        """ Start the teardown (non blocking) """

    def pending(self, port_id=None):
        """ Open items as short texts for the splash/status; [] = done """
        return []

    def force(self, port_id=None):
        """ Deadline reached: end the rest hard """


class ShutdownCoordinator:
    def __init__(self, deadline=SHUTDOWN_DEADLINE, poll=SHUTDOWN_POLL,
                 clock=time.monotonic, sleep=time.sleep):
        self._deadline  = float(deadline)
        self._poll      = float(poll)
        self._clock     = clock
        self._sleep     = sleep
        self._steps     = {}
        self._listeners = []
        self._lock      = RLock()

    # == Registration
    def register(self, step: ShutdownStep):
        name = getattr(step, 'name', '') or type(step).__name__
        with self._lock:
            if name in self._steps:
                logger.warning(f"Shutdown: step '{name}' registered again, replaced")
            self._steps[name] = step
        return name

    def unregister(self, name: str):
        with self._lock:
            self._steps.pop(name, None)

    def get_step_names(self):
        with self._lock:
            return list(self._steps.keys())

    def add_listener(self, callback):
        with self._lock:
            if callback not in self._listeners:
                self._listeners.append(callback)

    def remove_listener(self, callback):
        with self._lock:
            if callback in self._listeners:
                self._listeners.remove(callback)

    # == Run
    def run(self, port_id=None, deadline=None):
        """
        Starts all steps for the scope, waits until all are done or their deadline is reached.
        Deadline per step: step.deadline (seconds, read once at the start; PRIO 34 'disconnect_all'
        has its own setting), else the default (5 s, Q19, or the deadline argument).
        A step past its deadline is forced at once, the others keep their time.
        Returns dict(done=[names], forced=[names], seconds=float). Blocks the caller:
        call it from a worker thread, never from the GUI thread.
        """
        with self._lock:
            steps = dict(self._steps)
        t_start  = self._clock()
        if not steps:
            return dict(done=[], forced=[], seconds=0.0)
        default = self._deadline if deadline is None else float(deadline)
        limits = {name: self._step_deadline(step, default) for name, step in steps.items()}
        t_ends = {name: t_start + limits[name] for name in steps}
        for name, step in steps.items():
            self._call(step, 'begin', port_id)
            self._emit('begin', port_id, name, self._pending(step, port_id), limits[name])

        open_steps = dict(steps)
        forced = []
        while True:
            now = self._clock()
            for name in list(open_steps):
                step = open_steps[name]
                texts = self._pending(step, port_id)
                if not texts:
                    del open_steps[name]
                elif now >= t_ends[name]:
                    logger.warning(f"Shutdown: step '{name}' not done after {limits[name]} s, forcing: {texts}")
                    self._call(step, 'force', port_id)
                    self._emit('force', port_id, name, texts, 0.0)
                    forced.append(name)
                    del open_steps[name]
            if not open_steps:
                break
            now = self._clock()
            for name, step in open_steps.items():
                self._emit('wait', port_id, name, self._pending(step, port_id), max(0.0, t_ends[name] - now))
            next_end = min(t_ends[name] for name in open_steps)
            self._sleep(max(0.0, min(self._poll, next_end - now)))

        seconds = round(self._clock() - t_start, 2)
        done = [n for n in steps if n not in forced]
        self._emit('done', port_id, '', [], 0.0)
        logger.info(f"Shutdown: steps done={done} forced={forced} ({seconds} s, port={port_id})")
        return dict(done=done, forced=forced, seconds=seconds)

    @staticmethod
    def _step_deadline(step, default: float) -> float:
        value = getattr(step, 'deadline', None)
        if value is None:
            return default
        try:
            return max(0.0, float(value))
        except (TypeError, ValueError):
            logger.error(f"Shutdown: {getattr(step, 'name', step)}.deadline invalid: {value!r}")
            return default

    # == Helpers
    @staticmethod
    def _call(step, method, port_id):
        try:
            getattr(step, method)(port_id)
        except Exception as ex:
            logger.error(f"Shutdown: {getattr(step, 'name', step)}.{method}() failed: {ex!r}", exc_info=True)

    @staticmethod
    def _pending(step, port_id):
        try:
            return list(step.pending(port_id) or [])
        except Exception as ex:
            logger.error(f"Shutdown: {getattr(step, 'name', step)}.pending() failed: {ex!r}", exc_info=True)
            return []

    def _emit(self, phase, port_id, name, texts, remaining):
        event = dict(phase=phase, scope=port_id, step=name, texts=list(texts), remaining=round(remaining, 1))
        with self._lock:
            listeners = list(self._listeners)
        for cb in listeners:
            try:
                cb(event)
            except Exception as ex:
                logger.error(f"Shutdown: listener failed: {ex!r}", exc_info=True)
