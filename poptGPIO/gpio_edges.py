"""
PoPT GPIO edge inputs (P99 B, DEV-Direwolf with the owner exception for the input side of poptGPIO):
read-only lines with edge events and the kernel's time stamp, for 'channel busy' (DCD / squelch) and later the
end of a transmission (PTT). GPIO character device, uAPI v2 (Linux >= 5.10), standard library only, as
poptGPIO/gpio_ioctl.py. Plan: DEV-Direwolf/planung/P99_GPIO_PLAN.md.

- INPUT ONLY. A line is requested with the flags INPUT | EDGE_RISING | EDGE_FALLING, never as output, never
  with a bias (pull-up / pull-down): the electrical state of the pin is left as it is (an external pull-up,
  e.g. at an optocoupler, decides the idle level). Nothing here writes a value.
- A line another program or PoPT itself holds (an output of poptGPIO, Dire Wolf's PTT GPIO) is refused by the
  kernel with EBUSY; nothing is taken over.
- Without edge support (EINVAL / EOPNOTSUPP) the line is requested as a plain input and read every
  POLL_S (10 ms); its source is then 'gpio_poll' instead of 'gpio'.
- Polarity, debounce and hold time in software (EdgeTracker): the same on every chip, testable with a
  virtual clock. The kernel's time stamps are CLOCK_MONOTONIC, the same clock as time.monotonic() on Linux.
- No log line per edge (amount of log, no activity trail); requests, failures and the end are logged.
"""
import errno
import os
import select
import struct
import threading
import time
from collections import deque
from typing import Callable, Dict, List, Optional, Tuple

from cfg.logger_config import logger
from poptGPIO.gpio_backend import LOG_TAG
try:        # Linux only (fcntl, the GPIO character device): elsewhere (Windows, the exe) the module imports, but
    import fcntl    # EdgeInputs() refuses (edge_service: the port falls back to the Dire Wolf lines)
    from poptGPIO.gpio_ioctl import (CONSUMER, FLAG_INPUT, GPIO_V2_GET_LINE_IOCTL, GPIO_V2_LINE_GET_VALUES_IOCTL,
                                     OFS_REQ_CONFIG, OFS_REQ_CONSUMER, OFS_REQ_NUM_LINES, SIZE_LINE_REQUEST,
                                     _open, find_soc_chip, pack_values, request_fd, unpack_values)
except ImportError:
    fcntl = None
    CONSUMER = b'popt'      # = gpio_ioctl.CONSUMER (default argument below)

# linux/gpio.h, enum gpio_v2_line_flag and struct gpio_v2_line_event
FLAG_EDGE_RISING = 1 << 4
FLAG_EDGE_FALLING = 1 << 5
EVENT_RISING = 1
EVENT_FALLING = 2
SIZE_EVENT = 48                 # u64 timestamp_ns, u32 id, offset, seqno, line_seqno, u32 padding[6]
EVENTS_PER_READ = 16

POLL_S = 0.010                  # fallback without edges
WAIT_S = 0.2                    # longest select wait: the end (stop) comes within this
DEBOUNCE_MS = 20                # factory: squelch flutters
HOLD_MS = 100                   # factory: the channel counts busy this long after the end
DEBOUNCE_MAX_MS = 1000
HOLD_MAX_MS = 5000
CHANGES_MAX = 64                # confirmed changes kept per input (R79 S2: the PTT tracker reads them in order)
FLOOD_PER_S = 50                # SECURITY>DIREWOLF-33 SOLL 1: more raw level changes than this per second ...
FLOOD_S = 5                     # ... this many seconds in a row: the line is dropped (open or fluttering line)


def pack_edge_request(offset: int, edges: bool = True, consumer: bytes = CONSUMER) -> bytearray:
    """ struct gpio_v2_line_request for one INPUT line, with both edges or (fallback) without; no bias, no
        output attribute - the config holds the flags only """
    buf = bytearray(SIZE_LINE_REQUEST)
    struct.pack_into('=I', buf, 0, int(offset))
    consumer = consumer[:31]
    buf[OFS_REQ_CONSUMER:OFS_REQ_CONSUMER + len(consumer)] = consumer
    flags = FLAG_INPUT | (FLAG_EDGE_RISING | FLAG_EDGE_FALLING if edges else 0)
    struct.pack_into('=Q', buf, OFS_REQ_CONFIG, flags)
    struct.pack_into('=I', buf, OFS_REQ_NUM_LINES, 1)
    return buf


def unpack_events(raw: bytes):
    """ [(timestamp s, raw level 0/1, line_seqno)] of the whole events in raw; unknown ids are skipped """
    out = []
    for i in range(len(raw) // SIZE_EVENT):
        ts_ns, ev_id, _offset, _seqno, line_seqno = struct.unpack_from('=QIIII', raw, i * SIZE_EVENT)
        if ev_id in (EVENT_RISING, EVENT_FALLING):
            out.append((ts_ns / 1e9, 1 if ev_id == EVENT_RISING else 0, line_seqno))
    return out


class EdgeTracker:
    """ one input: raw levels with time stamps -> debounced 'active' with the time of its edge.
        A change counts after debounce_s; active -> idle after debounce_s + hold_s. Pure, no clock of its own. """

    def __init__(self, active_low: bool = False, debounce_s: float = DEBOUNCE_MS / 1000.0,
                 hold_s: float = HOLD_MS / 1000.0):
        self.active_low = bool(active_low)
        self.debounce_s = max(0.0, float(debounce_s))
        self.hold_s = max(0.0, float(hold_s))
        self._active = None         # None until seeded
        self._since = None
        self._pend = None           # (active, t) of a change not yet confirmed
        self.edges = 0              # confirmed changes
        self.changes = deque(maxlen=CHANGES_MAX)    # (active, t of its edge) of the last confirmed changes
        self.flooded = False        # too many raw changes (FLOOD_PER_S for FLOOD_S): the caller drops the line
        self._last_raw = None
        self._win_t = None          # start of the running one second window
        self._win_n = 0             # raw changes in it
        self._hot = 0               # windows in a row with more than FLOOD_PER_S

    def _act(self, raw) -> bool:
        return bool(raw) != self.active_low

    def seed(self, raw, t: float):
        """ the level read once after the request: taken as is, its time is the request time """
        self._active, self._since, self._pend = self._act(raw), t, None

    def _count(self, raw, t: float):
        """ raw level changes per second (flood guard); a window without a feed in between breaks the row """
        raw = bool(raw)
        if self._win_t is None:
            self._win_t = t
        elif t - self._win_t >= 1.0:
            whole = int((t - self._win_t) // 1.0)
            self._hot = self._hot + 1 if (self._win_n > FLOOD_PER_S and whole == 1) else 0
            if self._hot >= FLOOD_S:
                self.flooded = True
            self._win_t += whole
            self._win_n = 0
        if self._last_raw is not None and raw != self._last_raw:
            self._win_n += 1
        self._last_raw = raw

    def feed(self, raw, t: float):
        self._count(raw, t)
        if self._active is None:
            self.seed(raw, t)
            return
        self._settle(t)
        act = self._act(raw)
        if act == self._active:
            self._pend = None               # bounced back before it counted
        elif self._pend is None or self._pend[0] != act:
            self._pend = (act, t)

    def _settle(self, now: float):
        if self._pend is None:
            return
        act, t = self._pend
        delay = self.debounce_s if act else self.debounce_s + self.hold_s
        if now - t >= delay:
            self._active, self._since, self._pend = act, t, None
            self.edges += 1
            self.changes.append((act, t))

    def changes_since(self, n: int):
        """ (confirmed changes after the first n, edges, lost): lost = some of them are no longer kept """
        n = max(0, int(n))
        new = self.edges - n
        if new <= 0:
            return [], self.edges, False
        kept = list(self.changes)
        return kept[-new:] if new <= len(kept) else kept, self.edges, new > len(kept)

    def state(self, now: float) -> Optional[Tuple[bool, float]]:
        """ (active, time of the edge) or None before the first level """
        if self._active is None:
            return None
        self._settle(now)
        return self._active, self._since


class _Line:
    __slots__ = ('pin', 'fd', 'tracker', 'source', 'seq', 'done')

    def __init__(self, pin, fd, tracker, source):
        self.pin, self.fd, self.tracker, self.source, self.seq = pin, fd, tracker, source, None
        self.done = None            # remove(): Event set by the reader once the line is closed


class EdgeInputs:
    """ the edge inputs of PoPT: add() the pins, start() one reader thread, state()/busy_s() from any thread
        (stored state only), stop() at the end closes every line. Injectable os parts for tests. """

    def __init__(self, chip=None, opener=None, ioctl=None, closer=os.close, reader=os.read,
                 selector=select.select, clock: Callable[[], float] = time.monotonic):
        if fcntl is None and (opener is None or ioctl is None):
            raise OSError(errno.ENOSYS, 'GPIO edge inputs: Linux only')
        opener = opener if opener is not None else _open
        ioctl = ioctl if ioctl is not None else fcntl.ioctl
        self._opener, self._ioctl, self._closer, self._read = opener, ioctl, closer, reader
        self._select, self._clock = selector, clock
        self._chip_spec = chip
        self._chip_fd = None
        self._lines: Dict[int, _Line] = {}
        self._release: List[_Line] = []     # removed lines the reader closes (not while it waits on them)
        self.last_error = None              # errno name of the last refused add() ('EBUSY': another holder)
        self.flooded: Dict[int, float] = {}  # pin -> when it was dropped for too many level changes (SOLL 1)
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread = None

    # ------------------------------------------------------------------ setup
    def _chip(self):
        if self._chip_fd is None:
            spec = self._chip_spec
            if spec is None:
                spec = find_soc_chip(opener=self._opener, ioctl=self._ioctl, closer=self._closer)
            if spec is None:
                raise OSError(errno.ENODEV, 'no GPIO chip with uAPI v2')
            self._chip_spec = spec
            self._chip_fd = self._opener(spec[0])
        return self._chip_fd

    def _request(self, pin: int, edges: bool) -> int:
        buf = pack_edge_request(pin, edges)
        self._ioctl(self._chip(), GPIO_V2_GET_LINE_IOCTL, buf, True)
        return request_fd(buf)

    def _value(self, fd):
        buf = pack_values(0)
        self._ioctl(fd, GPIO_V2_LINE_GET_VALUES_IOCTL, buf, True)
        return unpack_values(buf) & 1

    def add(self, pin: int, active_low: bool = False, debounce_ms: int = DEBOUNCE_MS,
            hold_ms: int = HOLD_MS) -> Optional[str]:
        """ request pin as an edge input: 'gpio', 'gpio_poll' (no edges on this chip) or None (refused) """
        if isinstance(pin, bool) or not isinstance(pin, int) or not 0 <= pin <= 511:
            logger.error(LOG_TAG + f"edge input: pin {pin!r} refused")
            return None
        if not (0 <= int(debounce_ms) <= DEBOUNCE_MAX_MS and 0 <= int(hold_ms) <= HOLD_MAX_MS):
            logger.error(LOG_TAG + f"edge input: pin {pin}: debounce/hold out of range")
            return None
        with self._lock:
            if pin in self._lines:
                return self._lines[pin].source
        source = 'gpio'
        try:
            try:
                fd = self._request(pin, edges=True)
            except OSError as e:
                if e.errno not in (errno.EINVAL, errno.EOPNOTSUPP, errno.ENOTSUP):
                    raise
                fd, source = self._request(pin, edges=False), 'gpio_poll'
        except OSError as e:
            why = errno.errorcode.get(e.errno, str(e.errno))
            self.last_error = why
            logger.error(LOG_TAG + f"edge input: pin {pin} not requested: {why}")
            return None
        tracker = EdgeTracker(active_low, debounce_ms / 1000.0, hold_ms / 1000.0)
        try:
            tracker.seed(self._value(fd), self._clock())
        except OSError:
            pass                                    # first event or poll seeds it
        with self._lock:
            self._lines[pin] = _Line(pin, fd, tracker, source)
        logger.info(LOG_TAG + f"edge input: pin {pin} as input ({source}, active "
                              f"{'low' if active_low else 'high'}, debounce {debounce_ms} ms, hold {hold_ms} ms)")
        return source

    # ------------------------------------------------------------------ reading
    def start(self):
        if self._thread is None and self._lines:
            self._stop.clear()
            self._thread = threading.Thread(target=self._run, name='gpio_edges', daemon=True)
            self._thread.start()

    def _run(self):
        while not self._stop.is_set():
            try:
                self.step()
            except Exception as ex:
                logger.error(LOG_TAG + f"edge input: reader: {ex!r}")
                self._stop.wait(1.0)

    def remove(self, pin: int, timeout: float = 1.0) -> bool:
        """ releases one line (another part of PoPT takes the pin). With the reader running it closes the line
            at the start of its next round (never while select waits on it). True once closed or not there """
        with self._lock:
            ln = self._lines.pop(pin, None)
            if ln is None:
                return True
            running = self._thread is not None and self._thread.is_alive()
            if running:
                ln.done = threading.Event()
                self._release.append(ln)
        if not running:
            return self._close_line(ln)
        return ln.done.wait(timeout)

    def _close_line(self, ln: _Line) -> bool:
        try:
            self._closer(ln.fd)
        except OSError:
            return False
        logger.info(LOG_TAG + f"edge input: pin {ln.pin} released")
        return True

    def _release_removed(self):
        with self._lock:
            lines, self._release = self._release, []
        for ln in lines:
            self._close_line(ln)
            if ln.done is not None:
                ln.done.set()

    def step(self):
        """ one round: wait for events (edges) at most WAIT_S, or POLL_S when a line is polled """
        self._release_removed()
        with self._lock:
            lines = list(self._lines.values())
        edge = {ln.fd: ln for ln in lines if ln.source == 'gpio'}
        polled = [ln for ln in lines if ln.source == 'gpio_poll']
        wait = POLL_S if polled else WAIT_S
        if edge:
            ready, _w, _x = self._select(list(edge), [], [], wait)
            for fd in ready:
                self._read_events(edge[fd])
        else:
            self._stop.wait(wait)
        now = self._clock()
        for ln in polled:
            try:
                raw = self._value(ln.fd)
            except OSError:
                continue
            with self._lock:
                ln.tracker.feed(raw, now)
            self._check_flood(ln)

    def _check_flood(self, ln: _Line):
        """ reader thread: a line with too many level changes is closed (no CPU load from an open or fluttering
            line, SECURITY>DIREWOLF-33 SOLL 1). Its users see no input any more and fall back """
        if not ln.tracker.flooded:
            return
        with self._lock:
            if self._lines.get(ln.pin) is not ln:
                return
            del self._lines[ln.pin]
            self.flooded[ln.pin] = self._clock()
        logger.warning(LOG_TAG + f"edge input: pin {ln.pin}: more than {FLOOD_PER_S} level changes per second for "
                                 f"{FLOOD_S} s - input dropped (open or fluttering line?)")
        self._close_line(ln)

    def _read_events(self, ln: _Line):
        try:
            raw = self._read(ln.fd, SIZE_EVENT * EVENTS_PER_READ)
        except OSError:
            return
        events = unpack_events(raw)
        gap = False
        with self._lock:
            for ts, level, seq in events:
                if ln.seq is not None and seq != ln.seq + 1:
                    gap = True              # the kernel's buffer ran over: events are lost
                ln.seq = seq
                ln.tracker.feed(level, ts)
        if gap:
            try:
                level = self._value(ln.fd)
            except OSError:
                self._check_flood(ln)
                return
            with self._lock:
                ln.tracker.feed(level, self._clock())
        self._check_flood(ln)

    # ------------------------------------------------------------------ answers
    def state(self, pin: int, now: Optional[float] = None):
        """ (active, seconds since its edge, source) or None (no such input, no level yet); no I/O """
        now = self._clock() if now is None else now
        with self._lock:
            ln = self._lines.get(pin)
            st = ln.tracker.state(now) if ln is not None else None
            if st is None:
                return None
            return st[0], max(0.0, now - st[1]), ln.source

    def changes(self, pin: int, since: int = 0, now: Optional[float] = None):
        """ R79 S2: (confirmed changes [(active, t)] after the first since, edges, lost, source) of one input, or
            None (no such input: removed, dropped for flooding). t is CLOCK_MONOTONIC (time.monotonic()) """
        now = self._clock() if now is None else now
        with self._lock:
            ln = self._lines.get(pin)
            if ln is None:
                return None
            ln.tracker.state(now)               # confirm a change whose debounce time has passed
            got, edges, lost = ln.tracker.changes_since(since)
            return got, edges, lost, ln.source

    def busy_s(self, pin: int, now: Optional[float] = None) -> Optional[float]:
        """ seconds the input has been active, None when idle or unknown (fail closed) """
        st = self.state(pin, now)
        return st[1] if (st is not None and st[0]) else None

    def pins(self) -> Dict[int, str]:
        with self._lock:
            return {p: ln.source for p, ln in self._lines.items()}

    # ------------------------------------------------------------------ end
    def stop(self, timeout: float = 2.0) -> bool:
        """ ends the reader and closes every line and the chip; True when all closed """
        self._stop.set()
        t, self._thread = self._thread, None
        if t is not None:
            t.join(timeout)
        ok = True
        self._release_removed()
        with self._lock:
            lines, self._lines = list(self._lines.values()), {}
        fds = [ln.fd for ln in lines]
        if self._chip_fd is not None:
            fds.append(self._chip_fd)
            self._chip_fd = None
        for fd in fds:
            try:
                self._closer(fd)
            except OSError:
                ok = False
        if lines:
            logger.info(LOG_TAG + f"edge input: {len(lines)} line(s) released")
        return ok
