"""
PoPT GPIO hardware thread (DEV-Automation S1, G1).

All hardware access runs in one thread 'poptGPIO_hw'. The core tasker and the GUI only
touch a snapshot: write() queues the command and returns at once, read() returns the
last known level. Measured on a Pi 4 (pinctrl): one write took 33 ms, one read 16 ms,
both inside the core loop before S1.

The worker lives as long as poptGPIO_main. A new pin configuration (reinit) is one
queued step apply(), shutdown() sets the rest values for sure (review R18 S3).

Levels are PHYSICAL levels, as in gpio_backend.

R72 remote GPIO (PRP_GPIO.md section 9, SECURITY>PRP-75 KANN 2): write_until() is a write with an end time of
its own. The hardware thread checks it itself in every round (monotonic clock) and writes the rest level, also
when the core tasker hangs. A pulse is the same with a short time; it ends on the level from before the pulse
and leaves a running time of the pin as it is. A reinit (apply) and the shutdown drop every time (they write
the rest values themselves).
"""
import logging
import queue
import threading
import time

from cfg.log_helpers import Throttle, log_throttled
from cfg.logger_config import logger
from poptGPIO.gpio_backend import CMD_TIMEOUT

LOG_TAG = 'poptGPIO: '
POLL_INTERVAL = 0.5         # s, read all pins (pinctrl: one call for all pins, ~3 ms)
CALL_TIMEOUT = 2.0          # s, synchronous calls (pin setup from the pin setup window)
_STOP = object()


class GpioWorker:
    def __init__(self, backend, poll_interval=POLL_INTERVAL, clock=time.monotonic):
        self.backend = backend
        self._clock = clock
        self._timed = {}            # pin: {'until', 'rest', 'p_until', 'p_back'} (write_until; under _lock)
        self._poll_interval = poll_interval
        self._lock = threading.Lock()
        self._pins = {}             # pin: dir_in (the pins the core may use)
        self._snap = {}             # pin: (level or None, time of the reading)
        self._pending = {}          # pin: queued writes not done yet
        self._rest_done = {}        # pin: True/False, rest value written by the thread
        self._rest_pending = {}     # pin: rest level of a reinit not done yet by the thread (S-A1)
        self._q = queue.Queue()
        self._th = None
        self._throttle = Throttle()     # a broken line must not flood the log every poll

    # ------------------------------------------------------------------ thread
    def start(self):
        if self.is_running():
            return
        self._th = threading.Thread(target=self._loop, name='poptGPIO_hw', daemon=True)
        self._th.start()

    def is_running(self) -> bool:
        return self._th is not None and self._th.is_alive()

    def stop(self, timeout=None) -> bool:
        """ Does the queued commands, then ends the thread. True if it ended.
        Default timeout: every queued command may take CMD_TIMEOUT (+ the running one). """
        th = self._th
        if th is None:
            return True
        if timeout is None:
            timeout = CMD_TIMEOUT * (self._q.qsize() + 2) + 1.0
        self._q.put(_STOP)
        if th is not threading.current_thread():
            th.join(timeout)
        if th.is_alive():
            logger.error(LOG_TAG + f"hardware thread did not end within {round(timeout, 1)} s")
            return False
        self._th = None
        return True

    def shutdown(self, rest: dict) -> bool:
        """ End of GPIO: every output gets its rest value, for sure (G5, review R18 S3), and
        every pin is released (all line FDs closed), whatever is still queued (review R19 S-A1:
        an 'apply' dropped right after a reinit left the old outputs on).
        Rest values: `rest` ({pin: level}) of the current config plus those of a reinit that
        did not run yet; only pins the backend really holds as output are written.
        Writes still queued are dropped (the rest value wins), the rest values go in front of
        the stop. If the thread hangs (e.g. pinctrl), the rest values that it did not confirm
        are written directly. True if all rest values are set. """
        with self._lock:
            self._rest_done = {}
            self._timed = {}            # the rest values below win
            combined = dict(self._rest_pending)
        combined.update(rest)
        rest = {pin: level for pin, level in combined.items() if self.backend.is_output(pin)}
        if self.is_running():
            self._drop_queued()
            for pin, level in rest.items():
                self._q.put(('rest', pin, bool(level)))
            self.stop()
        with self._lock:
            done = dict(self._rest_done)
            self._pending = {}
        ok = True
        for pin, level in rest.items():
            if done.get(pin) or not self.backend.is_output(pin):     # done, or released by a reinit
                continue
            if not self.backend.write(pin, bool(level)):
                logger.error(LOG_TAG + f"rest value pin {pin} = {int(bool(level))} not set ({self.backend.name})")
                ok = False
                continue
            self._store(pin, bool(level))
        if not self.is_running():
            if not self.backend.close_all():
                logger.error(LOG_TAG + f"not all pins released ({self.backend.name})")
                ok = False
        else:
            logger.error(LOG_TAG + "hardware thread still running: pins not released")
        return ok

    def _drop_queued(self):
        """ empties the queue: waiting calls get None, queued writes are forgotten """
        while True:
            try:
                item = self._q.get_nowait()
            except queue.Empty:
                return
            if isinstance(item, tuple) and item[0] == 'call':
                item[4].set()       # cancel
                item[3].set()       # the waiting caller gets None at once

    def _loop(self):
        next_poll = time.monotonic()
        while True:
            due = self._next_due()
            wait = next_poll - time.monotonic()
            if due is not None:
                wait = min(wait, due - self._clock())
            try:
                item = self._q.get(timeout=max(0.0, wait))
            except queue.Empty:
                item = None
            if item is _STOP:
                return
            try:
                if item is not None:
                    self._do(item)
                self._end_due()
                if time.monotonic() >= next_poll:
                    self.poll()
                    next_poll = time.monotonic() + self._poll_interval
            except Exception as e:      # the hardware thread must not die on one bad access
                log_throttled(logger, logging.ERROR, 'gpio_hw_exc', LOG_TAG + f"hardware thread: {e}",
                              throttle=self._throttle)

    def _do(self, item):
        kind = item[0]
        if kind == 'write':
            _kind, pin, level = item
            ok = self.backend.write(pin, level)
            with self._lock:
                self._pending[pin] = max(0, self._pending.get(pin, 1) - 1)
            if ok:
                self._store(pin, level)
            else:
                log_throttled(logger, logging.ERROR, ('gpio_hw_write', pin),
                              LOG_TAG + f"write pin {pin} = {int(level)} failed ({self.backend.name})",
                              throttle=self._throttle)
                self._store(pin, self.backend.read(pin))
        elif kind == 'rest':
            _kind, pin, level = item
            if not self.backend.is_output(pin):
                # a reinit ran just before: it wrote the rest value and released the pin (S-A1)
                with self._lock:
                    self._rest_done[pin] = True
                return
            ok = self.backend.write(pin, level)
            with self._lock:
                self._rest_done[pin] = bool(ok)
            if ok:
                self._store(pin, level)
        elif kind == 'apply':
            self._do_apply(item[1], item[2], item[3])
        elif kind == 'call':
            _kind, fnc, args, done, cancel, box = item
            if cancel.is_set():     # the caller gave up (timeout): do not run it any more
                return
            try:
                box.append(fnc(*args))
            finally:
                done.set()

    # ------------------------------------------------------------------ snapshot
    def _store(self, pin, level):
        with self._lock:
            self._snap[pin] = (level, time.time())

    def poll(self):
        """ Reads all pins in one go (skips pins with a queued write). """
        with self._lock:
            pins = [p for p in self._pins if not self._pending.get(p)]
        if not pins:
            return
        levels = self.backend.read_many(pins)
        now = time.time()
        with self._lock:
            for pin in pins:
                if self._pending.get(pin) or pin not in self._pins:
                    continue
                self._snap[pin] = (levels.get(pin), now)

    def read(self, pin: int):
        """ Last known physical level, None if unknown. Never touches the hardware. """
        with self._lock:
            return self._snap.get(pin, (None, 0))[0]

    def snapshot(self) -> dict:
        """ {pin: {'level', 'dir_in', 'time'}} for GUI / remote """
        with self._lock:
            return {pin: dict(level=self._snap.get(pin, (None, 0))[0], dir_in=dir_in,
                              time=self._snap.get(pin, (None, 0))[1])
                    for pin, dir_in in self._pins.items()}

    # ------------------------------------------------------------------ commands
    def call(self, fnc, *args, timeout=CALL_TIMEOUT):
        """ Runs fnc in the hardware thread and waits for it (directly if the thread is not
        running). None after a timeout; then it is not run later either. """
        if not self.is_running() or threading.current_thread() is self._th:
            return fnc(*args)
        done, cancel, box = threading.Event(), threading.Event(), []
        self._q.put(('call', fnc, args, done, cancel, box))
        if not done.wait(timeout):
            cancel.set()
            logger.error(LOG_TAG + f"hardware call {getattr(fnc, '__name__', fnc)} timed out")
            return None
        return box[0] if box else None

    def flush(self, timeout=CALL_TIMEOUT) -> bool:
        """ waits until every command queued so far is done """
        return bool(self.call(lambda: True, timeout=timeout))

    def setup_pin(self, pin: int, dir_in: bool, level=None) -> bool:
        return bool(self.call(self._setup_pin, pin, dir_in, level))

    def _setup_pin(self, pin, dir_in, level):
        if not self.backend.setup(pin, dir_in, level):
            with self._lock:
                self._pins.pop(pin, None)
                self._snap.pop(pin, None)
            return False
        with self._lock:
            self._pins[pin] = bool(dir_in)
        if not dir_in and level is not None:
            self._store(pin, bool(level))
        else:
            self._store(pin, self.backend.read(pin))
        return True

    def apply(self, rest: dict, pins: dict):
        """ New pin configuration in ONE step of the hardware thread (reinit, review R18 S4):
        rest values {pin: level} for the old outputs, old pins that are gone are released,
        then the new pins {pin: (dir_in, start level or None)} are set up.
        Returns at once; the core may use the new pins right away (its writes queue behind).
        A pin whose setup fails is logged and dropped from the snapshot. """
        with self._lock:
            old = set(self._pins) | set(rest)
            self._rest_pending.update({pin: bool(level) for pin, level in rest.items()})
            self._timed = {}            # a reinit writes the rest values itself
        if not self.is_running():
            self._do_apply(rest, pins, old)
            return
        with self._lock:
            self._pins = {pin: bool(dir_in) for pin, (dir_in, _level) in pins.items()}
            for pin in list(self._snap):
                if pin not in self._pins:
                    del self._snap[pin]
            for pin, (dir_in, level) in pins.items():
                if not dir_in and level is not None:
                    self._snap[pin] = (bool(level), time.time())
        self._q.put(('apply', dict(rest), dict(pins), old))

    def _do_apply(self, rest, pins, old):
        for pin, level in rest.items():
            if not self.backend.write(pin, bool(level)):
                logger.error(LOG_TAG + f"reinit: rest value pin {pin} not set ({self.backend.name})")
        with self._lock:
            for pin, level in rest.items():
                if self._rest_pending.get(pin) == bool(level):
                    del self._rest_pending[pin]
        for pin in set(old) - set(pins):
            self.backend.release(pin)
        for pin, (dir_in, level) in pins.items():
            if not self._setup_pin(pin, dir_in, level):
                logger.error(LOG_TAG + f"reinit: pin {pin} not set up ({self.backend.info()})")

    # ------------------------------------------------------------------ timed writes (R72 remote GPIO)
    def write_until(self, pin: int, level: bool, dur_s, rest: bool, pulse: bool = False, timeout=CALL_TIMEOUT):
        """ Writes level now and reads it back, in one job of the hardware thread; waits up to timeout.
        dur_s: seconds until the hardware thread writes rest (None or 0: no end time, a running one ends).
        pulse: the end goes back to the level before the pulse and a running time of the pin stays (then rest
        is that time's). The end time is entered BEFORE the write (SECURITY>PRP-74 SOLL 3): if anything fails
        after it, the pin still goes to rest. A second pulse during a pulse ends on the level before the first.
        -> (written, physical level read back or None); raises TimeoutError when the thread did not answer: a
        pulse keeps its end time, any other write leaves an end time NOW, so the pin goes to rest when the
        thread is free """
        level, rest = bool(level), bool(rest)
        timed = bool(dur_s) and dur_s > 0
        with self._lock:
            if self._pins.get(pin, True):           # unknown pin or input
                return False, None
            if pulse:
                if timed:
                    job = dict(self._timed.get(pin) or {})
                    if job.get('p_until') is not None and 'p_back' in job:
                        back = bool(job['p_back'])          # a pulse runs: the snapshot shows ITS level, keep
                    else:                                   # the level before the first (SECURITY-540 MUSS 1)
                        before = self._snap.get(pin, (None, 0))[0]      # back to it (a running time stays)
                        back = rest if before is None else bool(before)
                    self._timed[pin] = dict(job, p_until=self._clock() + dur_s, p_back=back)
            else:                                   # a new write replaces the time and a running pulse
                self._timed.pop(pin, None)
                if timed:
                    self._timed[pin] = dict(until=self._clock() + dur_s, rest=rest)
        box = self.call(self._timed_write, pin, level, dur_s if timed else None, pulse, timeout=timeout)
        if box is None:
            if not pulse:
                with self._lock:            # the write is dropped: the pin goes to rest as soon as the thread
                    job = self._timed.setdefault(pin, {})       # is free, never stays on (SECURITY-540 SOLL 5)
                    job.update(until=self._clock(), rest=rest)
            raise TimeoutError(f'pin {pin}: hardware thread did not answer')
        return box

    def _timed_write(self, pin, level, dur_s, pulse):
        ok = self.backend.write(pin, level)
        now = self._clock()
        with self._lock:
            job = self._timed.get(pin)
            if job is not None and dur_s is not None:       # the time runs from the real write on
                if pulse and 'p_until' in job:
                    job['p_until'] = now + dur_s
                elif not pulse and 'until' in job:
                    job['until'] = now + dur_s
        if not ok:
            log_throttled(logger, logging.ERROR, ('gpio_hw_write', pin),
                          LOG_TAG + f"write pin {pin} = {int(level)} failed ({self.backend.name})",
                          throttle=self._throttle)
        back = self.backend.read(pin)
        self._store(pin, back if back is not None else (level if ok else None))
        return bool(ok), back

    def _next_due(self):
        with self._lock:
            times = [t for job in self._timed.values() for t in (job.get('until'), job.get('p_until'))
                     if t is not None]
        return min(times) if times else None

    def _end_due(self):
        """ in the hardware thread: every time that is over writes its level (pulse back, rest) """
        now = self._clock()
        todo = []
        with self._lock:
            for pin, job in list(self._timed.items()):
                if job.get('until') is not None and now >= job['until']:
                    job.pop('until')
                    rest = bool(job.pop('rest', False))
                    if job.get('p_until') is not None:
                        job['p_back'] = rest                # a pulse runs: it ends on rest
                    else:
                        todo.append((pin, rest))
                if job.get('p_until') is not None and now >= job['p_until']:
                    job.pop('p_until')
                    todo.append((pin, bool(job.pop('p_back', False))))
                if not job:
                    del self._timed[pin]
        for pin, level in todo:
            if not self.backend.is_output(pin):
                continue
            if self.backend.write(pin, level):
                self._store(pin, level)
            else:
                logger.error(LOG_TAG + f"end of time: pin {pin} = {int(level)} not set ({self.backend.name})")
                self._store(pin, self.backend.read(pin))

    def expire_due(self):
        """ the end times when the hardware thread does not run (no thread, tests); with the thread a no-op """
        if not self.is_running():
            self._end_due()

    def clear_times(self, pins=None) -> list:
        """ drops the end times of pins (None: all) without writing; -> the pins that had one """
        with self._lock:
            gone = [p for p in list(self._timed) if pins is None or p in pins]
            for pin in gone:
                del self._timed[pin]
        return gone

    def times_left(self) -> dict:
        """ {pin: seconds left} of the running times and pulses (the later end of the two) """
        now = self._clock()
        with self._lock:
            return {pin: max(0.0, max(t for t in (job.get('until'), job.get('p_until')) if t is not None) - now)
                    for pin, job in self._timed.items()
                    if job.get('until') is not None or job.get('p_until') is not None}

    def write(self, pin: int, level: bool) -> bool:
        """ Queues the write and returns at once (False if the pin is no output). The snapshot
        shows the new level right away; a failed write puts the real level back. """
        level = bool(level)
        if not self.is_running():
            ok = self.backend.write(pin, level)
            if ok:
                self._store(pin, level)
            return ok
        with self._lock:
            if self._pins.get(pin, True):           # unknown pin or input
                return False
            self._pending[pin] = self._pending.get(pin, 0) + 1
            self._snap[pin] = (level, time.time())
        self._q.put(('write', pin, level))
        return True

    def release_pin(self, pin: int) -> bool:
        with self._lock:
            self._pins.pop(pin, None)
            self._snap.pop(pin, None)
        return bool(self.call(self.backend.release, pin))
