"""
The read marks of the APRS messages as the GUI sees them (R58, APRS-56 c): the core keeps them (query
aprs.read_marks, command aprs.read_mark); the message window and the side tab 'APRS' read them through this
view. A mark set here counts at once in this window, before the command reached the core. Tk-free.

    marks = CoreReadMarks(win)
    marks.refresh()                 # the core's marks (once per redraw)
    marks.get(key) / until(key) / is_new(key, ts)       as ax25aprs.aprs_msg_side.ReadMarks
    marks.mark(key)                 # read up to now: here and in the core
"""
import time

from ax25aprs.aprs_msg_side import ReadMarks
from gui.aprs import aprs_ui


class CoreReadMarks:
    def __init__(self, win, clock=time.time):
        self._win = win
        self._clock = clock
        self._local = {}            # marks set here: they count also before the core has them
        self._marks = ReadMarks(since=clock())

    def refresh(self):
        value = aprs_ui.query(self._win, 'aprs.read_marks')
        if isinstance(value, dict):
            marks = ReadMarks.from_plain(value)
            for key, ts in self._local.items():
                marks.mark(key, ts)
            self._marks = marks
        return self

    def until(self, key) -> float:
        return self._marks.until(key)

    def get(self, key, _default=0.0) -> float:
        return self._marks.get(key, _default)

    def is_new(self, key, ts: float) -> bool:
        return self._marks.is_new(key, ts)

    def mark(self, key, ts: float = None):
        key = (str(key[0]), str(key[1]))
        ts = self._clock() if ts is None else float(ts)
        if ts > self._local.get(key, 0.0):
            self._local[key] = ts
        self._marks.mark(key, ts)
        aprs_ui.call(self._win, 'aprs.read_mark', own=key[0], peer=key[1], ts=ts)
