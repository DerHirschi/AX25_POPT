"""
PRIO 76 U3: PRP datagram over one UI frame (OPT 40). Tk-free.

Info field of the UI frame (PID F0) = one PRP frame, never compressed (small, readable for every monitor):
    8D 81 | OPT 40 (6 bit, flag1 = answer) | LEN (2, LE, escaped length) | BODY (escaped) | CRC16 (2)
BODY = VER (1) | SERVICE (1) | REQ_ID (1) | COUNTER (4, BE) | [REQ_COUNTER (4, BE), answers only] | DATA | TAG (6)
The tag (prp/prp_ui/ui_sig.py) covers from/to, service, request id, counter, request counter and data.
"""
from fnc.crc_fnc import crc16_ccitt
from prp.prp_const import PRP_FLAG, PRP_FESC, PRP_FEND, PRP_FESC_TFESC, PRP_FESC_TFEND
from prp.prp_dec_fnc import pack_6bit_int_and_bool, unpack_6bit_int_and_bool
from prp.prp_ui.ui_sig import TAG_LEN

PRP_OPT_UI_DGRAM = 40
UI_DGRAM_VER     = 1
DATA_MAX         = 200          # payload bytes per datagram (one UI frame, PacLen 256 with header and escaping)
_FIXED           = 1 + 1 + 1 + 4             # VER SERVICE REQ_ID COUNTER


class Datagram:
    __slots__ = ('answer', 'service', 'req_id', 'counter', 'req_counter', 'data', 'tag')

    def __init__(self, service, req_id, counter, data=b'', tag=b'', answer=False, req_counter=None):
        self.answer = bool(answer)
        self.service = int(service) & 0xFF
        self.req_id = int(req_id) & 0xFF
        self.counter = int(counter)
        self.req_counter = None if req_counter is None else int(req_counter)
        self.data = bytes(data or b'')
        self.tag = bytes(tag or b'')

    def __repr__(self):
        kind = 'answer' if self.answer else 'request'
        return f'<Datagram {kind} svc={self.service} id={self.req_id} ctr={self.counter} len={len(self.data)}>'


def encode(dg: Datagram) -> bytes:
    if len(dg.data) > DATA_MAX:
        raise ValueError(f'datagram data too long ({len(dg.data)} > {DATA_MAX})')
    if len(dg.tag) != TAG_LEN:
        raise ValueError('tag missing')
    if dg.answer and dg.req_counter is None:
        raise ValueError('answer without request counter')
    body = bytearray((UI_DGRAM_VER, dg.service, dg.req_id))
    body += (dg.counter & 0xFFFFFFFF).to_bytes(4, 'big')
    if dg.answer:
        body += (dg.req_counter & 0xFFFFFFFF).to_bytes(4, 'big')
    body += dg.data + dg.tag
    body = bytes(body).replace(PRP_FESC, PRP_FESC_TFESC).replace(PRP_FEND, PRP_FESC_TFEND)
    out = bytearray(pack_6bit_int_and_bool(PRP_OPT_UI_DGRAM, flag1=dg.answer, flag2=False))
    out += len(body).to_bytes(2, 'little') + body
    return bytes(PRP_FLAG + out + crc16_ccitt(bytes(out)))


def est_len(data_len: int, answer: bool) -> int:
    """ info length of a datagram before it is signed (air time estimate): frame 7 + body, ~1 % escaping """
    body = _FIXED + (4 if answer else 0) + int(data_len) + TAG_LEN
    return 2 + 3 + body + body // 100 + 2


def _unescape(data: bytes) -> bytes:
    out = bytearray()
    i = 0
    while i < len(data):
        b = data[i:i + 1]
        if b == PRP_FESC:
            pair = data[i:i + 2]
            if pair == PRP_FESC_TFEND:
                out += PRP_FEND
            elif pair == PRP_FESC_TFESC:
                out += PRP_FESC
            else:
                raise ValueError('bad escape')
            i += 2
            continue
        if b == PRP_FEND:
            raise ValueError('unescaped flag byte')
        out += b
        i += 1
    return bytes(out)


def is_ui_dgram(info) -> bool:
    """ cheap test in the port thread: PRP flag and OPT 40 at the start of the info field """
    info = bytes(info or b'')
    if len(info) < 3 or info[:2] != PRP_FLAG:
        return False
    return unpack_6bit_int_and_bool(info[2:3])[0] == PRP_OPT_UI_DGRAM


def decode(info) -> Datagram:
    """ info field -> Datagram; ValueError for anything that is not a complete, valid OPT 40 frame """
    info = bytes(info or b'')
    if not is_ui_dgram(info) or len(info) < 2 + 3 + 2:
        raise ValueError('no PRP UI datagram')
    _opt, answer, compressed = unpack_6bit_int_and_bool(info[2:3])
    if compressed:
        raise ValueError('compressed datagram')
    length = int.from_bytes(info[3:5], 'little')
    if len(info) != 2 + 3 + length + 2:
        raise ValueError('length')
    if crc16_ccitt(info[2:5 + length]) != info[5 + length:]:
        raise ValueError('crc')
    body = _unescape(info[5:5 + length])
    need = _FIXED + (4 if answer else 0) + TAG_LEN
    if len(body) < need or body[0] != UI_DGRAM_VER:
        raise ValueError('version or length')
    pos = 3
    counter = int.from_bytes(body[pos:pos + 4], 'big')
    pos += 4
    req_counter = None
    if answer:
        req_counter = int.from_bytes(body[pos:pos + 4], 'big')
        pos += 4
    data, tag = body[pos:-TAG_LEN], body[-TAG_LEN:]
    if len(data) > DATA_MAX:
        raise ValueError('data too long')
    return Datagram(body[1], body[2], counter, data, tag, answer, req_counter)
