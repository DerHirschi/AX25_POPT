"""
GUI-2-112 (user 29.12.: the statistics window over the remote GUI was slow, and its log said nothing about it): how
long a view of the statistics window took, in the log - as gui/routing/snap_diag.py for the routing window.
Tk-free, Python >= 3.8.

    diag = LoadDiag(clock=time.monotonic)
    diag.started(view, n)                   a view (area/view id) asks n results
    diag.result(view, draw_s)               one result came; draw_s: time to show it in the Tk thread
    diag.nav(n_loading)                     the navigation was built; n_loading providers still without description

One INFO line the first time a view is complete (results, time until the last one, the longest and the whole
drawing time); a WARNING when a view took SLOW_LOAD_S or drawing one result SLOW_DRAW_S (at most every
WARN_EVERY_S per view); one INFO line when the navigation is complete (how long after the window opened). Never
raises.
"""
import logging
import time

from cfg.logger_config import logger

SLOW_LOAD_S = 5.0           # a view complete only after this long: a warning
SLOW_DRAW_S = 1.0           # drawing one result this long in the Tk thread: a warning
WARN_EVERY_S = 60.0


class _View:
    __slots__ = ('since', 'asked', 'got', 'draw', 'draw_max', 'shown', 'warned')

    def __init__(self):
        self.since, self.asked, self.got, self.draw, self.draw_max = 0.0, 0, 0, 0.0, 0.0
        self.shown, self.warned = False, 0.0


class LoadDiag:
    def __init__(self, clock=time.monotonic, log=logger):
        self._clock, self._log = clock, log
        self._views = {}
        self._opened = clock()
        self._nav_done = False
        self._current = None

    def started(self, view, n: int):
        self._safe(self._started, view, n)

    def result(self, view, draw_s: float):
        self._safe(self._result, view, draw_s)

    def nav(self, n_loading: int):
        self._safe(self._nav, n_loading)

    def _safe(self, fnc, *args):
        try:
            fnc(*args)
        except Exception as ex:     # noqa: BLE001 - a diagnosis must never stop the window
            self._log.debug(f'Statistics window: diagnosis: {ex!r}')

    # ------------------------------------------------------------------ inside
    def _started(self, view, n):
        v = self._views.setdefault(view, _View())
        v.since, v.asked, v.got, v.draw, v.draw_max = self._clock(), int(n), 0, 0.0, 0.0
        self._current = view

    def _result(self, view, draw_s):
        v = self._views.get(view)
        if v is None or not v.asked:
            return
        v.got += 1
        v.draw += draw_s
        v.draw_max = max(v.draw_max, draw_s)
        if v.got != v.asked:
            return
        took = self._clock() - v.since
        text = (f'{view}: {v.got} results in {took:.1f} s, drawn in {v.draw * 1000:.0f} ms '
                f'(longest {v.draw_max * 1000:.0f} ms)')
        if not v.shown:
            v.shown = True
            self._log.info(f'Statistics window: {text}')
        if took >= SLOW_LOAD_S or v.draw_max >= SLOW_DRAW_S:
            now = self._clock()
            if not v.warned or now - v.warned >= WARN_EVERY_S:
                v.warned = now
                self._log.log(logging.WARNING, f'Statistics window: slow - {text}')

    def _nav(self, n_loading):
        if self._nav_done or n_loading:
            return
        self._nav_done = True
        self._log.info(f'Statistics window: navigation complete {self._clock() - self._opened:.1f} s after opening')
