"""
PRIO 168 (SKIZZE_P168_TEILGROESSE.md §3.3): the part size a remote GUI asks the core for, from the requests its
control connection carries anyway - no own measuring load.

    meter = LinkMeter()
    meter.note(nbytes, seconds)      # every request: bytes on the line (sent + answer), its whole time
    meter.rtt, meter.rate            # smallest time of small answers; median bytes/s of large ones (None: unknown)
    meter.want()                     # bytes per part so that one part holds the line <= LINE_BUDGET_S

The GUI thread waits TK_LOCK_WAIT_S (0.25 s) for the control connection (WEB-56); a part that holds the line longer
makes the GUI's queries fail during the whole transfer. Unknown line: START_WANT (enough down to ~330 kbit/s).
A long round trip holds the line whatever the size: a part only adds its bytes, so it is never cut smaller for it -
the bytes get at least RTT_FLOOR_S (CORE>WEB-24: 4 KiB parts at 100 ms each way made every 5 KB answer a transfer
of two or three round trips, the statistics window never got its descriptions). A long round trip itself: §4.
Tk-free, standard library only (Python >= 3.8).
"""
import collections
import statistics
import threading

from core.ui_port.net.assemble import PART_BYTES_RANGE

LINE_BUDGET_S = 0.2             # one part on the line at most this long (below TK_LOCK_WAIT_S)
START_WANT = 8 * 1024           # before anything is measured
STEP = 4 * 1024                 # parts in steps of 4 KiB
BASE64 = 4 / 3                  # a part travels as base64
SMALL_MAX = 4 * 1024            # answers up to this give the round trip
LARGE_MIN = 8 * 1024            # answers from this give the rate (a part of START_WANT is > 10 KiB on the line)
RTT_KEEP = 8
RATE_KEEP = 5
RTT_FLOOR_S = 0.05              # the bytes of a part get at least this long, however long the round trip


def clamp(value) -> int:
    """ a part size within PART_BYTES_RANGE, in STEP; anything that is no int: START_WANT """
    if isinstance(value, bool) or not isinstance(value, int):
        return START_WANT
    low, high = PART_BYTES_RANGE
    value = max(low, min(high, value))
    return max(low, value // STEP * STEP)


class LinkMeter:
    def __init__(self):
        self._lock = threading.Lock()
        self._small = collections.deque(maxlen=RTT_KEEP)
        self._large = collections.deque(maxlen=RATE_KEEP * 2)     # (bytes, seconds) - the rate needs the rtt

    def note(self, nbytes, seconds):
        if isinstance(nbytes, bool) or not isinstance(nbytes, int) or nbytes <= 0:
            return
        if not isinstance(seconds, (int, float)) or isinstance(seconds, bool) or not 0 < seconds < 600:
            return
        with self._lock:
            if nbytes <= SMALL_MAX:
                self._small.append(float(seconds))
            elif nbytes >= LARGE_MIN:
                self._large.append((nbytes, float(seconds)))

    @property
    def rtt(self):
        with self._lock:
            return min(self._small) if self._small else None

    @property
    def rate(self):
        """ bytes per second of the large answers less the round trip (median of the last RATE_KEEP; the time less
        the round trip counts at least 1 ms) """
        rtt = self.rtt or 0.0
        with self._lock:
            # a part within a millisecond more than the round trip: the line is at least that fast (a lower bound,
            # not dropped - else a fast line behind a long round trip never gets its rate, CORE>WEB-24)
            rates = [b / max(s - rtt, 0.001) for b, s in self._large][-RATE_KEEP:]
        return statistics.median(rates) if rates else None

    def want(self) -> int:
        rate, rtt = self.rate, self.rtt or 0.0
        if rate is None:
            return START_WANT
        budget = max(LINE_BUDGET_S - rtt, RTT_FLOOR_S)     # never smaller for a long round trip (CORE>WEB-24)
        return clamp(int(budget * rate / BASE64))
