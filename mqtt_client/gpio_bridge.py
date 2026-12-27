"""
PRIO 107 step 5, MQTT side (DIREWOLF>WEB-1/-2, SECURITY>WEB-61): GPIO pins for Home Assistant.

The checks are not here: poptGPIO.mqtt_gate (DEV-Direwolf) is a thin layer on the remote GPIO with the same rules
(remote_conflicts with the live state, 'unknown' locked, mqtt_switch exactly True, mqtt_max_s > 0, switching via
GpioWorker.write_until with the emergency brake in the hardware thread). Its interface:

    pins(core) -> [{'pin': int, 'name': str, 'out': bool, 'switchable': bool, 'value': 0|1|None, 'on': bool|None,
                    'why': [str]}]
    set(core, pin, on) -> (ok: bool, reason: str)      # never raises, may wait up to 2 s (read back)
    release_all(core) -> [(pin, outcome)]                # MQTT off: every running MQTT time ends now with REST

ON moves the pin away from its rest (start) value for at most mqtt_max_s, OFF is the rest value and ends the
time; 'on' says whether the pin is away from rest (the switch state), 'value' is the logical level. out is True
only with mqtt_switch; other offered pins (mqtt_read) are states only (DIREWOLF>WEB-4, 0e4da5c51).

Because both may wait (the first pins() after a reinit, every set()), they never run in the MQTT network thread:
one worker 'popt-mqtt-gpio' calls them. The network thread only reads the cached pin list and puts jobs into a
queue of QUEUE_MAX; a full queue refuses at once (counted as flood), nothing blocks. The worker writes the audit
line for every attempt (the caller writes it, as for the remote GPIO): audit('mqtt', 'gpio_set', pin, value,
result). The thread runs only while the bridge is started (MQTT on and a GPIO group on) and is joined at stop.
SECURITY>KOORDINATION-540 SOLL 4: a switching bridge ends every running MQTT time at stop (MQTT off, commands off,
gpio_out off, a rebuild): release_all after the worker is joined - in the stopping thread, never the network thread
(it may wait up to 2 s a pin). No window is left (SECURITY>WEB-65): stop() marks the bridge closed before the join;
the worker then drops every ON (OFF goes through), and an ON that was already in set() when the bridge closed is
followed by release_all from the worker itself ('late'). Each release: on_release(outcomes, why) for the audit.
"""
import collections
import logging
import threading
import time

from cfg.log_helpers import log_throttled

logger = logging.getLogger(__name__)

REASONS = ('ok', 'not_allowed', 'not_set_up', 'unknown', 'alt', 'conflict', 'no_worker', 'busy', 'hw_error',
           'bad_value')
QUEUE_MAX = 4
REFRESH_S = 5.0
PIN_MAX = 27                    # BCM 0..27 (40-pin header)
JOIN_S = 3.0
RESULTS_MAX = 64
THREAD_NAME = 'popt-mqtt-gpio'


def _clean_pin(item):
    """ one entry of pins(): only the known fields, typed; None if broken """
    if not isinstance(item, dict):
        return None
    pin = item.get('pin')
    if isinstance(pin, bool) or not isinstance(pin, int) or not 0 <= pin <= PIN_MAX:
        return None
    value = item.get('value')
    why = item.get('why')
    on = item.get('on')
    return {'pin': pin, 'name': str(item.get('name') or ''), 'out': item.get('out') is True,
            'switchable': item.get('switchable') is True,
            'value': value if value in (0, 1) and not isinstance(value, bool) else None,
            'on': on if isinstance(on, bool) else None,
            'why': [str(w) for w in why][:8] if isinstance(why, (list, tuple)) else []}


def core_gate(core):
    """ (pins_fn, set_fn, release_fn) for poptGPIO.mqtt_gate on this core; without the module (not built, no
        GPIO) pins are empty, every set is 'not_set_up' and nothing is released. Imported at the call. """
    def _gate():
        try:
            from poptGPIO import mqtt_gate
        except ImportError:
            return None
        return mqtt_gate

    def pins():
        gate = _gate()
        return gate.pins(core) if gate is not None else []

    def set_pin(pin, on):
        gate = _gate()
        return gate.set(core, pin, on) if gate is not None else (False, 'not_set_up')

    def release():
        gate = _gate()
        fnc = getattr(gate, 'release_all', None) if gate is not None else None
        return fnc(core) if callable(fnc) else []
    return pins, set_pin, release


class GpioBridge:
    def __init__(self, pins_fn, set_fn, audit=None, clock=time.monotonic, threaded=True, release_fn=None,
                 on_release=None):
        """ audit(**detail): the security audit line ('mqtt', 'gpio_set'); threaded=False: run_once() by hand;
            release_fn() -> [(pin, outcome)]: only for a switching bridge (SOLL 4); on_release(outcomes, why) """
        self._pins_fn = pins_fn
        self._set_fn = set_fn
        self._release_fn = release_fn
        self._on_release = on_release
        self._closed = False            # SOLL 4: set by stop() before the join - the worker drops every ON after it
        self._audit = audit
        self._clock = clock
        self._threaded = threaded
        self._lock = threading.Lock()
        self._jobs = collections.deque()
        self._results = []
        self._pins = []
        self._refreshed = None
        self._wake = threading.Event()
        self._stop = threading.Event()
        self._thread = None

    # ------------------------------------------------------------------ network thread (never blocks)
    def snapshot(self) -> list:
        with self._lock:
            return [dict(p) for p in self._pins]

    def pin(self, pin: int):
        with self._lock:
            for item in self._pins:
                if item['pin'] == pin:
                    return dict(item)
        return None

    def submit(self, pin: int, on: bool) -> bool:
        """ False: queue full or stopped - refused at once """
        with self._lock:
            if self._stop.is_set() or len(self._jobs) >= QUEUE_MAX:
                return False
            self._jobs.append((pin, bool(on)))
        self._wake.set()
        return True

    def take_results(self) -> list:
        """ (pin, on, reason) of the attempts since the last call """
        with self._lock:
            out, self._results = self._results, []
        return out

    def queued(self) -> int:
        with self._lock:
            return len(self._jobs)

    # ------------------------------------------------------------------ life cycle
    def start(self):
        with self._lock:
            self._closed = False
        self._stop.clear()
        if self._threaded and self._thread is None:
            self._thread = threading.Thread(target=self._run, name=THREAD_NAME, daemon=True)
            self._thread.start()

    def stop(self, timeout: float = JOIN_S, why: str = 'stop') -> list:
        """ ends the worker; a switching bridge then ends every running MQTT time -> [(pin, outcome)] """
        with self._lock:
            self._closed = True         # before the join: an ON the worker takes from now on is dropped
            self._jobs.clear()
        self._stop.set()
        self._wake.set()
        thread, self._thread = self._thread, None
        if thread is not None and thread is not threading.current_thread():
            thread.join(timeout)
        return self._release(why)

    def _release(self, why: str) -> list:
        release = self._release_fn
        if release is None:
            return []
        try:
            raw = release() or []
            out = [(int(pin), str(outcome)) for pin, outcome in raw][:PIN_MAX + 1]
        except Exception as exc:       # noqa: BLE001 - stopping goes on; the hardware thread ends the time anyway
            log_throttled(logger, logging.ERROR, ('mqtt', 'gpio', 'release', type(exc).__name__),
                          'MQTT: running GPIO times not ended (%s)', type(exc).__name__)
            return []
        for pin, outcome in out:
            logger.warning('MQTT: GPIO pin %d back to rest (%s: %s)', pin, why, outcome)
        if out and self._on_release is not None:
            try:
                self._on_release(out, why)
            except Exception as exc:       # noqa: BLE001 - the pins are at rest; only the record is missing
                log_throttled(logger, logging.WARNING, ('mqtt', 'gpio', 'release_audit', type(exc).__name__),
                              'MQTT: GPIO release not audited (%s)', type(exc).__name__)
        return out

    # ------------------------------------------------------------------ worker
    def _run(self):
        while not self._stop.is_set():
            try:
                self.run_once()
            except Exception as exc:       # noqa: BLE001 - the worker never ends silently
                log_throttled(logger, logging.ERROR, ('mqtt', 'gpio', 'worker', type(exc).__name__),
                              'MQTT: GPIO worker error (%s)', type(exc).__name__)
            self._wake.wait(REFRESH_S)
            self._wake.clear()

    def run_once(self):
        """ every job in the queue, then the pin list when a job ran or REFRESH_S is over """
        ran = False
        while not self._stop.is_set():
            with self._lock:
                job = self._jobs.popleft() if self._jobs else None
            if job is None:
                break
            self._do(*job)
            ran = True
        now = self._clock()
        if ran or self._refreshed is None or now - self._refreshed >= REFRESH_S:
            self._refreshed = now
            self._refresh()

    def _do(self, pin, on):
        with self._lock:
            closed = self._closed
        if closed and on:               # SOLL 4: after stop() no ON reaches the gate (OFF still does)
            self._record(pin, on, 'not_allowed')
            return
        try:
            result = self._set_fn(pin, on)
            ok, reason = result if isinstance(result, tuple) and len(result) == 2 else (False, 'hw_error')
        except Exception as exc:       # noqa: BLE001 - the gate promises never to raise; if it does: hw_error
            log_throttled(logger, logging.ERROR, ('mqtt', 'gpio', 'set', type(exc).__name__),
                          'MQTT: GPIO set failed (%s)', type(exc).__name__)
            ok, reason = False, 'hw_error'
        reason = reason if reason in REASONS else 'hw_error'
        if ok is not True and reason == 'ok':
            reason = 'hw_error'
        if ok is True:
            reason = 'ok'
        self._record(pin, on, reason)
        with self._lock:
            late = self._closed
        if late and on:                 # the bridge closed while this ON was in set(): end it now ourselves
            self._release('late')

    def _record(self, pin, on, reason):
        with self._lock:
            if len(self._results) < RESULTS_MAX:
                self._results.append((pin, on, reason))
        if self._audit is not None:
            try:
                self._audit(pin=pin, value=1 if on else 0, result=reason)
            except Exception as exc:       # noqa: BLE001
                log_throttled(logger, logging.WARNING, ('mqtt', 'gpio', 'audit'),
                              'MQTT: GPIO audit failed (%s)', type(exc).__name__)

    def _refresh(self):
        try:
            raw = self._pins_fn()
            pins = [p for p in (_clean_pin(i) for i in (raw or ())) if p is not None]
        except Exception as exc:       # noqa: BLE001 - keep the last list
            log_throttled(logger, logging.WARNING, ('mqtt', 'gpio', 'pins', type(exc).__name__),
                          'MQTT: GPIO pins not read (%s)', type(exc).__name__)
            return
        seen, out = set(), []
        for item in pins:
            if item['pin'] not in seen:
                seen.add(item['pin'])
                out.append(item)
        with self._lock:
            self._pins = out
