"""Splash at PoPT exit and port reinit – Tk-free part (GUI-71, plan GUI-Ausbau §4).

Sources (all may call from any thread, so every method takes the lock):
* events of core/shutdown_steps.ShutdownCoordinator: dict(phase='begin'|'wait'|'force'|'done', scope=None|port_id,
  step=name, texts=[short texts of open items], remaining=seconds),
* system lines the core sends to the GUI anyway (``sysmsg_to_gui``: "Closing BBS", "Closing Ports." ...).

``SplashState`` collects one scope (None = PoPT exit, int = reinit of that port); ``snapshot()`` is what the window
shows. ``ReinitWatch`` keeps one state per port and says which ports need a window: only while a service makes
the reinit wait (open items) and a short moment after that, so a quick reinit opens nothing.
Python >= 3.8, stdlib only.
"""
import time
from collections import deque
from threading import Lock

MAX_LINES = 6           # system lines kept for the window
REINIT_HOLD = 1.5       # s a reinit window stays after the wait ended


class SplashState:
    def __init__(self, scope=None, clock=time.monotonic):
        self.scope = scope
        self._clock = clock
        self._lock = Lock()
        self._lines = deque(maxlen=MAX_LINES)
        self._open = {}             # step name -> texts of open items
        self._forced = []           # texts of steps ended hard at the deadline
        self._deadline = 0.0        # s of the whole wait (from the first 'begin')
        self._remaining = None
        self._step_left = {}        # step name -> its remaining s while it has open items (PRIO 34: own limits)
        self._phase = ''
        self._done_at = None
        self._had_wait = False      # some service had open items (made PoPT wait)
        self._version = 0

    # ---- input (any thread)
    def add_line(self, text):
        text = str(text or '').strip()
        if not text:
            return
        with self._lock:
            if not self._lines or self._lines[-1] != text:
                self._lines.append(text)
                self._version += 1

    def on_event(self, event) -> bool:
        """True if the event belongs to this scope (and was taken)."""
        if not isinstance(event, dict) or event.get('scope') != self.scope:
            return False
        phase = event.get('phase', '')
        step = str(event.get('step', '') or '')
        texts = [str(t) for t in (event.get('texts') or []) if str(t)]
        try:
            remaining = max(0.0, float(event.get('remaining', 0.0)))
        except (TypeError, ValueError):
            remaining = 0.0
        with self._lock:
            self._phase = phase
            if phase == 'begin':
                self._deadline = max(self._deadline, remaining)
                self._done_at = None
                if texts:
                    self._open[step] = texts
                    self._step_left[step] = remaining
                self._remaining = self._left(remaining)
            elif phase == 'wait':
                if texts:
                    self._open[step] = texts
                    self._step_left[step] = remaining
                else:
                    self._open.pop(step, None)
                    self._step_left.pop(step, None)
                self._remaining = self._left(remaining)
            elif phase == 'force':
                self._open.pop(step, None)
                self._step_left.pop(step, None)
                self._forced.extend(texts or [step])
                if self._step_left:
                    self._remaining = max(self._step_left.values())
            elif phase == 'done':
                self._open.clear()
                self._step_left.clear()
                self._remaining = None
                self._done_at = self._clock()
            if self._open:
                self._had_wait = True
            self._version += 1
        return True

    def _left(self, remaining: float) -> float:
        """Time left for the whole wait: the longest of the steps that still wait (each step has its own
        limit, e.g. disconnect_all 10 s, the others 5 s; CORE>GUI-3); without one the time of the event."""
        return max(self._step_left.values()) if self._step_left else remaining

    # ---- output (GUI thread)
    def snapshot(self) -> dict:
        with self._lock:
            waiting = [t for texts in self._open.values() for t in texts]
            fraction = None
            if self._remaining is not None and self._deadline > 0:
                fraction = min(1.0, self._remaining / self._deadline)
            return {
                'scope': self.scope,
                'phase': self._phase,
                'lines': list(self._lines),
                'waiting': waiting,
                'remaining': self._remaining,
                'fraction': fraction,           # 1.0 = whole wait left, 0.0 = deadline
                'forced': list(self._forced),
                'version': self._version,
            }

    @property
    def is_waiting(self) -> bool:
        with self._lock:
            return bool(self._open) and self._phase != 'done'

    @property
    def had_wait(self) -> bool:
        with self._lock:
            return self._had_wait

    def done_since(self):
        """Seconds since 'done', None if not done."""
        with self._lock:
            return None if self._done_at is None else self._clock() - self._done_at


class ReinitWatch:
    """Coordinator events of port reinits -> which ports need a splash window now."""

    def __init__(self, clock=time.monotonic, hold=REINIT_HOLD):
        self._clock = clock
        self._hold = hold
        self._lock = Lock()
        self._states = {}

    def on_event(self, event) -> bool:
        scope = event.get('scope') if isinstance(event, dict) else None
        if scope is None or isinstance(scope, bool):
            return False
        with self._lock:
            state = self._states.get(scope)
            if state is None or (event.get('phase') == 'begin' and state.done_since() is not None):
                state = self._states[scope] = SplashState(scope, clock=self._clock)
        return state.on_event(event)

    def state(self, port_id):
        with self._lock:
            return self._states.get(port_id)

    def wanted(self) -> list:
        """Ports whose reinit waits for a service now, or did so until less than ``hold`` s ago."""
        out = []
        with self._lock:
            states = dict(self._states)
        for port_id, state in states.items():
            since = state.done_since()
            if state.is_waiting or (since is not None and since < self._hold and state.had_wait):
                out.append(port_id)
        return sorted(out)

    def forget_done(self):
        """Drop states whose window time is over (called by the GUI from time to time)."""
        with self._lock:
            for port_id in [p for p, s in self._states.items()
                            if s.done_since() is not None and s.done_since() >= self._hold]:
                del self._states[port_id]
