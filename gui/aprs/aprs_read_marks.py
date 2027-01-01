"""
The read marks of the APRS messages as the GUI sees them (R58, APRS-56 c): the core keeps them (query
aprs.read_marks, command aprs.read_mark); the message window and the side tab 'APRS' read them through this
view. A mark set here counts at once in this window, before the command reached the core. Tk-free.

    marks = CoreReadMarks(win)
    marks.refresh()                 # the core's marks (once per redraw)
    marks.get(key) / until(key) / is_new(key, ts)       as ax25aprs.aprs_msg_side.ReadMarks
    marks.mark(key)                 # read up to now: here and in the core
    marks.mark(key, ts)             # read up to the message of ts (the message window: its newest message)

KOORDINATION>GUI-2-179 (live 31.12.: ~56 refusals 'aprs.read_mark: not queued (the same command still waits)' a
minute for over 80 min): the message window marked its conversation with 'now' at every redraw, so every redraw
sent a command and the job queue (one waiting aprs.read_mark per client) refused the next. Now a mark goes to the
core only when it is newer than the one sent; one read_mark on its way at most - a newer mark meanwhile is kept
(the newest per conversation) and sent once after the answer (or after FLIGHT_MAX_S without one). A refusal that
stays (the remote login has no aprs.read_mark: local only) keeps the marks here, nothing sent again; 'not queued'
is sent again at the next mark / refresh.
"""
import time

from ax25aprs.aprs_msg_side import ReadMarks
from gui.aprs import aprs_ui

FLIGHT_MAX_S = 10.0     # a read_mark without job_done by then counts as lost (sent again; cf. MARK_READ_WAIT_S)
NOT_QUEUED = 'not queued'


class CoreReadMarks:
    def __init__(self, win, clock=time.time, on_new=None):
        self._win = win
        self._on_new = on_new       # R68: the marks came from the core (asked without waiting)
        self._clock = clock
        self._local = {}            # marks set here: they count also before the core has them
        self._marks = ReadMarks(since=clock())
        self._sent = {}             # key -> ts the core took (job_done ok) or that is on its way
        self._want = {}             # key -> newest ts not sent yet
        self._flight = None         # (key, ts, started) of the read_mark on its way
        self.off = ''               # a refusal that stays: the marks stay here

    def refresh(self):
        self._flush()               # a mark the queue did not take ('not queued'): again with the redraw
        value = aprs_ui.kept(self._win, 'aprs.read_marks', None, self._came)
        if isinstance(value, dict):
            marks = ReadMarks.from_plain(value)
            for key, ts in self._local.items():
                marks.mark(key, ts)
            self._marks = marks
        return self

    def _came(self):
        self.refresh()
        if self._on_new is not None:
            self._on_new()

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
        if ts <= self._sent.get(key, 0.0) or ts <= self._want.get(key, 0.0):
            return                  # the core has it (or gets it): nothing to send
        self._want[key] = ts
        self._flush()

    def _flush(self):
        """ send the next mark not sent yet - one on its way at most (the core queues one read_mark per client) """
        if self.off:
            return
        if self._flight is not None:
            if self._clock() - self._flight[2] < FLIGHT_MAX_S:
                return
            key, ts, _t = self._flight          # no job_done: lost, unless a newer one waits
            self._flight = None
            self._sent.pop(key, None)
            if ts > self._want.get(key, 0.0):
                self._want[key] = ts
        for key, ts in list(self._want.items()):
            del self._want[key]
            if ts <= self._sent.get(key, 0.0):
                continue
            job, why = aprs_ui.call_then_try(self._win, 'aprs.read_mark',
                                             lambda ok, _err, key=key, ts=ts: self._done(key, ts, ok),
                                             own=key[0], peer=key[1], ts=ts)
            if job:
                self._flight = (key, ts, self._clock())
                self._sent[key] = ts
                return
            self._want[key] = ts                # kept: the newest mark of the conversation
            if NOT_QUEUED not in str(why or ''):
                self.off = str(why or 'refused')
            return

    def _done(self, key, ts, ok):
        if self._flight is not None and self._flight[:2] == (key, ts):
            self._flight = None
        if not ok and self._sent.get(key) == ts:
            self._sent.pop(key, None)           # failed in the core: not sent again by itself (no loop)
        self._flush()
