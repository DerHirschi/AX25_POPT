"""
Testwache PRIO 106 (KOORDINATION): BLIND tests of remote GPIO, service 1 over PRP-UI, against the spec
doc/protokolle/PRP_GPIO.md (spec/prp-gpio @ 39bd2ba3e). Written without the code of DEV-PRP / DEV-Direwolf.

Parts:
- Oracle: an own codec of section 3 (big endian, masks bit n = BCM n), used to build requests and read answers.
- Budget (section 8): DATA, frame and air time of every row of the table, the 200 B limit, the 224 B info field.
  Runs now (pure spec arithmetic).
- Hub (section 2, T1, T5): max_digis=2 dropped before the tag check, no counter written, 3-argument handler with
  info {'digis', 'port_id'}, old 2-argument handlers unchanged, a foreign FROM call with another pair's tag never
  reaches the handler. Runs once register_service takes max_digis.
- Service (sections 3-6, T2, T6, T7, T9): the handler with a fake GPIO side of section 9 (layout / state /
  set_pins / pulse / sensors). The spec names no entry point of the handler; ONE binding (bind_service below)
  is to be filled once the module exists - everything else is fixed by the wire format. Skipped until then.
- Rights (O2): gpio.read and gpio.set explicit_only + needs_login. Skipped until gpio.read is registered.
Calls MD<n>xxx.
"""
import cli  # noqa: F401
import importlib
import importlib.util
import inspect
import os
import shutil
import struct
import tempfile
import unittest
import zlib
from unittest import mock

from prp.prp_ui import hub as hub_mod
from prp.prp_ui.hub import PRPDatagramHub
from prp.prp_ui.ui_sig import UISigStore

KEY = bytes(range(16))
KEY2 = bytes(range(16, 32))
OPER, PI, STRANGER = 'MD1OPR', 'MD2PIX', 'MD3FRM'

# ------------------------------------------------------------------ section 4
OK, UNCHANGED, LAYOUT_CHANGED = 0x00, 0x01, 0x02
FORMAT, UNKNOWN_TYPE, NO_READ_RIGHT, NO_DEVICE, BUSY, NO_SET_RIGHT = 0x10, 0x11, 0x12, 0x13, 0x14, 0x15
DONE, NOT_RELEASED, TOO_LONG, CONFLICT, HW_ERROR = 0, 1, 2, 3, 4
LIST, READ, SET, PULSE, SENS = 1, 2, 3, 4, 5


# ------------------------------------------------------------------ oracle codec (section 3)
def mask(pins):
    m = 0
    for p in pins:
        m |= 1 << p
    return m


def req_list(crc=0):
    return struct.pack('>BI', LIST, crc)


def req_read(crc=0):
    return struct.pack('>BI', READ, crc)


def req_sens(crc=0):
    return struct.pack('>BI', SENS, crc)


def req_set(entries):
    return struct.pack('>BB', SET, len(entries)) + b''.join(struct.pack('>BBH', p, v, d) for p, v, d in entries)


def req_pulse(pin, ms):
    return struct.pack('>BBH', PULSE, pin, ms)


def list_body(read_mask, out_mask, set_mask, sets=(), sens=(), names=()):
    """ the bytes from READ_MASK to the end (the CRC is taken over them) """
    b = struct.pack('>III', read_mask, out_mask, set_mask)
    b += struct.pack('>B', len(sets)) + b''.join(struct.pack('>BHHB', *s) for s in sets)
    b += struct.pack('>B', len(sens)) + b''.join(struct.pack('>BBB', *s) for s in sens)
    for pin, name in names:
        raw = name.encode('utf-8')
        b += struct.pack('>BB', pin, len(raw)) + raw
    return b


def ans_list(body, status=OK):
    crc = zlib.crc32(body) & 0xFFFFFFFF
    return struct.pack('>BBBI', 0x81, status, 1, crc) + (body if status == OK else b'')


def ans_read(n_held):
    return struct.pack('>BBIIIHB', 0x82, OK, 0, 0, 0, 0, n_held) + b'\0\0\0' * n_held


def ans_sens(n):
    return struct.pack('>BBIHB', 0x85, OK, 0, 0, n) + b'\0\0\0' * n


def ans_set(n):
    return struct.pack('>BB', 0x83, OK) + b'\0\0\0' * n + struct.pack('>I', 0)


def ans_pulse():
    return struct.pack('>BBBBB', 0x84, OK, 17, DONE, 1)


def parse_list(data):
    typ, status = data[0], data[1]
    out = {'type': typ, 'status': status}
    if status >= 0x10:
        return out
    out['ver'], out['crc'] = data[2], struct.unpack_from('>I', data, 3)[0]
    if status != OK:
        return out
    o = 7
    out['read'], out['out'], out['set'] = struct.unpack_from('>III', data, o)
    o += 12
    n = data[o]
    o += 1
    out['sets'] = [struct.unpack_from('>BHHB', data, o + 6 * i) for i in range(n)]
    o += 6 * n
    n = data[o]
    o += 1
    out['sens'] = [struct.unpack_from('>BBB', data, o + 3 * i) for i in range(n)]
    o += 3 * n
    names = {}
    while o + 2 <= len(data):
        pin, ln = data[o], data[o + 1]
        names[pin] = data[o + 2:o + 2 + ln].decode('utf-8', 'replace')
        o += 2 + ln
    out['names'] = names
    out['body_crc_ok'] = (zlib.crc32(data[7:]) & 0xFFFFFFFF) == out['crc']
    return out


def parse_read(data):
    typ, status = data[0], data[1]
    if status >= 0x10:
        return {'type': typ, 'status': status}
    crc, level, valid, age, n = struct.unpack_from('>IIIHB', data, 2)
    held = [struct.unpack_from('>BH', data, 17 + 3 * i) for i in range(n)]
    return {'type': typ, 'status': status, 'crc': crc, 'level': level, 'valid': valid, 'age': age, 'held': held}


def parse_set(data, n):
    typ, status = data[0], data[1]
    if status >= 0x10:
        return {'type': typ, 'status': status}
    res = [struct.unpack_from('>BBB', data, 2 + 3 * i) for i in range(n)]
    return {'type': typ, 'status': status, 'res': res, 'level': struct.unpack_from('>I', data, 2 + 3 * n)[0]}


def parse_pulse(data):
    if data[1] >= 0x10:
        return {'type': data[0], 'status': data[1]}
    return {'type': data[0], 'status': data[1], 'pin': data[2], 'result': data[3], 'level': data[4]}


def parse_sens(data):
    typ, status = data[0], data[1]
    if status >= 0x10:
        return {'type': typ, 'status': status}
    crc, age, n = struct.unpack_from('>IHB', data, 2)
    vals = [struct.unpack_from('>Bh', data, 9 + 3 * i) for i in range(n)]
    return {'type': typ, 'status': status, 'crc': crc, 'age': age, 'vals': vals}


# ------------------------------------------------------------------ section 8
REQ_FIXED, ANS_FIXED, DIGI_B, TXD, BPS = 40, 44, 7, 0.3, 150.0


def air(frame):
    return TXD + frame / BPS


class Budget(unittest.TestCase):
    """ every row of the table of section 8 from the message layout of section 3 """
    ROWS = [  # (row, DATA by section 3, spec DATA, spec frame, spec air time)
        ('LIST/READ/SENS request', len(req_list()), 5, 45, 0.60),
        ('LIST answer unchanged', len(ans_list(b'', UNCHANGED)), 7, 51, 0.64),
        ('LIST answer, 4 switchable, 6 sensors, no names',
         len(ans_list(list_body(0, 0, 0, [(p, 0, 0, 0) for p in range(4)], [(i, i, 1) for i in range(6)]))),
         63, 107, 1.01),      # spec corrected on feature/prp-r72-gpio (was 62/106, Testwache)
        ('LIST answer with 4 names of 8 characters',
         len(ans_list(list_body(0, 0, 0, [(p, 0, 0, 0) for p in range(4)], [(i, i, 1) for i in range(6)],
                                [(p, 'ABCDEFGH') for p in range(4)]))), 103, 147, 1.28),
        ('READ answer, no timer', len(ans_read(0)), 17, 61, 0.71),
        ('READ answer, 2 timers', len(ans_read(2)), 23, 67, 0.75),
        ('SENS answer, 6 sensors', len(ans_sens(6)), 27, 71, 0.77),
        ('SET request, 1 pin', len(req_set([(17, 1, 0)])), 6, 46, 0.61),
        ('SET request, 8 pins', len(req_set([(p, 1, 0) for p in range(8)])), 34, 74, 0.79),
        ('SET answer, 1 pin', len(ans_set(1)), 9, 53, 0.65),
        ('SET answer, 8 pins', len(ans_set(8)), 30, 74, 0.79),
        ('PULSE request', len(req_pulse(17, 500)), 4, 44, 0.59),
        ('PULSE answer', len(ans_pulse()), 5, 49, 0.63),
    ]

    def test_data_of_every_row(self):
        for row, data, spec_data, _f, _t in self.ROWS:
            with self.subTest(row=row):
                self.assertEqual(data, spec_data, 'DATA by the layout of section 3.1 (81|STATUS|SVC_VER|CRC ...)')

    def test_frame_and_air_time_of_every_row(self):
        for row, _data, spec_data, frame, t in self.ROWS:
            with self.subTest(row=row):
                fixed = REQ_FIXED if 'request' in row else ANS_FIXED
                self.assertEqual(spec_data + fixed, frame)
                self.assertAlmostEqual(air(frame), t, delta=0.006)

    def test_largest_list_without_names_and_limits(self):
        body = list_body(0, 0, 0, [(p, 0, 0, 0) for p in range(16)], [(i, i, 1) for i in range(12)])
        self.assertEqual(len(ans_list(body)), 153)
        self.assertLessEqual(153, 200)
        self.assertEqual(7 + 17 + 200, 224, 'PRP frame + answer body + DATA max = info field <= 224 < 256')

    def test_exchanges_and_polling(self):
        switch = air(46) + air(53)
        refresh = air(45) + air(61) + air(45) + air(71)
        self.assertAlmostEqual(switch, 1.3, delta=0.05)
        self.assertAlmostEqual(refresh, 2.7, delta=0.05)
        self.assertAlmostEqual(refresh / 300 * 100, 0.9, delta=0.05)
        self.assertAlmostEqual(refresh / 900 * 100, 0.3, delta=0.05)
        two_digis = 3 * sum(air(f + 2 * DIGI_B) for f in (45, 61, 45, 71))
        self.assertAlmostEqual(two_digis, 9.0, delta=0.4)


# ------------------------------------------------------------------ hub (section 2, T1, T5)
def hub_has_max_digis():
    return 'max_digis' in inspect.signature(PRPDatagramHub.register_service).parameters


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


@unittest.skipUnless(hub_has_max_digis(), 'hub without max_digis (spec section 2) - not built yet')
class Hub(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir)
        self.clock = Clock()
        self.sec = mock.MagicMock()
        self.air = []
        self.calls = []
        self.done = []
        self.op = self._hub('op', OPER, PI, KEY)
        self.pi = self._hub('pi', PI, OPER, KEY)
        self.pi_store.set_key(PI, STRANGER, KEY2)
        self.pi.register_service(1, 'GPIO', self._service, max_digis=2)

    def _hub(self, name, own, peer, key):
        store = UISigStore(os.path.join(self.dir, name + '.json'), clock=self.clock, security=lambda: self.sec)
        store.set_key(own, peer, key)
        if name == 'pi':
            self.pi_store = store
        return PRPDatagramHub(store, lambda *f, _n=name: self.air.append((_n,) + f), lambda port: 100.0,
                              enabled=lambda: True, cfg=lambda: {'mode': 'aggressive'}, clock=self.clock,
                              rng=lambda: 0.0)

    def _service(self, peer, data, info):
        self.calls.append((peer, data, dict(info)))
        return b'\x82\x00'

    def _run(self, rounds=6, step=5.0, rewrite=None):
        for _ in range(rounds):
            for hub in (self.op, self.pi):
                hub.process()
            while self.air:
                src, _port, own, peer, vias, info = self.air.pop(0)
                if rewrite and src == 'op':
                    own, info = rewrite(own, info)
                dst = self.pi if src == 'op' else self.op
                dst.rx(0, {'pid_hex': '0xf0', 'payload': info, 'from_call_str': own, 'to_call_str': peer,
                           'via_calls_str_c_bit': [(c, True) for c in vias], 'axip_add': ('', 0)})
            self.clock.now += step

    def pi_file(self):
        with open(os.path.join(self.dir, 'pi.json'), 'rb') as f:
            return f.read()

    def test_two_digis_reach_the_handler_with_info(self):
        self.op.request(OPER, PI, 0, 1, req_read(), lambda ok, a: self.done.append(ok), vias=('MD4DG1', 'MD4DG2'))
        self._run()
        self.assertEqual(len(self.calls), 1, self.calls)
        peer, data, info = self.calls[0]
        self.assertEqual((peer, data, info.get('digis'), info.get('port_id')), (OPER, req_read(), 2, 0))

    def test_three_digis_dropped_before_the_tag_no_counter(self):
        """ T5: the client may refuse (PATH_TOO_LONG); the hub of the Pi must drop it anyway """
        before = self.pi_file()
        sent = self.op.request(OPER, PI, 0, 1, req_read(), lambda ok, a: self.done.append(ok),
                               vias=('MD4DG1', 'MD4DG2', 'MD4DG3'))
        self._run()
        self.assertEqual(self.calls, [])
        self.assertEqual(self.pi_file(), before, 'no counter written at the Pi')
        if sent:
            self.assertEqual([a for a in self.air if a[0] == 'pi'], [], 'no answer')

    def test_old_two_argument_handler_unchanged(self):
        seen = []
        self.pi.register_service(7, 'OLD', lambda peer, data: seen.append((peer, data)) or b'ok')
        self.op.request(OPER, PI, 0, 7, b'x', lambda ok, a: self.done.append((ok, a)))
        self._run()
        self.assertEqual(seen, [(OPER, b'x')])
        self.assertEqual(self.done, [(True, b'ok')])

    def test_foreign_from_with_another_pairs_tag_never_handled(self):
        """ T1: a frame signed by the pair OPER-PI but sent with FROM = STRANGER (who has another key) """
        def rewrite(own, info):
            return STRANGER, info
        self.op.request(OPER, PI, 0, 1, req_read(), lambda ok, a: self.done.append(ok))
        self._run(rewrite=rewrite)
        self.assertEqual(self.calls, [], 'no handler call, no right of the FROM call used')


# ------------------------------------------------------------------ service (sections 3-6, 9)
class FakeRemote:
    """ the GPIO side of section 9, with a fake board: pins 17, 22 outputs released for switching, 27 an input
        released for reading, 5 not released; sensor 0 on PIN 4 (1-Wire), sensor 1 CPU (PIN 255) """
    REST = {17: 0, 22: 1}

    def __init__(self):
        self.read_pins, self.out_pins, self.set_pins_ = {17, 22, 27}, {17, 22}, {17, 22}
        self.limits = {17: (600, 1000), 22: (0, 0)}           # MAX_ON_S, MAX_PULSE_MS
        self.names = {17: 'Licht', 22: 'Lüfter'}
        self.level = {17: 0, 22: 1, 27: 1, 5: 1}
        self.writes = []
        self.audit = []
        self.conflict = set()
        self.crc_salt = 0

    def layout(self):
        from prp.prp_gpio import proto
        return proto.Layout(mask(self.read_pins), mask(self.out_pins), mask(self.set_pins_),
                            tuple(proto.PinLimit(p, self.limits[p][0], self.limits[p][1], self.REST[p])
                                  for p in sorted(self.set_pins_)),
                            (proto.Sensor(0, 4, 1), proto.Sensor(1, 255, 5)), tuple(sorted(self.names.items())))

    def state(self):
        lv = sum(1 << p for p in self.read_pins if self.level.get(p))
        return lv, mask(self.read_pins), 3, []

    def set_pins(self, entries, call, way):
        out = []
        for pin, value, dur in entries:
            res = CONFLICT if pin in self.conflict else DONE
            if res == DONE:
                self.writes.append((pin, value, dur))
                self.level[pin] = value
            out.append((pin, res, self.level.get(pin, 2)))
        return out

    def pulse(self, pin, ms, call, way):
        self.writes.append((pin, 1 - self.REST[pin], ms))
        return DONE, 1 - self.REST[pin]

    def sensors(self):
        return 12, [(0, 215, False), (1, None, False)]


class Audit:
    """ audit(action, call, **detail) -> True when written; audit.healthy() (spec section 14) """
    def __init__(self):
        self.rows, self.ok = [], True

    def __call__(self, action, call, **detail):
        self.rows.append((action, call, detail))
        return True

    def healthy(self):
        return self.ok


def bind_service(remote, has_right, audit):
    """ the handler by spec section 14: GpioService(backend, has_right, audit).handle(peer, data, info);
        rights named 'gpio_read' / 'gpio_set' """
    if importlib.util.find_spec('prp.prp_gpio') is None:
        return None
    from prp.prp_gpio.server import GpioService
    names = {'gpio_read': 'gpio.read', 'gpio_set': 'gpio.set'}
    return GpioService(lambda: remote, lambda c, n: has_right(c, names.get(n, n)), audit).handle


def module_there():
    return importlib.util.find_spec('prp.prp_gpio') is not None


INFO = {'digis': 0, 'port_id': 0}


@unittest.skipUnless(module_there(), 'prp.prp_gpio not built yet (PRIO 106)')
class Service(unittest.TestCase):
    def setUp(self):
        self.remote = FakeRemote()
        self.rights = {OPER: {'gpio.read', 'gpio.set'}, 'MD5RDO': {'gpio.read'}}
        self.audit = Audit()
        self.h = bind_service(self.remote, lambda c, r: r in self.rights.get(c, set()), self.audit)
        if self.h is None:
            self.skipTest('bind_service: fill in the entry point of the handler')

    def ask(self, data, call=OPER, info=INFO):
        return self.h(call, data, dict(info))

    # -- LIST
    def test_list_full_then_unchanged(self):
        a = parse_list(self.ask(req_list(0)))
        self.assertEqual((a['type'], a['status'], a['ver']), (0x81, OK, 1))
        self.assertTrue(a['body_crc_ok'], 'CRC32 over READ_MASK..end')
        self.assertEqual(a['read'], mask({17, 22, 27}))
        self.assertEqual(a['set'], mask({17, 22}))
        self.assertFalse(a['set'] & ~a['out'] or a['set'] & ~a['read'], 'SET_MASK subset of OUT and READ')
        self.assertEqual(sorted(s[0] for s in a['sets']), [17, 22])
        b = self.ask(req_list(a['crc']))
        self.assertEqual(b[:2], bytes([0x81, UNCHANGED]))
        self.assertEqual(len(b), 7, 'nothing after CRC')

    def test_set_mask_needs_the_right_and_changes_the_crc(self):
        """ T6 """
        a = parse_list(self.ask(req_list(0), call='MD5RDO'))
        self.assertEqual(a['set'], 0)
        self.rights['MD5RDO'].add('gpio.set')
        b = parse_list(self.ask(req_list(0), call='MD5RDO'))
        self.assertEqual(b['set'], mask({17, 22}))
        self.assertNotEqual(a['crc'], b['crc'])

    # -- READ
    def test_read_only_released_bits(self):
        a = parse_read(self.ask(req_read(0)))
        self.assertIn(a['status'], (OK, LAYOUT_CHANGED))
        self.assertEqual(a['status'], LAYOUT_CHANGED, 'CRC 0 is not the current layout')
        self.assertFalse(a['level'] & ~mask({17, 22, 27}), 'pin 5 is never in LEVEL')
        self.assertFalse(a['valid'] & ~mask({17, 22, 27}))
        crc = parse_list(self.ask(req_list(0)))['crc']
        self.assertEqual(parse_read(self.ask(req_read(crc)))['status'], OK)

    # -- SET
    def test_set_reads_back_and_refuses_one_by_one(self):
        a = parse_set(self.ask(req_set([(17, 1, 60), (5, 1, 60), (17, 1, 601), (22, 0, 0)])), 4)
        self.assertEqual(a['status'], OK)
        self.assertEqual([r[:2] for r in a['res']], [(17, DONE), (5, NOT_RELEASED), (17, TOO_LONG), (22, DONE)])
        self.assertEqual(a['res'][0][2], 1, 'the read back level is the confirmation')
        self.assertNotIn(5, [w[0] for w in self.remote.writes])

    def test_dur_zero_only_without_limit(self):
        a = parse_set(self.ask(req_set([(17, 1, 0)])), 1)
        self.assertEqual(a['res'][0][1], TOO_LONG)
        self.assertEqual(self.remote.writes, [])

    def test_value_rest_always_works(self):
        a = parse_set(self.ask(req_set([(17, 0, 0)])), 1)      # REST of 17 is 0, DUR 0 although MAX_ON_S 600
        self.assertEqual(a['res'][0][1], DONE)

    def test_format(self):
        for bad in (b'\x03\x00', req_set([(17, 1, 1)] * 9), req_set([(17, 2, 1)]), b'\x03\x01\x11', b'\x01\x00',
                    b'\x04\x11'):
            with self.subTest(bad=bad):
                ans = self.ask(bad)
                self.assertEqual(ans[1], FORMAT, ans)
                self.assertEqual(len(ans), 2, 'an answer with STATUS >= 0x10 ends after STATUS')
        self.assertEqual(self.remote.writes, [])

    def test_unknown_type_and_extra_bytes(self):
        """ T9 """
        self.assertEqual(self.ask(b'\x09\x00\x00\x00\x00')[:2], bytes([0x89, UNKNOWN_TYPE]))
        self.assertEqual(self.ask(req_list(0) + b'later')[:2], bytes([0x81, OK]))

    # -- PULSE
    def test_pulse_limits(self):
        self.assertEqual(parse_pulse(self.ask(req_pulse(17, 1000)))['result'], DONE)
        self.assertEqual(parse_pulse(self.ask(req_pulse(17, 1001)))['result'], TOO_LONG)
        self.assertEqual(parse_pulse(self.ask(req_pulse(22, 100)))['result'], TOO_LONG, 'MAX_PULSE_MS 0: no PULSE')
        self.assertEqual(parse_pulse(self.ask(req_pulse(5, 100)))['result'], NOT_RELEASED)

    # -- SENS
    def test_sens_no_value(self):
        a = parse_sens(self.ask(req_sens(0)))
        self.assertEqual(dict((i & 0x7F, v) for i, v in a['vals']), {0: 215, 1: -0x8000})

    # -- rights (section 6)
    def test_no_read_right(self):
        for data in (req_list(), req_read(), req_sens(), req_set([(17, 1, 1)]), req_pulse(17, 100)):
            with self.subTest(t=data[0]):
                self.assertEqual(self.ask(data, call='MD6NOB')[1], NO_READ_RIGHT)
        self.assertEqual(self.remote.writes, [])

    def test_no_set_right(self):
        self.assertEqual(self.ask(req_set([(17, 1, 1)]), call='MD5RDO')[1], NO_SET_RIGHT)
        self.assertEqual(self.ask(req_pulse(17, 100), call='MD5RDO')[1], NO_SET_RIGHT)
        self.assertEqual(self.remote.writes, [])

    # -- audit fail closed (T2)
    def test_broken_audit_busy_reading_stays(self):
        self.audit.ok = False
        self.assertEqual(self.ask(req_set([(17, 1, 1)]))[1], BUSY)
        self.assertEqual(self.ask(req_pulse(17, 100))[1], BUSY)
        self.assertEqual(self.remote.writes, [])
        self.assertIn(self.ask(req_read())[1], (OK, LAYOUT_CHANGED))
        self.audit.ok = True
        self.assertEqual(parse_set(self.ask(req_set([(17, 1, 1)])), 1)['res'][0][1], DONE, 'counter-check')

    def test_audit_has_call_and_way(self):
        self.ask(req_set([(17, 1, 1)]))
        rows = [(a, c) for a, c, _d in self.audit.rows]
        self.assertTrue(any(c == OPER for _a, c in rows), self.audit.rows)
        detail = [d for _a, c, d in self.audit.rows if c == OPER][-1]
        self.assertEqual((detail.get('way'), detail.get('pin')), ('ui', 17), detail)

    # -- collisions (T7, through the GPIO side)
    def test_conflict_from_the_gpio_side(self):
        self.remote.conflict = {17}
        self.assertEqual(parse_set(self.ask(req_set([(17, 1, 1)])), 1)['res'][0][1], CONFLICT)

    # -- path and rate
    def test_thirty_per_hour(self):
        answers = [self.ask(req_read()) for _ in range(31)]
        self.assertTrue(all(answers[:30]))
        self.assertFalse(answers[30], 'above 30 per peer and hour: no answer at all')
        self.assertTrue(self.ask(req_read(), call='MD5RDO'), 'per peer')

    # -- fail closed
    def test_error_in_the_gpio_side_never_switches(self):
        self.remote.set_pins = mock.Mock(side_effect=RuntimeError('x'))
        ans = self.ask(req_set([(17, 1, 1)]))
        self.assertTrue(ans[1] == BUSY or (ans[1] == OK and parse_set(ans, 1)['res'][0][1] == HW_ERROR), ans)


@unittest.skipUnless(module_there(), 'prp.prp_gpio not built yet (PRIO 106)')
class Rights(unittest.TestCase):
    def test_gpio_read_and_set_explicit_and_login(self):
        from core.rights import registry
        reg = registry.default_registry() if hasattr(registry, 'default_registry') else None
        if reg is None:
            self.skipTest('registry accessor unknown')
        for name in ('gpio.read', 'gpio.set'):
            with self.subTest(right=name):
                r = reg.get(name)
                self.assertTrue(r.explicit_only)
                self.assertTrue(r.needs_login)


@unittest.skipUnless(module_there(), 'prp.prp_gpio not built yet (PRIO 106)')
class Client(unittest.TestCase):
    """ section 7 / 14: GpioClient(hub, own, peer, port_id, vias), show_name (T4) """

    def test_names_cleaned_and_cut(self):
        """ T4: ESC, CR, U+202E visibly replaced and cut to 12; plain names and umlauts unchanged """
        from prp.prp_gpio.client import show_name
        for raw in ('A\x1b[2JB', 'Licht\rAUS', '\u202eLicht', 'X' * 20):
            with self.subTest(raw=raw):
                shown = show_name(raw)
                self.assertLessEqual(len(shown), 12)
                self.assertFalse(any(ord(c) < 32 or c == '\x7f' or c == '\u202e' for c in shown), repr(shown))
        for plain in ('Licht', 'Lüfter', 'Tür-Öffner'):
            with self.subTest(plain=plain):
                self.assertEqual(show_name(plain), plain[:12])

    def test_more_than_two_vias_nothing_sent(self):
        from prp.prp_gpio import client as cl
        hub = mock.MagicMock()
        hub.busy.return_value = False
        c = cl.GpioClient(hub, OPER, PI, 0, vias=('MD4DG1', 'MD4DG2', 'MD4DG3'))
        for act in (c.refresh, lambda: c.set_pin(17, 1, 60), lambda: c.pulse(17, 500)):
            try:
                act()
            except Exception:       # noqa: a refusal by exception is fine, sending is not
                pass
        hub.request.assert_not_called()
        self.assertEqual(c.rows().get('error'), cl.E_PATH)
        self.assertEqual(cl.E_PATH, 'path_too_long')

    def test_two_vias_sent(self):
        from prp.prp_gpio import client as cl
        hub = mock.MagicMock()
        hub.busy.return_value = False
        c = cl.GpioClient(hub, OPER, PI, 0, vias=('MD4DG1', 'MD4DG2'))
        c.refresh()
        self.assertTrue(hub.request.called, 'counter-check: 2 vias go out')


@unittest.skipUnless(module_there() and hub_has_max_digis(), 'prp.prp_gpio not built yet (PRIO 106)')
class Mixed(Hub):
    """ T9 over two real hubs: the real GpioClient at the operator, the real GpioService (fake GPIO side) or an
        old Pi without service 1 """
    test_two_digis_reach_the_handler_with_info = test_three_digis_dropped_before_the_tag_no_counter = None
    test_old_two_argument_handler_unchanged = test_foreign_from_with_another_pairs_tag_never_handled = None

    def setUp(self):
        super().setUp()
        self.pi.unregister_service(1)
        self.remote = FakeRemote()
        self.audit = Audit()
        self.handler = bind_service(self.remote, lambda c, r: c == OPER, self.audit)

    def client(self):
        from prp.prp_gpio import client as cl
        return cl, cl.GpioClient(self.op, OPER, PI, 0, clock=self.clock)

    def test_old_pi_no_answer_nothing_switched(self):
        cl, c = self.client()
        c.set_pin(17, 1, 60)
        self._run(rounds=20, step=10.0)
        self.assertEqual(c.rows().get('error'), cl.E_NO_ANSWER, c.rows())
        self.assertEqual(self.remote.writes, [])

    def test_new_pi_refresh_and_switch(self):
        """ counter-check: with service 1 the same client gets the layout and switches with confirmation """
        self.pi.register_service(1, 'GPIO', self.handler, max_digis=2)
        cl, c = self.client()
        c.refresh()
        self._run(rounds=20, step=10.0)
        c.set_pin(17, 1, 60)
        self._run(rounds=20, step=10.0)
        self.assertIn((17, 1, 60), self.remote.writes, c.rows())
        self.assertFalse(c.rows().get('error'), c.rows())


@unittest.skipUnless(importlib.util.find_spec('cli.cli_commands.cli_cmd_gpio') is not None, 'CLI GPIO not built yet')
class Cli(unittest.TestCase):
    """ T8, section 10: GPIO only with the SYS login, rights gpio_read / gpio_set, same GPIO side """

    def setUp(self):
        self.remote = FakeRemote()
        self.rights = set()
        self.audit = Audit()
        for target, value in (('prp.prp_gpio.backend.get_backend', lambda *a, **k: self.remote),
                              ('prp.prp_gpio.wiring.make_audit', lambda way: self.audit),
                              ('prp.prp_gpio.wiring.switch_on', lambda: True),
                              ('prp.prp_gpio.wiring.gpio_enabled', lambda: True)):
            p = mock.patch(target, value)
            p.start()
            self.addCleanup(p.stop)

    def run_gpio(self, args, sysop):
        from cli_fake import make_cli
        from cli.cli_commands.cli_cmd_gpio import CliCmdGpio
        c, sent = make_cli('NODE', sysop=sysop, call=OPER)
        c.rights_manager.is_cli_right.side_effect = lambda call, right, *a, **k: right in self.rights
        mod = next((v for v in vars(c).values() if isinstance(v, CliCmdGpio)), None)
        if mod is None:
            self.skipTest('CliCmdGpio not found on the CLI object')
        c.set_parameter([a.encode() for a in args.split()])
        out = mod.cmd_gpio()
        return (out.decode('utf-8', 'replace') if isinstance(out, bytes) else str(out or '')) + \
            b''.join(sent).decode('utf-8', 'replace')

    def test_without_sys_login_nothing(self):
        self.rights = {'gpio_read', 'gpio_set'}
        for args in ('', '17', 'SET 17 1 60', 'PULSE 17 500', 'SENS'):
            with self.subTest(args=args):
                out = self.run_gpio(args, sysop=False)
                self.assertNotIn('Licht', out, 'nothing read without SYS')
        self.assertEqual(self.remote.writes, [])
        self.assertIn('SYS', self.run_gpio('SET 17 1 60', sysop=False))

    def test_sys_without_rights_nothing(self):
        for args in ('', 'SET 17 1 60'):
            with self.subTest(args=args):
                self.assertNotIn('Licht', self.run_gpio(args, sysop=True))
        self.assertEqual(self.remote.writes, [])

    def test_read_right_only_reads(self):
        self.rights = {'gpio_read'}
        self.assertIn('17', self.run_gpio('', sysop=True))
        self.run_gpio('SET 17 1 60', sysop=True)
        self.assertEqual(self.remote.writes, [])

    def test_both_rights_switch(self):
        """ counter-check """
        self.rights = {'gpio_read', 'gpio_set'}
        out = self.run_gpio('SET 17 1 60', sysop=True)
        self.assertIn((17, 1, 60), self.remote.writes, out)
        self.assertTrue(any(c == OPER and d.get('way') == 'cli' for _a, c, d in self.audit.rows), self.audit.rows)

    def test_broken_audit_cli_never_switches(self):
        self.rights = {'gpio_read', 'gpio_set'}
        self.audit.ok = False
        self.run_gpio('SET 17 1 60', sysop=True)
        self.run_gpio('PULSE 17 500', sysop=True)
        self.assertEqual(self.remote.writes, [])

    def test_limits_as_over_ui(self):
        self.rights = {'gpio_read', 'gpio_set'}
        self.run_gpio('SET 17 1 601', sysop=True)
        self.run_gpio('SET 5 1 10', sysop=True)
        self.assertEqual(self.remote.writes, [])


if __name__ == '__main__':
    unittest.main()
