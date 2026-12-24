"""
Independent reference oracle for the PACSAT broadcast protocol (DEV-Testwache, tests only).

Written from doc/protokolle/PACSAT_BROADCAST.md (sections 2.1-2.7) and the source paper
(Price/Ward, PACSAT Broadcast Protocol, CNC 1990, appendix A) - never from PoPT code. It is the yardstick for the
protocol tests (tests/test_proto_pacsat_*.py) and is checked against the vectors of spec 2.7 in
tests/test_proto_pacsat_ref.py.

Contents
    crc16(data, reg=0)              CRC-16/XMODEM (poly 0x1021, init 0, no reflection, no xorout)
    paper_gen_crc(reg, byte)        the bitwise routine of paper A.2.1.3, transcribed
    crc_verdict(frame)              'ok' | 'swapped' | 'bad'  (PB-14)
    encode_broadcast / decode_broadcast   file broadcast frame (2.2), rules PB-3..PB-8, PB-14
    classify(dest, pid, is_ui)      envelope (2.1) PB-1, PB-2, PB-17
    encode_request / decode_request file request frame (2.5), PB-16
    encode_items / fix_pfh / build_pfh / parse_pfh   PACSAT file header (2.3), PB-9..PB-11, PB-13 sum
                                    (PB-9 as corrected for PB-SPEC-3/-4: size limit 2^24, mandatory block first)
    split_file(file, piece)         (offset, data) pieces
"""
import hashlib
import struct

PID_FILE = 0xBB
PID_DIR = 0xBD
MAX_OFFSET = 1 << 24            # 16 MiB, PB-7

F_L = 0x01
F_O = 0x02
F_VV = 0x0C
F_BIT4 = 0x10
F_HIGH = 0xE0

CC_START, CC_STOP, CC_HOLES = 0, 1, 2

# mandatory PFH items (2.3): id -> data length
MANDATORY = ((0x01, 4), (0x02, 8), (0x03, 3), (0x04, 4), (0x05, 4), (0x06, 4), (0x07, 1), (0x08, 1),
             (0x09, 2), (0x0A, 2), (0x0B, 2))
MANDATORY_LEN = dict(MANDATORY)
ITEM_SHA256 = 0x8050
ITEM_USER_NAME = 0x26
ITEM_EXPIRE = 0x17
EXTENDED_IDS = (0x10, 0x11, 0x12, 0x13, 0x14, 0x15, 0x16, 0x17, 0x18)

PFH_MAX_DEFAULT = 1024
RX_MAX_SIZE_DEFAULT = 2 * 1024 * 1024


# --------------------------------------------------------------------------------------------------- CRC (2.4)
def crc16(data, reg=0):
    """CRC-16/XMODEM over data, starting with register reg."""
    for byte in bytes(data):
        reg ^= byte << 8
        for _ in range(8):
            if reg & 0x8000:
                reg = ((reg << 1) ^ 0x1021) & 0xFFFF
            else:
                reg = (reg << 1) & 0xFFFF
    return reg


def paper_gen_crc(reg, data):
    """gen_crc() of paper A.2.1.3, one byte: crc ^= data << 8; 8 x (shift, xor 0x1021 if the top bit was set)."""
    reg ^= (data & 0xFF) << 8
    for _ in range(8):
        if reg & 0x8000:
            reg = ((reg << 1) ^ 0x1021) & 0xFFFF
        else:
            reg = (reg << 1) & 0xFFFF
    return reg


def paper_check(frame):
    """The paper's receive check: all bytes incl. both CRC bytes in received order -> register must be 0."""
    reg = 0
    for byte in bytes(frame):
        reg = paper_gen_crc(reg, byte)
    return reg


def crc_bytes(body, swapped=False):
    """The two CRC bytes appended to body: high byte first (2.4); swapped=True gives the LE order."""
    crc = crc16(body)
    out = struct.pack('>H', crc)
    return out[::-1] if swapped else out


def crc_verdict(frame):
    """PB-14: 'ok' (register 0), 'swapped' (only with the two CRC bytes swapped), else 'bad'."""
    frame = bytes(frame)
    if len(frame) < 2:
        return 'bad'
    if crc16(frame) == 0:
        return 'ok'
    if crc16(frame[:-2] + frame[-1:] + frame[-2:-1]) == 0:
        return 'swapped'
    return 'bad'


# -------------------------------------------------------------------------------- broadcast frame (2.2)
def encode_broadcast(file_id, file_type, offset, data, flags=F_O, length=None, swapped=False, crc=None):
    """
    Build a file broadcast frame (info field). length: value of the length field (sets flag L);
    crc: explicit two CRC bytes instead of the computed ones.
    """
    if length is not None:
        flags |= F_L
    head = struct.pack('<BIBHB', flags & 0xFF, file_id & 0xFFFFFFFF, file_type & 0xFF, offset & 0xFFFF,
                       (offset >> 16) & 0xFF)
    if flags & F_L:
        head += struct.pack('<H', (length if length is not None else 8 * len(data)) & 0xFFFF)
    body = head + bytes(data)
    if crc is not None:
        return body + bytes(crc)
    return body + crc_bytes(body, swapped)


def decode_broadcast(info):
    """
    Receiver rules of 2.2/2.4 for one broadcast frame.
    Returns (ok, counter, fields). counter: 'crc_bad', 'crc_swapped', 'block_mode' (names of the spec) or
    'short', 'version', 'bit4', 'length', 'offset' (oracle names; the spec only says "counter").
    fields (ok only): flags, file_id, file_type, offset, data, e_bits.
    """
    info = bytes(info)
    if len(info) < 11:
        return False, 'short', None
    verdict = crc_verdict(info)
    if verdict == 'swapped':
        return False, 'crc_swapped', None
    if verdict != 'ok':
        return False, 'crc_bad', None
    flags, file_id, file_type, off_lo, off_hi = struct.unpack_from('<BIBHB', info, 0)
    if flags & F_VV:
        return False, 'version', None                       # PB-3
    if flags & F_BIT4:
        return False, 'bit4', None                          # PB-3
    if not flags & F_O:
        return False, 'block_mode', None                    # PB-5
    pos = 9
    length = None
    if flags & F_L:
        if len(info) < 13:
            return False, 'short', None
        length = struct.unpack_from('<H', info, 9)[0]
        pos = 11
    data = info[pos:-2]
    if length is not None and (length % 8 or length // 8 != len(data)):
        return False, 'length', None                        # PB-6
    offset = off_lo | (off_hi << 16)
    if offset + len(data) > MAX_OFFSET:
        return False, 'offset', None                        # PB-7
    return True, None, {'flags': flags, 'file_id': file_id, 'file_type': file_type, 'offset': offset,
                        'data': data, 'e_bits': flags & F_HIGH}


# ------------------------------------------------------------------------------------------ envelope (2.1)
def _call_ssid(call):
    call = call.strip().upper()
    if '-' in call:
        base, ssid = call.split('-', 1)
        try:
            return base, int(ssid)
        except ValueError:
            return base, -1
    return call, 0


def is_qst1(dest):
    return _call_ssid(dest) == ('QST', 1)


def classify(dest, pid, is_ui=True):
    """PB-1/PB-2/PB-17: 'broadcast' | 'request' | 'dir' | 'dir_request' | None (not evaluated)."""
    if not is_ui:
        return None
    if pid == PID_FILE:
        return 'broadcast' if is_qst1(dest) else 'request'
    if pid == PID_DIR:
        return 'dir' if is_qst1(dest) else 'dir_request'
    return None


# ------------------------------------------------------------------------------------------- request (2.5)
def encode_request(file_id, block_size, holes=(), cc=CC_HOLES, flags_extra=0):
    flags = F_BIT4 | (cc & 0x03) | flags_extra
    out = struct.pack('<BIH', flags & 0xFF, file_id & 0xFFFFFFFF, block_size & 0xFFFF)
    for off, ln in holes:
        out += struct.pack('<HBH', off & 0xFFFF, (off >> 16) & 0xFF, ln & 0xFFFF)
    return out


def decode_request(info):
    """PB-16: dict(flags, cc, file_id, block_size, holes=[(offset, length)]) or None."""
    info = bytes(info)
    if len(info) < 7:
        return None
    flags, file_id, block_size = struct.unpack_from('<BIH', info, 0)
    if flags & F_VV or not flags & F_BIT4:
        return None
    cc = flags & 0x03
    if cc == 3:
        return None
    holes = []
    if cc == CC_HOLES:
        rest = len(info) - 7
        if rest < 5 or rest % 5:
            return None
        for pos in range(7, len(info), 5):
            off_lo, off_hi, ln = struct.unpack_from('<HBH', info, pos)
            off = off_lo | (off_hi << 16)
            if ln < 1 or off + ln > MAX_OFFSET:
                return None
            holes.append((off, ln))
    return {'flags': flags, 'cc': cc, 'file_id': file_id, 'block_size': block_size, 'holes': holes}


# ----------------------------------------------------------------------------------------------- PFH (2.3)
def encode_items(items):
    """items: list of (id, data bytes) -> AA 55 + items + end item."""
    out = b'\xAA\x55'
    for item_id, data in items:
        data = bytes(data)
        out += struct.pack('<HB', item_id & 0xFFFF, len(data) & 0xFF) + data
    return out + b'\x00\x00\x00'


def header_checksum(pfh):
    """Sum of the PFH bytes mod 2^16 with the two data bytes of item 0x0A taken as 0 (2.3)."""
    pfh = bytes(pfh)
    total = sum(pfh)
    pos = 2
    while pos + 3 <= len(pfh):
        item_id, ln = struct.unpack_from('<HB', pfh, pos)
        if item_id == 0 and ln == 0:
            break
        if item_id == 0x0A and ln == 2:
            total -= pfh[pos + 3] + pfh[pos + 4]
        pos += 3 + ln
    return total & 0xFFFF


def body_checksum(body):
    return sum(bytes(body)) & 0xFFFF


def fix_pfh(items, body, file_size=None, body_offset=None, body_sum=None, header_sum=None):
    """
    Fill in the computed items of a raw item list: 0x0B (body offset), 0x04 (size), 0x09, 0x0A, 0x8050
    (if present with length 32). Items with an unusual length are left alone. Explicit values override.
    Returns the PFH bytes.
    """
    items = [(i, bytearray(d)) for i, d in items]
    pfh_len = 2 + sum(3 + len(d) for _, d in items) + 3
    for item_id, data in items:
        if item_id == 0x0B and len(data) == 2:
            data[:] = struct.pack('<H', (pfh_len if body_offset is None else body_offset) & 0xFFFF)
        elif item_id == 0x04 and len(data) == 4:
            data[:] = struct.pack('<I', pfh_len + len(body) if file_size is None else file_size)
        elif item_id == 0x09 and len(data) == 2:
            data[:] = struct.pack('<H', body_checksum(body) if body_sum is None else body_sum)
        elif item_id == ITEM_SHA256 and len(data) == 32:
            data[:] = hashlib.sha256(bytes(body)).digest()
        elif item_id == 0x0A and len(data) == 2:
            data[:] = b'\x00\x00'
    pfh = bytearray(encode_items(items))
    hsum = header_checksum(pfh) if header_sum is None else header_sum
    pos = 2
    while True:
        item_id, ln = struct.unpack_from('<HB', pfh, pos)
        if item_id == 0 and ln == 0:
            break
        if item_id == 0x0A and ln == 2:
            pfh[pos + 3:pos + 5] = struct.pack('<H', hsum)
        pos += 3 + ln
    return bytes(pfh)


def mandatory_items(file_number=0, name=b'TEST', ext=b'TXT', create=0, modified=0, seu=0, file_type=0):
    """The eleven mandatory items with placeholders for the computed ones (fix_pfh fills them)."""
    return [
        (0x01, struct.pack('<I', file_number)),
        (0x02, bytes(name).ljust(8, b' ')[:8]),
        (0x03, bytes(ext).ljust(3, b' ')[:3]),
        (0x04, b'\x00' * 4),
        (0x05, struct.pack('<I', create)),
        (0x06, struct.pack('<I', modified)),
        (0x07, bytes([seu])),
        (0x08, bytes([file_type])),
        (0x09, b'\x00\x00'),
        (0x0A, b'\x00\x00'),
        (0x0B, b'\x00\x00'),
    ]


def build_pfh(body, extra=(), **kw):
    """PFH for body: mandatory items (kw as mandatory_items) + extra items, sums filled in."""
    return fix_pfh(mandatory_items(**kw) + list(extra), body)


def build_file(body, extra=(), **kw):
    """PFH + body."""
    body = bytes(body)
    return build_pfh(body, extra, **kw) + body


def parse_pfh(data, pfh_max=PFH_MAX_DEFAULT, max_size=MAX_OFFSET):
    """
    PB-9/PB-10/PB-11 on the (possibly partial) received bytes from offset 0. The parse limit of the file size is
    2^24 (PB-SPEC-3); the configured pb_rx_max_size is an acceptance rule (3.2 rule 4), not a parse rule.
    Returns None (invalid or incomplete) or a dict: items {id: [data, ...]} in order list 'order', file_number,
    name, ext, file_size, create_time, modified_time, seu, file_type, body_checksum, header_checksum,
    body_offset, header_sum_ok (PB-13), pfh (the PFH bytes).
    """
    data = bytes(data)
    limit = min(len(data), pfh_max)
    if limit < 2 or data[0:2] != b'\xAA\x55':
        return None
    pos = 2
    order = []
    items = {}
    end = None
    while pos + 3 <= limit:
        item_id, ln = struct.unpack_from('<HB', data, pos)
        if item_id == 0 and ln == 0:
            end = pos + 3
            break
        if pos + 3 + ln > limit:
            return None                                     # PB-10, never read beyond
        order.append(item_id)
        items.setdefault(item_id, []).append(data[pos + 3:pos + 3 + ln])
        pos += 3 + ln
    if end is None:
        return None
    # PB-9 (PB-SPEC-4): the mandatory block comes first, directly after AA 55, in ascending order, nothing between,
    # and none of its items appears again later
    if order[:len(MANDATORY)] != [i for i, _ in MANDATORY]:
        return None                                         # missing, out of order or a foreign item between
    if any(i in MANDATORY_LEN for i in order[len(MANDATORY):]):
        return None                                         # doubled
    for item_id, ln in MANDATORY:
        if len(items[item_id][0]) != ln:
            return None
    u32 = lambda i: struct.unpack('<I', items[i][0])[0]    # noqa: E731
    u16 = lambda i: struct.unpack('<H', items[i][0])[0]    # noqa: E731
    body_offset = u16(0x0B)
    file_size = u32(0x04)
    if body_offset != end or file_size < body_offset or file_size > max_size:
        return None
    pfh = data[:end]
    return {
        'items': items, 'order': order, 'pfh': pfh,
        'file_number': u32(0x01), 'name': items[0x02][0], 'ext': items[0x03][0], 'file_size': file_size,
        'create_time': u32(0x05), 'modified_time': u32(0x06), 'seu': items[0x07][0][0],
        'file_type': items[0x08][0][0], 'body_checksum': u16(0x09), 'header_checksum': u16(0x0A),
        'body_offset': body_offset, 'header_sum_ok': header_checksum(pfh) == u16(0x0A),
    }


def check_pacsat_file(file_bytes, pfh_max=PFH_MAX_DEFAULT, max_size=MAX_OFFSET):
    """PB-19/PB-15 on a complete file: (ok, reason)."""
    info = parse_pfh(file_bytes, pfh_max, max_size)
    if info is None:
        return False, 'pfh'
    if not info['header_sum_ok']:
        return False, 'header_checksum'
    if len(file_bytes) != info['file_size']:
        return False, 'size'
    body = file_bytes[info['body_offset']:]
    if body_checksum(body) != info['body_checksum']:
        return False, 'body_checksum'
    sha = info['items'].get(ITEM_SHA256)
    if sha and len(sha[0]) == 32 and hashlib.sha256(body).digest() != sha[0]:
        return False, 'sha256'
    return True, None


def split_file(file_bytes, piece):
    """[(offset, data)] pieces of size piece."""
    return [(off, bytes(file_bytes[off:off + piece])) for off in range(0, len(file_bytes), piece)]


def broadcast_frames(file_bytes, file_id, piece, file_type=0):
    return [encode_broadcast(file_id, file_type, off, data) for off, data in split_file(file_bytes, piece)]
