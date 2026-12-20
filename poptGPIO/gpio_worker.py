"""
PoPT GPIO hardware thread (DEV-Automation S1, G1).

All hardware access runs in one thread 'poptGPIO_hw'. The core tasker and the GUI only
touch a snapshot: write() queues the command and returns at once, read() returns the
last known level. Measured on a Pi 4 (pinctrl): one write took 33 ms, one read 16 ms,
both inside the core loop before S1.

Levels are PHYSICAL levels, as in gpio_backend.
"""
import logging
import queue
import threading
import time

from cfg.log_helpers import Throttle, log_throttled
from cfg.logger_config import logger

LOG_TAG = 'poptGPIO: '
POLL_INTERVAL = 0.5         # s, read all pins (pinctrl: one call for all pins, ~3 ms)
CALL_TIMEOUT = 2.0          # s, synchronous calls (pin setup from the GUI)
_STOP = object()


class GpioWorker:
    def __init__(self, backend, poll_interval=POLL_INTERVAL):
        self.backend = backend
        self._poll_interval = poll_interval
        self._lock = threading.Lock()
        self._pins = {}             # pin: dir_in
        self._snap = {}             # pin: (level or None, time of the reading)
        self._pending = {}          # pin: queued writes not done yet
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

    def stop(self, timeout=CALL_TIMEOUT) -> bool:
        """ Does the queued commands, then ends the thread. True if it ended. """
        th = self._th
        if th is None:
            return True
        self._q.put(_STOP)
        if th is not threading.current_thread():
            th.join(timeout)
        if th.is_alive():
            logger.error(LOG_TAG + f"hardware thread did not end within {timeout} s")
            return False
        self._th = None
        return True

    def _loop(self):
        next_poll = time.monotonic()
        while True:
            try:
                item = self._q.get(timeout=max(0.0, next_poll - time.monotonic()))
            except queue.Empty:
                item = None
            if item is _STOP:
                return
            try:
                if item is not None:
                    self._do(item)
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
        elif kind == 'call':
            _kind, fnc, args, done, box = item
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
        running). None after a timeout. """
        if not self.is_running() or threading.current_thread() is self._th:
            return fnc(*args)
        done, box = threading.Event(), []
        self._q.put(('call', fnc, args, done, box))
        if not done.wait(timeout):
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
            return False
        with self._lock:
            self._pins[pin] = bool(dir_in)
        if not dir_in and level is not None:
            self._store(pin, bool(level))
        else:
            self._store(pin, self.backend.read(pin))
        return True

    def write(self, pin: int, level: bool) -> bool:
        """ Queues the write and returns at once (False if the pin is no output). The snapshot
        shows the new level right away; a failed write puts the real level back. """
        level = bool(level)
        if not self.backend.is_output(pin):
            return False
        if not self.is_running():
            ok = self.backend.write(pin, level)
            if ok:
                self._store(pin, level)
            return ok
        with self._lock:
            self._pending[pin] = self._pending.get(pin, 0) + 1
            self._snap[pin] = (level, time.time())
        self._q.put(('write', pin, level))
        return True

    def release_pin(self, pin: int) -> bool:
        with self._lock:
            self._pins.pop(pin, None)
            self._snap.pop(pin, None)
        return bool(self.call(self.backend.release, pin))
