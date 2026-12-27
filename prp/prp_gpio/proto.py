"""
PRP_GPIO.md section 3/4: the messages of service 1 as bytes. Pure functions, no I/O, Tk-free.

All numbers big endian. A pin mask is 4 bytes, bit n = BCM n; only BCM 0-27 are used, bits 28-31 are sent as 0
and ignored when read. DATA[0] is the type (requests 0x01-0x05, answers type | 0x80), an answer has STATUS as
DATA[1]; an answer with STATUS >= 0x10 ends there. Bytes after the known fields are ignored (section 8).

    decode_request(data) -> (type, fields)     raises FormatError / UnknownType (the server answers them)
    decode_answer(data, want) -> Answer        raises FormatError (the client shows "refused")
    req_*(...) / ans_*(...) -> bytes
"""
import struct
import zlib
from typing import NamedTuple, Optional, Tuple

SERVICE_ID = 1
SERVICE_NAME = 'GPIO'
SVC_VER = 1
MAX_DIGIS = 2           # A22: UI transport only (the CLI over a connection has no such limit)
DATA_MAX = 200          # appendix B DATA

T_LIST, T_READ, T_SET, T_PULSE, T_SENS = 0x01, 0x02, 0x03, 0x04, 0x05
TYPES = (T_LIST, T_READ, T_SET, T_PULSE, T_SENS)
TYPE_NAMES = {T_LIST: 'LIST', T_READ: 'READ', T_SET: 'SET', T_PULSE: 'PULSE', T_SENS: 'SENS'}
ANSWER = 0x80

ST_OK, ST_UNCHANGED, ST_LAYOUT_CHANGED = 0x00, 0x01, 0x02
ST_FORMAT, ST_UNKNOWN_TYPE, ST_NO_READ_RIGHT, ST_NO_DEVICE, ST_BUSY, ST_NO_SET_RIGHT = \
    0x10, 0x11, 0x12, 0x13, 0x14, 0x15
ST_ERROR_MIN = 0x10
STATUS_NAMES = {ST_OK: 'OK', ST_UNCHANGED: 'UNCHANGED', ST_LAYOUT_CHANGED: 'LAYOUT_CHANGED',
                ST_FORMAT: 'FORMAT', ST_UNKNOWN_TYPE: 'UNKNOWN_TYPE', ST_NO_READ_RIGHT: 'NO_READ_RIGHT',
                ST_NO_DEVICE: 'NO_DEVICE', ST_BUSY: 'BUSY', ST_NO_SET_RIGHT: 'NO_SET_RIGHT'}

R_DONE, R_NOT_RELEASED, R_TOO_LONG, R_CONFLICT, R_HW_ERROR = 0x00, 0x01, 0x02, 0x03, 0x04
RESULT_NAMES = {R_DONE: 'DONE', R_NOT_RELEASED: 'NOT_RELEASED', R_TOO_LONG: 'TOO_LONG', R_CONFLICT: 'CONFLICT',
                R_HW_ERROR: 'HW_ERROR'}

PIN_COUNT = 28                      # BCM 0-27 of the 40-pin header
PIN_MASK_USED = (1 << PIN_COUNT) - 1
SET_MAX = 8                         # entries of one SET
NSET_MAX = 16                       # switchable pins in LIST
NSENS_MAX = 12                      # sensors in LIST
NHELD_MAX = 16
NAME_MAX = 8                        # bytes of a pin name in LIST (PLAN-WIZARD>PRP-2)
LEVEL_UNKNOWN = 2
U16_MAX = 0xFFFF                    # AGE_S / LEFT_S: "more"
VALUE_NONE = -0x8000                # SENS: no value (sent as 0x8000)
STALE_BIT = 0x80                    # SENS: bit 7 of IDX - last good value, the last read failed or is old
IDX_MAX = 0x7F
PIN_NONE = 255                      # a sensor value without a pin (CPU temperature)

KINDS = {1: ('1-Wire', 'temp'), 2: ('BME280', 'temp'), 3: ('BME280', 'hum'), 4: ('BME280', 'press'),
         5: ('CPU', 'temp')}
KIND_SCALE = 10                     # every kind of version 1: value / 10 in its metric unit


class FormatError(ValueError):
    pass


class UnknownType(ValueError):
    pass


class PinLimit(NamedTuple):
    pin: int
    max_on_s: int        # 0 = no limit
    max_pulse_ms: int    # 0 = no PULSE
    rest: int            # 0/1


class Sensor(NamedTuple):
    idx: int
    pin: int
    kind: int


class Layout(NamedTuple):
    read_mask: int
    out_mask: int
    set_mask: int
    limits: tuple = ()      # PinLimit of the switchable pins, pin order
    sensors: tuple = ()     # Sensor
    names: tuple = ()       # (pin, name)


class Answer(NamedTuple):
    type: int
    status: int
    fields: dict


# ---------------------------------------------------------------------------------------------------- helpers
def _u8(v) -> int:
    v = int(v)
    if not 0 <= v <= 0xFF:
        raise FormatError(f'byte out of range: {v}')
    return v


def _u16(v) -> int:
    return max(0, min(U16_MAX, int(v)))


def mask_of(pins) -> int:
    m = 0
    for p in pins:
        p = int(p)
        if 0 <= p < PIN_COUNT:
            m |= 1 << p
    return m


def pins_of(mask) -> list:
    return [p for p in range(PIN_COUNT) if int(mask) >> p & 1]


def _mask(raw: bytes, at: int) -> int:
    return struct.unpack_from('>I', raw, at)[0] & PIN_MASK_USED


def _need(data: bytes, n: int):
    if len(data) < n:
        raise FormatError(f'{len(data)} bytes, {n} needed')


def name_ok(name) -> bool:
    """ a pin name the Pi may send: printable, no control or bidi characters, 1..NAME_MAX bytes UTF-8 """
    if not isinstance(name, str) or not name:
        return False
    if len(name.encode('utf-8')) > NAME_MAX:
        return False
    for ch in name:
        o = ord(ch)
        if o < 0x20 or 0x7F <= o <= 0x9F or 0x200E <= o <= 0x200F or 0x202A <= o <= 0x202E \
                or 0x2066 <= o <= 0x2069:
            return False
    return name.isprintable()


# ---------------------------------------------------------------------------------------------------- layout
def layout_body(layout: Layout, room: int = DATA_MAX - 7) -> bytes:
    """ the LIST bytes from READ_MASK to the end; names in pin order while they fit in room (the rest is left
    out, the client then shows "BCM n"). Names that are not name_ok() are never sent (fail closed). """
    limits = tuple(layout.limits)[:NSET_MAX]
    sensors = tuple(layout.sensors)[:NSENS_MAX]
    out = bytearray(struct.pack('>III', layout.read_mask & PIN_MASK_USED, layout.out_mask & PIN_MASK_USED,
                                layout.set_mask & PIN_MASK_USED))
    out.append(len(limits))
    for lim in limits:
        out += struct.pack('>BHHB', _u8(lim.pin), _u16(lim.max_on_s), _u16(lim.max_pulse_ms), 1 if lim.rest else 0)
    out.append(len(sensors))
    for sen in sensors:
        out += bytes((_u8(sen.idx) & IDX_MAX, _u8(sen.pin), _u8(sen.kind)))
    for pin, name in sorted(layout.names, key=lambda n: int(n[0])):
        if not name_ok(name):
            continue
        raw = name.encode('utf-8')
        if len(out) + 2 + len(raw) > room:
            break
        out += bytes((_u8(pin), len(raw))) + raw
    return bytes(out)


def layout_crc(body: bytes) -> int:
    return zlib.crc32(bytes(body)) & 0xFFFFFFFF


def decode_layout(body: bytes) -> Layout:
    _need(body, 14)
    read_mask, out_mask, set_mask = _mask(body, 0), _mask(body, 4), _mask(body, 8)
    at, nset = 13, body[12]
    _need(body, at + 6 * nset + 1)
    limits = []
    for _ in range(nset):
        pin, on_s, pulse_ms, rest = struct.unpack_from('>BHHB', body, at)
        limits.append(PinLimit(pin, on_s, pulse_ms, 1 if rest else 0))
        at += 6
    nsens = body[at]
    at += 1
    _need(body, at + 3 * nsens)
    sensors = []
    for _ in range(nsens):
        sensors.append(Sensor(body[at] & IDX_MAX, body[at + 1], body[at + 2]))
        at += 3
    names = []
    while at + 2 <= len(body):
        pin, ln = body[at], body[at + 1]
        raw = body[at + 2:at + 2 + ln]
        if len(raw) < ln:
            break
        names.append((pin, raw.decode('utf-8', 'replace')))
        at += 2 + ln
    return Layout(read_mask, out_mask, set_mask, tuple(limits), tuple(sensors), tuple(names))


# ---------------------------------------------------------------------------------------------------- requests
def req_list(crc: int = 0) -> bytes:
    return struct.pack('>BI', T_LIST, int(crc) & 0xFFFFFFFF)


def req_read(crc: int = 0) -> bytes:
    return struct.pack('>BI', T_READ, int(crc) & 0xFFFFFFFF)


def req_sens(crc: int = 0) -> bytes:
    return struct.pack('>BI', T_SENS, int(crc) & 0xFFFFFFFF)


def req_set(entries) -> bytes:
    """ entries: [(pin, value 0/1, dur_s)], 1..SET_MAX """
    entries = list(entries)
    if not 1 <= len(entries) <= SET_MAX:
        raise FormatError(f'SET: 1..{SET_MAX} entries')
    out = bytearray((T_SET, len(entries)))
    for pin, value, dur in entries:
        if value not in (0, 1, True, False):
            raise FormatError('SET: value 0/1')
        out += struct.pack('>BBH', _u8(pin), 1 if value else 0, _u16(dur))
    return bytes(out)


def req_pulse(pin: int, ms: int) -> bytes:
    if not 0 < int(ms) <= U16_MAX:
        raise FormatError('PULSE: ms 1..65535')
    return struct.pack('>BBH', T_PULSE, _u8(pin), int(ms))


def decode_request(data: bytes) -> Tuple[int, dict]:
    data = bytes(data or b'')
    if not data:
        raise FormatError('empty')
    typ = data[0]
    if typ not in TYPES:
        raise UnknownType(f'type 0x{typ:02x}')
    if typ in (T_LIST, T_READ, T_SENS):
        _need(data, 5)
        return typ, {'crc': struct.unpack_from('>I', data, 1)[0]}
    if typ == T_PULSE:
        _need(data, 4)
        pin, ms = struct.unpack_from('>BH', data, 1)
        if ms == 0:
            raise FormatError('PULSE: ms 0')
        return typ, {'pin': pin, 'ms': ms}
    _need(data, 2)
    n = data[1]
    if not 1 <= n <= SET_MAX:
        raise FormatError(f'SET: {n} entries')
    _need(data, 2 + 4 * n)
    entries = []
    for k in range(n):
        pin, value, dur = struct.unpack_from('>BBH', data, 2 + 4 * k)
        if value > 1:
            raise FormatError('SET: value > 1')
        entries.append((pin, value, dur))
    return typ, {'entries': entries}


# ---------------------------------------------------------------------------------------------------- answers
def ans_error(typ: int, status: int) -> bytes:
    """ an answer that ends after STATUS (STATUS >= 0x10); typ is the request's type byte as received """
    return bytes(((int(typ) & 0x7F) | ANSWER, _u8(status)))


def ans_list(status: int, crc: int, body: Optional[bytes] = None) -> bytes:
    out = struct.pack('>BBBI', T_LIST | ANSWER, _u8(status), SVC_VER, int(crc) & 0xFFFFFFFF)
    return out + (bytes(body) if body is not None and status == ST_OK else b'')


def ans_read(status: int, crc: int, level: int, valid: int, age_s: int, held=()) -> bytes:
    held = list(held)[:NHELD_MAX]
    out = bytearray(struct.pack('>BBIIIH', T_READ | ANSWER, _u8(status), int(crc) & 0xFFFFFFFF,
                                level & PIN_MASK_USED, valid & PIN_MASK_USED, _u16(age_s)))
    out.append(len(held))
    for pin, left in held:
        out += struct.pack('>BH', _u8(pin), _u16(left))
    return bytes(out)


def ans_set(status: int, results, level: int) -> bytes:
    out = bytearray((T_SET | ANSWER, _u8(status)))
    for pin, result, lvl in results:
        out += bytes((_u8(pin), _u8(result), _lvl(lvl)))
    return bytes(out) + struct.pack('>I', level & PIN_MASK_USED)


def ans_pulse(status: int, pin: int, result: int, level) -> bytes:
    return bytes((T_PULSE | ANSWER, _u8(status), _u8(pin), _u8(result), _lvl(level)))


def ans_sens(status: int, crc: int, age_s: int, values) -> bytes:
    """ values: [(idx, value or None, stale)] """
    values = list(values)[:NSENS_MAX]
    out = bytearray(struct.pack('>BBIH', T_SENS | ANSWER, _u8(status), int(crc) & 0xFFFFFFFF, _u16(age_s)))
    out.append(len(values))
    for idx, value, stale in values:
        raw = VALUE_NONE if value is None else max(-0x7FFF, min(0x7FFF, int(value)))
        out += struct.pack('>Bh', (_u8(idx) & IDX_MAX) | (STALE_BIT if stale else 0), raw)
    return bytes(out)


def _lvl(level) -> int:
    if level is None:
        return LEVEL_UNKNOWN
    return 1 if level is True or level == 1 else 0 if level is False or level == 0 else LEVEL_UNKNOWN


def decode_answer(data: bytes, want: int, n_set: int = 0) -> Answer:
    """ the answer to a request of type want (for SET: n_set = the entries sent; the answer has no count).
    FormatError for a wrong type or too few bytes. Unknown STATUS
    values >= 0x10 come back as they are (the client shows "refused (code n)"). """
    data = bytes(data or b'')
    _need(data, 2)
    typ, status = data[0], data[1]
    if typ != (int(want) | ANSWER):
        raise FormatError(f'answer type 0x{typ:02x} to 0x{int(want):02x}')
    if status >= ST_ERROR_MIN:
        return Answer(want, status, {})
    f = {}
    if want == T_LIST:
        _need(data, 7)
        f['svc_ver'], f['crc'] = data[2], struct.unpack_from('>I', data, 3)[0]
        f['layout'] = decode_layout(data[7:]) if status == ST_OK else None
        if f['layout'] is not None:
            f['body_crc'] = layout_crc(data[7:])
    elif want == T_READ:
        _need(data, 17)
        f['crc'] = struct.unpack_from('>I', data, 2)[0]
        f['level'], f['valid'] = _mask(data, 6), _mask(data, 10)
        f['age_s'] = struct.unpack_from('>H', data, 14)[0]
        n, at = data[16], 17
        _need(data, at + 3 * n)
        f['held'] = [struct.unpack_from('>BH', data, at + 3 * k) for k in range(n)]
    elif want == T_SET:
        n = int(n_set)
        _need(data, 6 + 3 * n)
        f['results'] = [(data[2 + 3 * k], data[3 + 3 * k], data[4 + 3 * k]) for k in range(n)]
        f['level'] = _mask(data, 2 + 3 * n)
    elif want == T_PULSE:
        _need(data, 5)
        f['pin'], f['result'], f['level'] = data[2], data[3], data[4]
    elif want == T_SENS:
        _need(data, 9)
        f['crc'] = struct.unpack_from('>I', data, 2)[0]
        f['age_s'] = struct.unpack_from('>H', data, 6)[0]
        n, at = data[8], 9
        _need(data, at + 3 * n)
        vals = []
        for k in range(n):
            idx, raw = struct.unpack_from('>Bh', data, at + 3 * k)
            vals.append((idx & IDX_MAX, None if raw == VALUE_NONE else raw, bool(idx & STALE_BIT)))
        f['values'] = vals
    else:
        raise FormatError(f'type 0x{int(want):02x}')
    return Answer(want, status, f)
