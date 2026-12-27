"""
PRP_GPIO.md sections 3-6: service 1 "GPIO" at the Pi, the handler of the PRP-UI hub. Tk-free.

    svc = GpioService(backend, has_right, audit, notice)
    hub.register_service(1, 'GPIO', svc.handle, max_digis=2, enabled=remote_gpio_enabled)

handle(peer, data, info) runs in the hub thread. peer is the call the verified pair key belongs to (the hub has
checked the tag before; SECURITY>PRP-74 SOLL 1): the rights are checked for it and for nothing from the frame.
Order: rate limit (no answer above it) -> format -> gpio.read -> no device -> SET/PULSE: gpio.set -> audit healthy
-> limits of the layout -> GPIO side -> audit of every SET/PULSE entry. Every error: BUSY, never a switch
(B-0318); the layout is reduced to the caller's rights (SET_MASK 0 without gpio.set, PLAN-WIZARD>PRP-2).

The same checks serve the CLI command GPIO (cli_cmd_gpio.py): read(), set_pins(), pulse(), sensors() with
way='cli'.
"""
import logging
import time
from collections import deque

from cfg.log_helpers import log_throttled
from cfg.logger_config import logger
from prp.prp_gpio import proto as P

RIGHT_READ = 'gpio_read'        # FUNCTION_RIGHTS names (core/rights: gpio.read, gpio.set; explicit_only)
RIGHT_SET = 'gpio_set'
RATE_MAX = 30                   # requests per peer and hour (O4, SECURITY>PRP-74)
RATE_WINDOW_S = 3600.0
PEERS_MAX = 256                 # peers whose rate is kept
AUDIT_ACTION = 'gpio_remote'
NOTICE_NO_RIGHT = 'prp_gpio_no_right'


class Refused(Exception):
    """ a check said no: status is the STATUS code """

    def __init__(self, status):
        super().__init__(status)
        self.status = status


class GpioService:
    def __init__(self, backend, has_right, audit, notice=None, clock=time.monotonic):
        """ backend() -> backend object (backend.py) or None; has_right(call, name) -> bool (SYS login / valid tag
        counts as the login); audit(action, call, **detail) -> True only when written; audit.healthy() is asked
        before SET/PULSE (audit_healthy=); notice(kind, call, text) never raises. """
        self._backend = backend
        self._has_right = has_right
        self._audit = audit
        self._notice = notice
        self._clock = clock
        self._rate = {}             # peer -> deque of request times

    # ------------------------------------------------------------------ hub handler
    def handle(self, peer, data, info=None):
        if not self._rate_ok(peer):
            return None
        data = bytes(data or b'')
        typ = data[0] if data else 0
        try:
            typ, fields = P.decode_request(data)
        except P.UnknownType:
            return P.ans_error(typ, P.ST_UNKNOWN_TYPE)
        except P.FormatError:
            return P.ans_error(typ, P.ST_FORMAT)
        try:
            if typ == P.T_LIST:
                return self._list(peer, fields['crc'])
            if typ == P.T_READ:
                crc, level, valid, age, held = self.read(peer)
                st = P.ST_OK if crc == fields['crc'] else P.ST_LAYOUT_CHANGED
                return P.ans_read(st, crc, level, valid, age, held)
            if typ == P.T_SENS:
                crc, age, values = self.sensors(peer)
                st = P.ST_OK if crc == fields['crc'] else P.ST_LAYOUT_CHANGED
                return P.ans_sens(st, crc, age, values)
            if typ == P.T_SET:
                results, level = self.set_pins(peer, fields['entries'], 'ui')
                return P.ans_set(P.ST_OK, results, level)
            result, level = self.pulse(peer, fields['pin'], fields['ms'], 'ui')
            return P.ans_pulse(P.ST_OK, fields['pin'], result, level)
        except Refused as ref:
            return P.ans_error(typ, ref.status)
        except Exception as ex:     # B-0318: any error is BUSY, never a switch
            log_throttled(logger, logging.WARNING, ('prp_gpio_handle', type(ex).__name__),
                          f"PRP GPIO: request {P.TYPE_NAMES.get(typ, typ)} from {peer} failed "
                          f"({type(ex).__name__}), BUSY")
            return P.ans_error(typ, P.ST_BUSY)

    def _rate_ok(self, peer) -> bool:
        now = self._clock()
        times = self._rate.get(peer)
        if times is None:
            if len(self._rate) >= PEERS_MAX:
                for old in [p for p, t in self._rate.items() if not t or now - t[-1] >= RATE_WINDOW_S]:
                    del self._rate[old]
                if len(self._rate) >= PEERS_MAX:
                    self._rate.pop(next(iter(self._rate)))
            times = self._rate[peer] = deque()
        while times and now - times[0] >= RATE_WINDOW_S:
            times.popleft()
        if len(times) >= RATE_MAX:
            log_throttled(logger, logging.INFO, ('prp_gpio_rate', peer),
                          f"PRP GPIO: {peer} above {RATE_MAX} requests per hour, not answered")
            return False
        times.append(now)
        return True

    # ------------------------------------------------------------------ checks shared with the CLI
    def _right(self, call, name) -> bool:
        try:
            return self._has_right(call, name) is True
        except Exception as ex:     # fail closed
            log_throttled(logger, logging.WARNING, ('prp_gpio_right', type(ex).__name__),
                          f"PRP GPIO: right {name} of {call} not readable ({type(ex).__name__}), refused")
            return False

    def _need(self, call, name, status):
        if not self._right(call, name):
            self._say(NOTICE_NO_RIGHT, call, name)
            raise Refused(status)

    def _say(self, kind, call, text):
        if self._notice is None:
            return
        try:
            self._notice(kind, call, text)
        except Exception as ex:     # a notice never stops the answer
            log_throttled(logger, logging.WARNING, ('prp_gpio_notice', type(ex).__name__),
                          f"PRP GPIO: notice {kind} failed ({type(ex).__name__})")

    def _gpio(self):
        obj = self._backend()
        if obj is None:
            raise Refused(P.ST_NO_DEVICE)
        return obj

    def layout_for(self, call, gpio=None):
        """ (layout reduced to the rights of call, body, crc); the caller has gpio.read """
        gpio = gpio or self._gpio()
        lay = gpio.layout()
        if not isinstance(lay, P.Layout):
            raise TypeError('layout')
        if self._right(call, RIGHT_SET):
            set_mask = lay.set_mask & lay.out_mask & lay.read_mask
        else:
            set_mask = 0
        limits = tuple(lim for lim in lay.limits if set_mask >> int(lim.pin) & 1)
        lay = lay._replace(set_mask=set_mask, limits=limits)
        body = P.layout_body(lay)
        return lay, body, P.layout_crc(body)

    def _list(self, call, crc):
        self._need(call, RIGHT_READ, P.ST_NO_READ_RIGHT)
        _lay, body, now = self.layout_for(call)
        if crc == now:
            return P.ans_list(P.ST_UNCHANGED, now)
        return P.ans_list(P.ST_OK, now, body)

    def read(self, call):
        """ (crc, level, valid, age_s, held) of the pins call may read """
        self._need(call, RIGHT_READ, P.ST_NO_READ_RIGHT)
        gpio = self._gpio()
        lay, _body, crc = self.layout_for(call, gpio)
        level, valid, age, held = gpio.state()
        mask = lay.read_mask
        held = [(int(p), int(left)) for p, left in held if mask >> int(p) & 1][:P.NHELD_MAX]
        return crc, int(level) & mask, int(valid) & mask, int(age), held

    def sensors(self, call):
        """ (crc, age_s, values) of the released sensors """
        self._need(call, RIGHT_READ, P.ST_NO_READ_RIGHT)
        gpio = self._gpio()
        lay, _body, crc = self.layout_for(call, gpio)
        known = {int(s.idx) for s in lay.sensors}
        age, values = gpio.sensors()
        values = [(int(i), v, bool(stale)) for i, v, stale in values if int(i) in known]
        return crc, int(age), values

    def _may_switch(self, call):
        self._need(call, RIGHT_READ, P.ST_NO_READ_RIGHT)
        gpio = self._gpio()
        self._need(call, RIGHT_SET, P.ST_NO_SET_RIGHT)
        healthy = getattr(self._audit, 'healthy', None)
        try:
            ok = callable(healthy) and healthy() is True
        except Exception as ex:     # fail closed: no switching without the audit (SECURITY>PRP-74 SOLL 2)
            log_throttled(logger, logging.WARNING, ('prp_gpio_audit_health', type(ex).__name__),
                          f"PRP GPIO: audit state not readable ({type(ex).__name__})")
            ok = False
        if not ok:
            log_throttled(logger, logging.ERROR, ('prp_gpio_audit_down',),
                          f"PRP GPIO: audit not healthy, switching by {call} refused (BUSY)")
            raise Refused(P.ST_BUSY)
        lay, _body, _crc = self.layout_for(call, gpio)
        return gpio, lay

    def set_pins(self, call, entries, way):
        """ -> ([(pin, result, level)], level mask) in the order of entries """
        try:
            gpio, lay = self._may_switch(call)
        except Refused as ref:
            for pin, value, dur in entries:
                self._write_audit(call, way, 'set', pin, value=value, dur=dur, result=ref.status)
            raise
        limits = {int(lim.pin): lim for lim in lay.limits}
        results = {}
        todo = []
        for k, (pin, value, dur) in enumerate(entries):
            lim = limits.get(int(pin))
            if lim is None or not lay.set_mask >> int(pin) & 1:
                results[k] = (pin, P.R_NOT_RELEASED, None)
            elif int(value) != int(lim.rest) and lim.max_on_s and (dur == 0 or dur > lim.max_on_s):
                results[k] = (pin, P.R_TOO_LONG, None)
            else:
                todo.append((k, (int(pin), int(value), int(dur))))
        if todo:
            try:
                done = list(gpio.set_pins([e for _k, e in todo], call, way))
            except Exception:
                # the GPIO side may have written some lines before it failed: the audit keeps the attempt
                for _k, (pin, value, dur) in todo:
                    self._write_audit(call, way, 'set', pin, value=value, dur=dur, result='error')
                raise
            if len(done) != len(todo):
                raise ValueError('set_pins: wrong number of results')
            for (k, _e), (pin, result, level) in zip(todo, done):
                results[k] = (int(pin), int(result), level)
        out = [results[k] for k in range(len(entries))]
        for (pin, value, dur), (_p, result, level) in zip(entries, out):
            self._write_audit(call, way, 'set', pin, value=value, dur=dur, result=result, level=level)
        try:
            level = int(gpio.state()[0]) & lay.read_mask
        except Exception as ex:      # the switch is done; only the header after it is unknown
            log_throttled(logger, logging.WARNING, ('prp_gpio_state', type(ex).__name__),
                          f"PRP GPIO: state after SET not readable ({type(ex).__name__})")
            level = 0
        return out, level

    def pulse(self, call, pin, ms, way):
        try:
            gpio, lay = self._may_switch(call)
        except Refused as ref:
            self._write_audit(call, way, 'pulse', pin, ms=ms, result=ref.status)
            raise
        lim = {int(x.pin): x for x in lay.limits}.get(int(pin))
        if lim is None or not lay.set_mask >> int(pin) & 1:
            result, level = P.R_NOT_RELEASED, None
        elif not lim.max_pulse_ms or int(ms) > lim.max_pulse_ms:
            result, level = P.R_TOO_LONG, None
        else:
            try:
                result, level = gpio.pulse(int(pin), int(ms), call, way)
            except Exception:
                self._write_audit(call, way, 'pulse', pin, ms=ms, result='error')
                raise
        self._write_audit(call, way, 'pulse', pin, ms=ms, result=result, level=level)
        return int(result), level

    def _write_audit(self, call, way, op, pin, **detail):
        result = detail.get('result')
        if isinstance(result, int) and result >= P.ST_ERROR_MIN:
            detail['result'] = P.STATUS_NAMES.get(result, result)     # refused before the GPIO side
        else:
            detail['result'] = P.RESULT_NAMES.get(result, result)
        try:
            if self._audit(AUDIT_ACTION, call, way=way, op=op, pin=int(pin), **detail) is not True:
                log_throttled(logger, logging.ERROR, ('prp_gpio_audit_lost',),
                              f"PRP GPIO: audit entry of {op} pin {pin} by {call} not written")
        except Exception as ex:      # the pin is switched already; the log keeps the trace
            log_throttled(logger, logging.ERROR, ('prp_gpio_audit', type(ex).__name__),
                          f"PRP GPIO: audit of {op} pin {pin} by {call} failed ({type(ex).__name__})")
