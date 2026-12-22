"""
Opt-in profiling of the GUI tasker loop (KOORDINATION>GUI-88: 'GUI-Tasker: overload').

Off unless the environment variable POPT_GUI_PROFILE is set (any value but '' / '0'). Then every tasker loop
runs under cProfile; a loop that takes longer than the overload limit appends its slowest functions to
data/logs/gui_tasker_profile.txt (plain text, no log lines). At most MAX_REPORTS loops per run, so the file
stays small. The user can send that file; it holds only function names and times, no station data. Over
MAX_FILE_BYTES it is cut back to empty at start (review R25A NIT-6: append mode would let it grow over runs).

Tk-free; the tasker calls start() and stop(t_delta) around its loop.
"""
import cProfile
import io
import os
import pstats
import time

from cfg.log_files import open_private

ENV = 'POPT_GUI_PROFILE'
FILE_NAME = 'gui_tasker_profile.txt'
MAX_REPORTS = 50
TOP = 25
MAX_FILE_BYTES = 2 * 1024 * 1024


def wanted(environ=None) -> bool:
    value = (os.environ if environ is None else environ).get(ENV, '')
    return str(value).strip() not in ('', '0')


class LoopProfiler:
    def __init__(self, path: str, limit: float, max_reports: int = MAX_REPORTS, top: int = TOP,
                 clock=time.strftime):
        self._path, self._limit, self._max, self._top, self._clock = path, limit, max_reports, top, clock
        self._prof = None
        self.reports = 0
        self.active = True

    def start(self):
        if not self.active:
            return
        if self._prof is not None:  # the last loop raised before stop(): end that profile first (R25A SOLL-5)
            self._prof.disable()
            self._prof = None
        prof = cProfile.Profile()
        try:
            prof.enable()
        except ValueError:          # another profiler runs (debugger, sys.monitoring): give up quietly
            self.active = False
            return
        self._prof = prof

    def stop(self, t_delta: float) -> bool:
        """End the loop; True when a report was written."""
        prof, self._prof = self._prof, None
        if prof is None:
            return False
        prof.disable()
        if t_delta <= self._limit or self.reports >= self._max:
            return False
        out = io.StringIO()
        stats = pstats.Stats(prof, stream=out)
        stats.sort_stats('cumulative').print_stats(self._top)
        self.reports += 1
        try:
            with open_private(self._path, 'a', encoding='utf-8') as fh:     # owner-only (B-0481)
                fh.write(f"===== {self._clock('%Y-%m-%d %H:%M:%S')} loop {t_delta:.3f} s "
                         f"(report {self.reports}/{self._max})\n")
                fh.write(out.getvalue())
                fh.write('\n')
        except OSError:
            self.active = False
            return False
        if self.reports >= self._max:
            self.active = False
        return True


def make(log_dir: str, limit: float, environ=None):
    """The profiler when POPT_GUI_PROFILE is set, else None."""
    if not wanted(environ):
        return None
    path = os.path.join(log_dir, FILE_NAME)
    try:
        if os.path.getsize(path) > MAX_FILE_BYTES:
            open_private(path, 'w').close()
    except OSError:
        pass                        # no file yet
    return LoopProfiler(path, limit)
