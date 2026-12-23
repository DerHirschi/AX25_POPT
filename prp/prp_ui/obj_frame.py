"""
PRIO 76, spec appendix C.3: frames of PRP objects over UI (OPT 41 PIECE, OPT 42 OCTL). Tk-free, no state.

Info field of the UI frame (PID F0) = one PRP frame, never compressed (compression is per object, C.6):
    8D 81 | OPT (6 bit, flag1) | LEN (2, LE, escaped length) | BODY (escaped) | CRC16 (2)
PIECE body: OID4 (4) | INDEX (2, BE) | ROUND (1) | FLAGS (1) | DATA (1..PSIZE_MAX)            never signed
OCTL body:  VER (1) | TYPE (1) | OID (8) | COUNTER (4, BE) | FIELDS | TAG (6, directed only)
The destination decides directed (tag) or broadcast (to PRPDAT: COUNTER 0, no tag); the caller says which.
Decoding checks the structure only; limits of the settings (obj_max, ...) are the receiver's (obj_recv.py).
Every malformed frame: ValueError.
"""
import hashlib
import struct

from fnc.crc_fnc import crc16_ccitt
from prp.prp_const import PRP_FLAG, PRP_FESC, PRP_FEND, PRP_FESC_TFESC, PRP_FESC_TFEND
from prp.prp_dec_fnc import pack_6bit_int_and_bool, unpack_6bit_int_and_bool
from prp.prp_ui.frame import _unescape
from prp.prp_ui.ui_sig import TAG_LEN

OPT_PIECE = 41
OPT_OCTL  = 42
OCTL_VER  = 1
BC_CALL   = 'PRPDAT'            # broadcast destination (SSID 0 only)

T_ANN, T_QRY, T_GAPS, T_DONE, T_CANCEL = 1, 2, 3, 4, 5
TYPE_NAMES = {T_ANN: 'ANN', T_QRY: 'QRY', T_GAPS: 'GAPS', T_DONE: 'DONE', T_CANCEL: 'CANCEL'}

PSIZE_MIN, PSIZE_MAX = 32, 200
BLOCK_PIECES = 32
BL_ENTRY     = 8                # bytes per block in BLIST
INLINE_NB    = 8                # BLIST inline in ANN up to this many blocks (C.3.2)
INDEX_SPACE  = 65536            # L + N must fit (INDEX is 2 byte)
L_MAX        = 255              # ANN field L is 1 byte (C.3): BLIST pieces of one object
GAPS_MAX     = 40               # ranges per GAPS frame
NAME_MAX     = 64
FLAG_LAST    = 0x01             # PIECE: last piece of this round's burst list
HAVE_NONE, HAVE_SOME, HAVE_ALL = 0, 1, 2
DONE_OK, DONE_GIVEN_UP, DONE_REFUSED = 0, 1, 2
COMP_NONE, COMP_LZHUF = 0, 1
KIND_FILE, KIND_ANSWER = 1, 2

_PIECE_HEAD = 8
_OCTL_HEAD  = 1 + 1 + 8 + 4
_ANN_FIXED  = 4 + 1 + 4 + 1 + 32 + 32 + 1          # SIZE PSIZE ORIG COMP HASH BLHASH L
_ANN_TAIL   = 4 + 1                                 # MTIME KIND (NAME follows)


# ---------------------------------------------------------------------- sizes
def n_pieces(size: int, psize: int) -> int:
    return -(-int(size) // int(psize)) if size else 0


def n_blocks(n: int) -> int:
    return -(-int(n) // BLOCK_PIECES)


def n_list_pieces(nb: int, psize: int) -> int:
    """ L of C.3.2: 0 when BLIST is inline (NB <= 8) """
    if nb <= INLINE_NB:
        return 0
    return -(-(nb * BL_ENTRY) // int(psize))


def block_hash(data: bytes) -> bytes:
    return hashlib.sha256(bytes(data)).digest()[:BL_ENTRY]


def make_blist(obj: bytes, psize: int) -> bytes:
    step = BLOCK_PIECES * int(psize)
    return b''.join(block_hash(obj[i:i + step]) for i in range(0, len(obj), step))


def sha256(data: bytes) -> bytes:
    return hashlib.sha256(bytes(data)).digest()


# ---------------------------------------------------------------------- PRP frame shell
def _wrap(opt: int, body: bytes, flag1=False) -> bytes:
    body = bytes(body).replace(PRP_FESC, PRP_FESC_TFESC).replace(PRP_FEND, PRP_FESC_TFEND)
    out = bytearray(pack_6bit_int_and_bool(opt, flag1=bool(flag1), flag2=False))
    out += len(body).to_bytes(2, 'little') + body
    return bytes(PRP_FLAG + out + crc16_ccitt(bytes(out)))


def frame_opt(info) -> int:
    """ OPT of a PRP frame at the start of an info field, or -1 (cheap, port thread) """
    info = bytes(info or b'')
    if len(info) < 3 or info[:2] != PRP_FLAG:
        return -1
    return unpack_6bit_int_and_bool(info[2:3])[0]


def is_obj_frame(info) -> bool:
    return frame_opt(info) in (OPT_PIECE, OPT_OCTL)


def _unwrap(info, want_opt) -> tuple:
    """ -> (flag1, body) of a valid frame with OPT want_opt """
    info = bytes(info or b'')
    if frame_opt(info) != want_opt or len(info) < 2 + 3 + 2:
        raise ValueError('not this OPT')
    _opt, flag1, compressed = unpack_6bit_int_and_bool(info[2:3])
    if compressed:
        raise ValueError('compressed frame')
    length = int.from_bytes(info[3:5], 'little')
    if len(info) != 2 + 3 + length + 2:
        raise ValueError('length')
    if crc16_ccitt(info[2:5 + length]) != info[5 + length:]:
        raise ValueError('crc')
    return flag1, _unescape(info[5:5 + length])


# ---------------------------------------------------------------------- PIECE
class Piece:
    __slots__ = ('oid4', 'index', 'round', 'flags', 'data')

    def __init__(self, oid4, index, rnd, flags, data):
        self.oid4, self.index, self.round, self.flags, self.data = bytes(oid4), int(index), int(rnd), \
            int(flags), bytes(data)

    @property
    def last(self) -> bool:
        return bool(self.flags & FLAG_LAST)


def encode_piece(p: Piece) -> bytes:
    if len(p.oid4) != 4 or not 0 <= p.index < INDEX_SPACE or not 0 <= p.round <= 255:
        raise ValueError('piece header')
    if not 1 <= len(p.data) <= PSIZE_MAX or p.flags & ~FLAG_LAST:
        raise ValueError('piece data or flags')
    return _wrap(OPT_PIECE, p.oid4 + struct.pack('>HBB', p.index, p.round, p.flags) + p.data)


def decode_piece(info) -> Piece:
    _f1, body = _unwrap(info, OPT_PIECE)
    if len(body) < _PIECE_HEAD + 1 or len(body) > _PIECE_HEAD + PSIZE_MAX:
        raise ValueError('piece length')
    index, rnd, flags = struct.unpack('>HBB', body[4:8])
    if flags & ~FLAG_LAST:
        raise ValueError('unknown piece flag')
    return Piece(body[:4], index, rnd, flags, body[8:])


# ---------------------------------------------------------------------- OCTL
class Ann:
    __slots__ = ('size', 'psize', 'orig', 'comp', 'hash', 'blhash', 'l', 'blist', 'mtime', 'kind', 'name')

    def __init__(self, size, psize, orig, comp, hash_, blhash, l, blist, mtime, kind, name):
        self.size, self.psize, self.orig, self.comp = int(size), int(psize), int(orig), int(comp)
        self.hash, self.blhash, self.l = bytes(hash_), bytes(blhash), int(l)
        self.blist = None if blist is None else bytes(blist)
        self.mtime, self.kind, self.name = int(mtime), int(kind), str(name or '')

    @property
    def n(self) -> int:
        return n_pieces(self.size, self.psize)

    @property
    def nb(self) -> int:
        return n_blocks(self.n)

    @property
    def oid(self) -> bytes:
        return self.hash[:8]


class Gaps:
    __slots__ = ('round', 'have', 'ranges')

    def __init__(self, rnd, have, ranges):
        self.round, self.have = int(rnd), int(have)
        self.ranges = [(int(a), int(b)) for a, b in ranges]       # (start, length)

    def indexes(self) -> set:
        out = set()
        for start, length in self.ranges:
            out.update(range(start, start + length))
        return out


class Octl:
    __slots__ = ('typ', 'oid', 'counter', 'fields', 'tag', 'from_rx', 'value')

    def __init__(self, typ, oid, counter, fields, tag=b'', from_rx=False, value=None):
        self.typ, self.oid, self.counter, self.fields = int(typ), bytes(oid), int(counter), bytes(fields)
        self.tag, self.from_rx, self.value = bytes(tag or b''), bool(from_rx), value

    @property
    def name(self) -> str:
        return TYPE_NAMES.get(self.typ, str(self.typ))


def ann_fields(a: Ann) -> bytes:
    name = a.name.encode('utf-8')
    if len(name) > NAME_MAX:
        raise ValueError('name too long')
    if not PSIZE_MIN <= a.psize <= PSIZE_MAX or len(a.hash) != 32 or len(a.blhash) != 32:
        raise ValueError('ann values')
    inline = a.blist if a.l == 0 else b''
    if a.l == 0 and len(inline or b'') != a.nb * BL_ENTRY:
        raise ValueError('inline blist length')
    return struct.pack('>IBIB', a.size, a.psize, a.orig, a.comp) + a.hash + a.blhash + bytes((a.l,)) + \
        bytes(inline or b'') + struct.pack('>IB', a.mtime & 0xFFFFFFFF, a.kind) + name


def gaps_fields(g: Gaps) -> bytes:
    if len(g.ranges) > GAPS_MAX:
        raise ValueError('too many ranges')
    out = bytes((g.round & 0xFF, g.have, len(g.ranges)))
    for start, length in g.ranges:
        if not 0 <= start < INDEX_SPACE or not 1 <= length or start + length > INDEX_SPACE:
            raise ValueError('range')
        out += struct.pack('>HH', start, length)
    return out


def encode_octl(o: Octl, signed: bool) -> bytes:
    """ signed: directed frame (tag of 6 bytes required); else broadcast (counter 0, no tag) """
    if len(o.oid) != 8:
        raise ValueError('oid')
    if signed and len(o.tag) != TAG_LEN:
        raise ValueError('tag missing')
    if not signed and (o.counter or o.tag):
        raise ValueError('broadcast with counter or tag')
    body = bytes((OCTL_VER, o.typ)) + o.oid + (o.counter & 0xFFFFFFFF).to_bytes(4, 'big') + o.fields
    if signed:
        body += o.tag
    return _wrap(OPT_OCTL, body, flag1=o.from_rx)


def _parse_fields(typ, fields: bytes):
    if typ == T_ANN:
        if len(fields) < _ANN_FIXED + _ANN_TAIL:
            raise ValueError('ann length')
        size, psize, orig, comp = struct.unpack('>IBIB', fields[:10])
        hash_, blhash, l = fields[10:42], fields[42:74], fields[74]
        if not PSIZE_MIN <= psize <= PSIZE_MAX:
            raise ValueError('psize')
        if comp not in (COMP_NONE, COMP_LZHUF) or size == 0:
            raise ValueError('comp or size')
        n = n_pieces(size, psize)
        nb = n_blocks(n)
        pos = _ANN_FIXED
        blist = None
        if l == 0:
            if nb > INLINE_NB:
                raise ValueError('blist must be in pieces')
            blist = fields[pos:pos + nb * BL_ENTRY]
            if len(blist) != nb * BL_ENTRY:
                raise ValueError('inline blist length')
            pos += nb * BL_ENTRY
            if sha256(blist) != blhash:
                raise ValueError('inline blist does not match blhash')
        elif l != n_list_pieces(nb, psize):
            raise ValueError('wrong L')
        if l + n > INDEX_SPACE:
            raise ValueError('index space')
        if len(fields) < pos + _ANN_TAIL or len(fields) > pos + _ANN_TAIL + NAME_MAX:
            raise ValueError('ann tail')
        mtime, kind = struct.unpack('>IB', fields[pos:pos + _ANN_TAIL])
        if kind not in (KIND_FILE, KIND_ANSWER):
            raise ValueError('kind')
        name = fields[pos + _ANN_TAIL:].decode('utf-8')               # UnicodeDecodeError is a ValueError
        return Ann(size, psize, orig, comp, hash_, blhash, l, blist, mtime, kind, name)
    if typ == T_QRY:
        if len(fields) != 1:
            raise ValueError('qry length')
        return fields[0]
    if typ == T_GAPS:
        if len(fields) < 3:
            raise ValueError('gaps length')
        rnd, have, k = fields[0], fields[1], fields[2]
        if have not in (HAVE_NONE, HAVE_SOME, HAVE_ALL) or k > GAPS_MAX or len(fields) != 3 + 4 * k:
            raise ValueError('gaps fields')
        ranges = [struct.unpack('>HH', fields[3 + 4 * i:7 + 4 * i]) for i in range(k)]
        for start, length in ranges:
            if length == 0 or start + length > INDEX_SPACE:
                raise ValueError('gap range')
        if have == HAVE_ALL and k:
            raise ValueError('complete with gaps')
        return Gaps(rnd, have, ranges)
    if typ in (T_DONE, T_CANCEL):
        if len(fields) != 1:
            raise ValueError('done/cancel length')
        if typ == T_DONE and fields[0] not in (DONE_OK, DONE_GIVEN_UP, DONE_REFUSED):
            raise ValueError('result')
        return fields[0]
    raise ValueError('unknown OCTL type')


def decode_octl(info, signed: bool) -> Octl:
    """ signed: directed (TAG required, kept apart for the check); else broadcast: COUNTER must be 0 """
    flag1, body = _unwrap(info, OPT_OCTL)
    tail = TAG_LEN if signed else 0
    if len(body) < _OCTL_HEAD + tail or body[0] != OCTL_VER:
        raise ValueError('octl version or length')
    typ = body[1]
    oid = body[2:10]
    counter = int.from_bytes(body[10:14], 'big')
    fields = body[14:len(body) - tail]
    tag = body[len(body) - tail:] if signed else b''
    if not signed and counter:
        raise ValueError('broadcast with counter')
    value = _parse_fields(typ, fields)
    return Octl(typ, oid, counter, fields, tag, flag1, value)


def ranges_of(indexes, limit=GAPS_MAX) -> list:
    """ sorted indexes -> [(start, length)], the lowest `limit` ranges """
    out = []
    for i in sorted(indexes):
        if out and out[-1][0] + out[-1][1] == i:
            out[-1] = (out[-1][0], out[-1][1] + 1)
        else:
            if len(out) >= limit:
                break
            out.append((i, 1))
    return out
