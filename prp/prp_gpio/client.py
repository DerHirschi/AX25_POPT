"""
PRP_GPIO.md section 7/11: the client object of the operator, one per peer. Tk-free (B-0049): the window
(DEV-GUI-2) and the facade talk only to it, never to the hub.

    cli = GpioClient(hub, own, peer, port_id, vias)
    cli.refresh(now)                 LIST if the layout is not known, then READ and SENS (one after the other)
    cli.set_pin(pin, value, dur_s)   collected while a request is open; leaves as one SET of up to 8 entries
    cli.pulse(pin, ms)
    cli.set_interval(minutes)        automatic READ+SENS: 0 (off) / 5 / 15 / 60, only while the window ticks
    cli.tick(now)                    sends the next queued request; the window calls it while it is open
    cli.rows() -> dict               the data of section 11 (plain data, for the facade)

Requests go out one at a time (one open request per peer, appendix B). An answer comes from the hub thread
(on_done) - while the hub holds its own lock. on_done therefore only puts it into an inbox (deque, no lock of
ours: no ABBA deadlock with a window thread inside tick -> hub.request); tick() and rows() take it out.
Names of the peer are foreign text: control and bidi characters shown
visibly and cut to NAME_SHOW characters before they reach the GUI (SECURITY>PRP-74 SOLL 4).
"""
import threading
import time
from collections import deque

from prp.prp_gpio import header
from prp.prp_gpio import proto as P
from prp.prp_shell.client import clean_output

MANUAL_MIN_S = 10.0             # "Refresh" by hand at most every 10 s
INTERVALS = (0, 5, 15, 60)      # minutes of the automatic refresh; 0 = off (the default)
NAME_SHOW = 12

E_NO_KEY, E_PATH, E_NO_ANSWER, E_BAD_ANSWER, E_BUSY_PEER = (
    'no_key', 'path_too_long', 'no_answer', 'bad_answer', 'busy')


# a name is one line: CR, LF and TAB shown as \xNN like the other control characters (clean_output keeps \n and
# \t for the shell output and turns \r into \n; a pin label must never break, KOORDINATION after TESTWACHE T4)
_ONE_LINE = str.maketrans({'\r': '\\x0d', '\n': '\\x0a', '\t': '\\x09'})


def show_name(text) -> str:
    """ a name of the peer as the GUI may show it (T4): one line, every control and bidi character visible,
    at most NAME_SHOW characters """
    return clean_output(str(text or '').translate(_ONE_LINE))[:NAME_SHOW]


class GpioClient:
    def __init__(self, hub, own, peer, port_id, vias=(), clock=time.monotonic, layouts=None):
        """ layouts: optional dict-like cache peer -> (crc, proto.Layout) kept by the caller """
        self._hub = hub
        self.own, self.peer, self.port_id, self.vias = str(own).upper(), str(peer).upper(), port_id, tuple(vias)
        self._clock = clock
        self._lock = threading.RLock()
        self._layouts = layouts if layouts is not None else {}
        cached = self._layouts.get(self.peer)
        self._crc, self._layout = cached if cached else (0, None)
        self._queue = []                # ops: ('list',), ('read',), ('sens',), ('set', entries), ('pulse', pin, ms)
        self._open = None
        self._inbox = deque()           # (op, good, data) from the hub thread
        self._wanted = {}               # pin -> (value, dur) collected for the next SET
        self._pending = {}              # pin -> 'sent' / 'confirmed' / 'refused:<code>' / 'unconfirmed'
        self._unknown_types = set()
        self._interval = 0
        self._last_manual = None
        self._last_auto = None
        self.svc_ver = None
        self.level = self.valid = 0
        self.held = {}
        self.age_s = None
        self.stamp = None               # clock() of the last READ answer
        self.sensors = {}               # idx -> (value or None, stale)
        self.error = ''                 # last error ('' after a good answer)

    # ------------------------------------------------------------------ the window's calls
    def refresh(self, now=None, manual=True) -> bool:
        now = self._clock() if now is None else now
        with self._lock:
            if manual:
                if self._last_manual is not None and now - self._last_manual < MANUAL_MIN_S:
                    return False
                self._last_manual = now
            for op in (('read',), ('sens',)):
                if op not in self._queue:
                    self._queue.append(op)
            if self._layout is None and ('list',) not in self._queue:
                self._queue.insert(0, ('list',))
        self.tick(now)
        return True

    def set_pin(self, pin, value, dur_s=0) -> bool:
        pin, value, dur_s = int(pin), 1 if value else 0, max(0, int(dur_s))
        with self._lock:
            if pin not in self._wanted and len(self._wanted) >= P.SET_MAX:
                return False
            self._wanted[pin] = (value, dur_s)          # a newer value for the same pin replaces the older
            self._pending[pin] = 'sent'
        self.tick()
        return True

    def pulse(self, pin, ms) -> bool:
        with self._lock:
            self._flush_wanted()            # C6: SETs clicked before this pulse go before it
            self._queue.append(('pulse', int(pin), int(ms)))
            self._pending[int(pin)] = 'sent'
        self.tick()
        return True

    def discard(self) -> int:
        """ drops what is collected and not sent yet (the SET entries and queued PULSEs), sends nothing; their
        pins lose the 'sent' mark unless the open request carries them -> the number dropped """
        with self._lock:
            self._take_answers()
            writes = [op for op in self._queue if op[0] in ('set', 'pulse')]     # set: flushed before a pulse
            pins = list(self._wanted) + [pin for op in writes for pin in self._pins_of(op)]
            dropped = self._unsent()
            self._wanted = {}
            self._queue = [op for op in self._queue if op[0] not in ('set', 'pulse')]
            keep = set(self._pins_of(self._open)) if self._open is not None else set()
            for pin in pins:
                if pin not in keep and self._pending.get(pin) == 'sent':
                    del self._pending[pin]
            return dropped

    def _unsent(self) -> int:
        return len(self._wanted) + sum(len(self._pins_of(op)) for op in self._queue if op[0] in ('set', 'pulse'))

    def set_interval(self, minutes) -> bool:
        if minutes not in INTERVALS:
            return False
        with self._lock:
            self._interval = minutes
        return True

    def tick(self, now=None):
        now = self._clock() if now is None else now
        with self._lock:
            self._take_answers()
            if self._interval and (self._last_auto is None or now - self._last_auto >= self._interval * 60):
                self._last_auto = now
                for op in (('read',), ('sens',)):
                    if op not in self._queue:
                        self._queue.append(op)
            if self._open is not None:
                return
            self._flush_wanted()
            while self._queue:
                op = self._queue.pop(0)
                if self._send(op):
                    return

    def _flush_wanted(self):
        """ the collected SETs into the queue: before reads, but after the writes queued earlier (C6, R72 bug
        hunt: a SET clicked after a PULSE must not overtake it) """
        if not self._wanted:
            return
        entries = [(pin, v, d) for pin, (v, d) in sorted(self._wanted.items())]
        self._wanted = {}
        at = max((i + 1 for i, op in enumerate(self._queue) if op[0] in ('set', 'pulse')), default=0)
        self._queue.insert(at, ('set', entries))

    # ------------------------------------------------------------------ requests and answers
    def _data(self, op) -> bytes:
        kind = op[0]
        if kind == 'list':
            return P.req_list(self._crc)
        if kind == 'read':
            return P.req_read(self._crc)
        if kind == 'sens':
            return P.req_sens(self._crc)
        if kind == 'set':
            return P.req_set(op[1])
        return P.req_pulse(op[1], op[2])

    def _type(self, op) -> int:
        return {'list': P.T_LIST, 'read': P.T_READ, 'sens': P.T_SENS, 'set': P.T_SET, 'pulse': P.T_PULSE}[op[0]]

    def _send(self, op) -> bool:
        """ True when the request is out (now open) """
        if self._type(op) in self._unknown_types:
            # C4: the peer does not know this type (section 8): the op ends refused, its pins do not stay 'sent'
            self._fail(op, P.STATUS_NAMES[P.ST_UNKNOWN_TYPE])
            return False
        if len(self.vias) > P.MAX_DIGIS:
            self._fail(op, E_PATH)
            return False
        try:
            data = self._data(op)
        except P.FormatError:
            self._fail(op, E_BAD_ANSWER)
            return False
        self._open = op
        ok = self._hub.request(self.own, self.peer, self.port_id, P.SERVICE_ID, data,
                               lambda good, ans, _op=op: self._done(_op, good, ans), vias=self.vias)
        if ok:
            return True
        self._open = None
        busy = getattr(self._hub, 'busy', None)
        if callable(busy) and busy(self.peer):
            # C7: another request to this peer is still open (a closed window's): this op waits for the next tick
            # instead of failing - before, one tick dropped the whole queue as busy
            self._queue.insert(0, op)
            self.error = E_BUSY_PEER
            return True
        self._fail(op, E_NO_KEY)
        return False

    def _fail(self, op, error):
        self.error = error
        for pin in self._pins_of(op):
            if not self._newer(pin, op):
                self._pending[pin] = 'unconfirmed' if error == E_NO_ANSWER else f'refused:{error}'

    def _newer(self, pin, op) -> bool:
        """ C5: a newer value for pin is collected or queued and not sent yet - its 'sent' mark stays """
        if pin in self._wanted:
            return True
        return any(other is not op and pin in self._pins_of(other) for other in self._queue)

    def _mark(self, pin, op, mark):
        if not self._newer(pin, op):
            self._pending[pin] = mark

    @staticmethod
    def _pins_of(op):
        if op[0] == 'set':
            return [e[0] for e in op[1]]
        if op[0] == 'pulse':
            return [op[1]]
        return []

    def _done(self, op, good, data):
        """ hub thread, hub lock held: only the inbox """
        self._inbox.append((op, good, data))

    def _take_answers(self):
        while self._inbox:
            op, good, data = self._inbox.popleft()
            if self._open is op:
                self._open = None
            if not good:
                self._fail(op, E_NO_ANSWER)
                continue
            try:
                self._answer(op, data)
            except P.FormatError:
                self._fail(op, E_BAD_ANSWER)

    def _answer(self, op, data):
        typ = self._type(op)
        ans = P.decode_answer(data, typ, n_set=len(op[1]) if op[0] == 'set' else 0)
        if ans.status == P.ST_UNKNOWN_TYPE:
            self._unknown_types.add(typ)          # section 8: not used again for this peer until the next LIST
        if ans.status >= P.ST_ERROR_MIN:
            code = P.STATUS_NAMES.get(ans.status, f'code {ans.status}')
            self.error = code
            for pin in self._pins_of(op):
                self._mark(pin, op, f'refused:{code}')
            return
        self.error = ''
        f = ans.fields
        if typ == P.T_LIST:
            self._unknown_types.clear()
            self.svc_ver = f['svc_ver']
            if ans.status == P.ST_OK and f['layout'] is not None:
                self._layout, self._crc = f['layout'], f['crc']
                self._layouts[self.peer] = (self._crc, self._layout)
        elif typ == P.T_READ:
            self.level, self.valid, self.age_s = f['level'], f['valid'], f['age_s']
            self.held = dict(f['held'])
            self.stamp = self._clock()
        elif typ == P.T_SENS:
            self.sensors = {idx: (val, stale) for idx, val, stale in f['values']}
        elif typ == P.T_SET:
            for pin, result, level in f['results']:
                self._mark(pin, op, 'confirmed' if result == P.R_DONE else
                           f"refused:{P.RESULT_NAMES.get(result, f'code {result}')}")
            self.level = f['level']
        else:
            r = f['result']
            self._mark(f['pin'], op, 'confirmed' if r == P.R_DONE else
                       f"refused:{P.RESULT_NAMES.get(r, f'code {r}')}")
        if ans.status == P.ST_LAYOUT_CHANGED and ('list',) not in self._queue:
            self._layout = None
            self._queue.insert(0, ('list',))

    # ------------------------------------------------------------------ for the GUI
    def rows(self) -> dict:
        with self._lock:
            self._take_answers()
            lay = self._layout
            limits = {lim.pin: lim for lim in lay.limits} if lay else {}
            names = {int(p): show_name(n) for p, n in lay.names} if lay else {}
            by_pin = {}
            head = []
            if lay:
                for sen in lay.sensors:
                    kind = P.KINDS.get(sen.kind, ('?', 'raw'))
                    value, stale = self.sensors.get(sen.idx, (None, False))
                    item = {'kind': sen.kind, 'name': kind[0], 'what': kind[1], 'stale': stale,
                            'value': None if value is None else value / P.KIND_SCALE}
                    (head if sen.pin == P.PIN_NONE else by_pin.setdefault(sen.pin, [])).append(item)
            pins = []
            for phys in sorted(header.PINS):
                kind, bcm = header.PINS[phys]
                row = {'phys': phys, 'kind': kind, 'bcm': bcm, 'bus': header.BUS.get(bcm, '')}
                if bcm is not None:
                    bit = 1 << bcm
                    lim = limits.get(bcm)
                    row.update({
                        'name': names.get(bcm) or f'BCM {bcm}',
                        'readable': bool(lay and lay.read_mask & bit), 'out': bool(lay and lay.out_mask & bit),
                        'settable': bool(lay and lay.set_mask & bit),
                        'max_on_s': lim.max_on_s if lim else 0, 'max_pulse_ms': lim.max_pulse_ms if lim else 0,
                        'rest': lim.rest if lim else 0,
                        'level': bool(self.level & bit) if self.valid & bit else None,
                        'left_s': self.held.get(bcm), 'pending': self._pending.get(bcm, ''),
                        'sensors': by_pin.get(bcm, [])})
                pins.append(row)
            age = None
            if self.stamp is not None and self.age_s is not None:
                age = int(self.age_s + self._clock() - self.stamp)
            return {'peer': self.peer, 'own': self.own, 'port_id': self.port_id, 'vias': list(self.vias),
                    'svc_ver': self.svc_ver, 'layout': lay is not None, 'busy': self._open is not None,
                    'age_s': age, 'interval': self._interval, 'error': self.error, 'wanted': self._unsent(),
                    'pins': pins,
                    'head_sensors': head}
