"""
PACSAT broadcast frames (doc/protokolle/PACSAT_BROADCAST.md section 2).

File broadcast frame (PID 0xBB to QST-1):
    flags 1 | file_id 4 LE | file_type 1 | offset_lo 2 LE | offset_hi 1 | [length 2 LE if L] | data | crc 2 (high first)
Request frame (PID 0xBB to the server):
    flags 1 | file_id 4 LE | block_size 2 LE | [hole pairs: offset_lo 2 LE, offset_hi 1, length 2 LE]

Flags are read from bit 0 (spec 2.2 / 2.5): L=0x01, O=0x02, VV=0x0C, bit 4 = 0 broadcast / 1 request, bits 5..7 E and
reserved (the E bit is open point O1 - never needed here). Pure functions, no I/O.
"""
import struct
from collections import namedtuple

PID_FILE = 0xBB
PID_DIR = 0xBD
PIDS = (PID_FILE, PID_DIR)

FLAG_L = 0x01
FLAG_O = 0x02
MASK_VV = 0x0C
FLAG_REQ = 0x10
MASK_CC = 0x03

CC_START, CC_STOP, CC_HOLES = 0, 1, 2

HEADER_LEN = 9
CRC_LEN = 2
REQ_HEADER_LEN = 7
PAIR_LEN = 5
OFFSET_LIMIT = 1 << 24          # 24-bit offsets: files up to 16 MiB

Broadcast = namedtuple('Broadcast', 'flags file_id file_type offset data')
Request = namedtuple('Request', 'flags cc file_id block_size holes')

# reasons of a dropped frame (receiver counters, spec section 5)
R_SHORT = 'short'
R_CRC = 'crc_bad'
R_CRC_SWAPPED = 'crc_swapped'
R_VERSION = 'version'
R_NOT_BROADCAST = 'not_broadcast'
R_BLOCK_MODE = 'block_mode'
R_BITS = 'bits'
R_OVERFLOW = 'overflow'
R_BAD_REQUEST = 'bad_request'


def _crc_table():
    table = []
    for byte in range(256):
        crc = byte << 8
        for _ in range(8):
            crc = ((crc << 1) ^ 0x1021) if crc & 0x8000 else (crc << 1)
        table.append(crc & 0xFFFF)
    return tuple(table)


_TABLE = _crc_table()


def crc16_xmodem(data, crc: int = 0) -> int:
    """ CRC-16/XMODEM: poly 0x1021, init 0, no reflection, no final XOR (check '123456789' = 0x31C3) """
    for byte in bytes(data):
        crc = ((crc << 8) & 0xFFFF) ^ _TABLE[((crc >> 8) ^ byte) & 0xFF]
    return crc


def is_qst1(call: str, ssid) -> bool:
    """ destination QST-1 (case-insensitive, [PB-1]) """
    try:
        return str(call or '').strip().upper() == 'QST' and int(ssid) == 1
    except (TypeError, ValueError):
        return False


def is_qst1_str(call_str: str) -> bool:
    call, _, ssid = str(call_str or '').strip().upper().partition('-')
    return call == 'QST' and ssid == '1'


def check_crc(info: bytes) -> str:
    """ '' if the frame's CRC is right (high byte first, [PB-14]); R_CRC_SWAPPED if only the swapped order fits """
    if len(info) < CRC_LEN:
        return R_SHORT
    if crc16_xmodem(info) == 0:
        return ''
    body, tail = info[:-CRC_LEN], info[-CRC_LEN:]
    if crc16_xmodem(body) == struct.unpack('<H', tail)[0]:
        return R_CRC_SWAPPED
    return R_CRC


def parse_broadcast(info) -> tuple:
    """ (Broadcast or None, reason) of the info field of a file broadcast frame ([PB-3]..[PB-8], [PB-14]) """
    info = bytes(info)
    if len(info) < HEADER_LEN + CRC_LEN:
        return None, R_SHORT
    error = check_crc(info)
    if error:
        return None, error
    flags, file_id, file_type, off_lo, off_hi = struct.unpack('<BIBHB', info[:HEADER_LEN])
    if flags & MASK_VV:
        return None, R_VERSION
    if flags & FLAG_REQ:
        return None, R_NOT_BROADCAST
    if not flags & FLAG_O:
        return None, R_BLOCK_MODE
    pos = HEADER_LEN
    data_end = len(info) - CRC_LEN
    if flags & FLAG_L:
        if data_end < pos + 2:
            return None, R_SHORT
        bits = struct.unpack('<H', info[pos:pos + 2])[0]
        pos += 2
        if bits % 8 or bits // 8 != data_end - pos:
            return None, R_BITS
    data = info[pos:data_end]
    offset = off_lo | (off_hi << 16)
    if offset + len(data) > OFFSET_LIMIT:
        return None, R_OVERFLOW
    return Broadcast(flags, file_id, file_type, offset, data), ''


def parse_request(info) -> tuple:
    """ (Request or None, reason) of a request frame (PID 0xBB, not to QST-1; [PB-16]) """
    info = bytes(info)
    if len(info) < REQ_HEADER_LEN:
        return None, R_SHORT
    flags, file_id, block_size = struct.unpack('<BIH', info[:REQ_HEADER_LEN])
    cc = flags & MASK_CC
    if flags & MASK_VV or not flags & FLAG_REQ or cc == 3:
        return None, R_BAD_REQUEST
    rest = info[REQ_HEADER_LEN:]
    holes = []
    if cc == CC_HOLES:
        if not rest or len(rest) % PAIR_LEN:
            return None, R_BAD_REQUEST
        for pos in range(0, len(rest), PAIR_LEN):
            off_lo, off_hi, length = struct.unpack('<HBH', rest[pos:pos + PAIR_LEN])
            offset = off_lo | (off_hi << 16)
            if length < 1 or offset + length > OFFSET_LIMIT:
                return None, R_BAD_REQUEST
            holes.append((offset, length))
    return Request(flags, cc, file_id, block_size, tuple(holes)), ''


def build_broadcast(file_id: int, file_type: int, offset: int, data: bytes, flags: int = FLAG_O) -> bytes:
    """ info field of a file broadcast frame, byte offsets (flags O), CRC high byte first """
    head = struct.pack('<BIBHB', flags & 0xFF, file_id & 0xFFFFFFFF, file_type & 0xFF, offset & 0xFFFF,
                       (offset >> 16) & 0xFF)
    if flags & FLAG_L:
        head += struct.pack('<H', len(data) * 8)
    body = head + bytes(data)
    return body + struct.pack('>H', crc16_xmodem(body))


def build_request(file_id: int, cc: int, block_size: int, holes=()) -> bytes:
    """ info field of a request frame (no CRC, spec 2.5) """
    out = struct.pack('<BIH', FLAG_REQ | (cc & MASK_CC), file_id & 0xFFFFFFFF, block_size & 0xFFFF)
    if cc == CC_HOLES:
        for offset, length in holes:
            out += struct.pack('<HBH', offset & 0xFFFF, (offset >> 16) & 0xFF, length & 0xFFFF)
    return out


def describe(pid: int, to_call_str: str, info) -> str:
    """ one monitor line of a PACSAT frame (PID 0xBB / 0xBD) """
    info = bytes(info or b'')
    if pid == PID_DIR:
        return f'PACSAT DIR {len(info)} B'
    if pid != PID_FILE:
        return ''
    if is_qst1_str(to_call_str):
        frame, reason = parse_broadcast(info)
        if frame is None:
            return f'PACSAT file frame dropped: {reason} ({len(info)} B)'
        return (f'PACSAT file id=0x{frame.file_id:08X} type={frame.file_type} off={frame.offset} '
                f'len={len(frame.data)} flags=0x{frame.flags:02X} crc ok')
    req, reason = parse_request(info)
    if req is None:
        return f'PACSAT request dropped: {reason} ({len(info)} B)'
    what = {CC_START: 'start', CC_STOP: 'stop'}.get(req.cc)
    if what is None:
        what = f'holes={len(req.holes)} ({sum(length for _off, length in req.holes)} B)'
    return f'PACSAT request id=0x{req.file_id:08X} {what} block={req.block_size}'
