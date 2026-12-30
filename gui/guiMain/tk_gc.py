"""Cyclic garbage collection only in the Tk thread while the GUI runs (PRIO 28, DEV-GUI 22.12.). Tk-free.

Closed windows, Tk variables and images stay in reference cycles until the cyclic GC runs. Python runs it in
whatever thread allocates at that moment - often a port or socket thread. Then Variable.__del__ / Image.__del__
call Tcl from that thread (Tkinter is not thread-safe; it can hang while the Tk thread waits for that thread),
and after the main loop a Tcl interpreter freed there aborts the process ('Tcl_AsyncDelete: async handler
deleted by the wrong thread'; seen in the tests, r42 *digi*).

MainThreadGC.install() switches the automatic GC off; tick() - called every round of the GUI tasker, in the Tk
thread - runs the generation Python would have run, by the same thresholds (gc.get_threshold / gc.get_count).
release() collects once more in the Tk thread and switches the automatic GC on again (after the GUI is gone).
Reference counting is not touched: only cycles wait for the next tick (100 ms). Python >= 3.8.
GUI-284 (R82): to find what grows in a long run (the live log's overloads by tk_gc come more often with the
hours, not longer), once an hour after a full collection a DEBUG line names the time of that collection, the
objects the GC tracks and the STATS_TOP most frequent types. Only counted when DEBUG is on (counting a big heap
costs about as much as a full collection).
"""
import gc
import logging
import threading
import time
from collections import Counter

logger = logging.getLogger(__name__)

FORCE_EVERY = 60.0      # s: a full collection at least this often (cycles in old generations). F6 (GUI-246):
                        # 5 s cost a full collection 12 times a minute - with a big heap 0.2-0.3 s each in the Tk
                        # thread, the 'GUI-Tasker: overload' of the live log (~6500 a day, median 0.25 s)
AUTO_GEN_MAX = 1        # by the thresholds at most generation 1: CPython collects generation 2 only when a quarter
                        # of the long-lived objects is new (not readable from Python) - by threshold alone it came
                        # every 10 collections of generation 1, under traffic every few seconds


STATS_EVERY = 3600.0    # s: the object statistics at most this often (GUI-284)
STATS_TOP = 10          # types named in the line


def _drain_later():
    """ what other threads left out of the Tk __del__ (gui/guiMain/tk_del_guard.py), in the Tk thread now """
    from gui.guiMain import tk_del_guard
    if tk_del_guard.installed():
        tk_del_guard.drain()


def _stop_later():
    from gui.guiMain import tk_del_guard
    if tk_del_guard.installed():
        tk_del_guard.stop()


class MainThreadGC:
    def __init__(self, gc_module=gc, clock=time.monotonic, timer=time.perf_counter):
        self._gc = gc_module
        self._clock = clock
        self._timer = timer
        self._next_stats = 0.0      # the first full collection gives the first line (the start as baseline)
        self.last_full_s = None     # s the last full collection took
        self._thread = None
        self._was_enabled = False
        self._next_full = 0.0
        self.collects = 0

    @property
    def active(self) -> bool:
        return self._thread is not None

    def install(self) -> bool:
        """ in the Tk thread; False if already active """
        if self._thread is not None:
            return False
        self._thread = threading.current_thread()
        self._was_enabled = self._gc.isenabled()
        self._gc.disable()
        self._next_full = self._clock() + FORCE_EVERY
        return True

    def generation_due(self):
        """ the generation the automatic GC would collect now (None: nothing due) """
        counts = self._gc.get_count()
        limits = self._gc.get_threshold()
        due = None
        for gen in range(min(len(counts), len(limits), AUTO_GEN_MAX + 1)):
            if limits[gen] and counts[gen] > limits[gen]:
                due = gen
            elif gen > 0:
                break
        return due

    def tick(self) -> bool:
        """ every round of the GUI tasker; True if it collected. Only in the thread that installed it. """
        if self._thread is None or threading.current_thread() is not self._thread:
            return False
        _drain_later()
        now = self._clock()
        if now >= self._next_full:
            self._next_full = now + FORCE_EVERY
            gen = 2
        else:
            gen = self.generation_due()
            if gen is None:
                return False
        started = self._timer()
        self._gc.collect(gen)
        self.collects += 1
        if gen == 2:
            self.last_full_s = self._timer() - started
            if now >= self._next_stats:
                self._next_stats = now + STATS_EVERY
                self._log_stats()
        return True

    def stats(self, top: int = STATS_TOP):
        """ (objects tracked, [(type name, count)] of the top most frequent, s it took) - names only, no object
        is kept """
        get_objects = getattr(self._gc, 'get_objects', None)
        if not callable(get_objects):
            return 0, [], 0.0
        started = self._timer()
        objs = get_objects()
        try:
            total = len(objs)
            counts = Counter(type(obj).__name__ for obj in objs)
        finally:
            del objs                # the list holds every object: freed at once
        return total, counts.most_common(top), self._timer() - started

    def _log_stats(self):
        if not logger.isEnabledFor(logging.DEBUG):
            return
        total, top, took = self.stats()
        types = ', '.join(f'{name} {count}' for name, count in top)
        logger.debug(f"Tk GC: last full collection {round(self.last_full_s or 0.0, 3)} s, {total} objects tracked, "
                     f"most: {types} (counted in {round(took, 2)} s)")

    def release(self):
        """ after the GUI is gone (in the Tk thread): last collection here, automatic GC as before """
        if self._thread is None:
            return
        if threading.current_thread() is self._thread:
            self._gc.collect()
            _stop_later()
        self._thread = None
        if self._was_enabled:
            self._gc.enable()
