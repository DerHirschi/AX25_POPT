from __future__ import annotations
from cfg.logger_config import logger


PACKET_TYPES = {
    0x0B: 'CALL_REQ',
    0x0F: 'CALL_ACC',
    0x13: 'CLEAR_REQ',
    0x17: 'CLEAR_CONF',
}

PACKET_TYPE_BYTE = {v: k for k, v in PACKET_TYPES.items()}


def encode_gfi_lci(gfi: int = 1, lci: int = 0) -> tuple:
    gfi_hi = (gfi & 0x0F) << 4
    lci_hi = (lci >> 8) & 0x0F
    lci_lo = lci & 0xFF
    return (gfi_hi | lci_hi), lci_lo


def decode_gfi_lci(byte0: int, byte1: int) -> tuple:
    gfi = (byte0 >> 4) & 0x0F
    lci = ((byte0 & 0x0F) << 8) | byte1
    return gfi, lci


def encode_x121_address(addr: str) -> bytes:
    if not addr:
        return b''
    digits = addr.strip()
    if any(c not in '0123456789' for c in digits):
        raise ValueError(f"X.121 address must contain only digits: {addr}")
    if len(digits) % 2 != 0:
        digits += 'F'
    b = bytearray()
    for i in range(0, len(digits), 2):
        hi = int(digits[i], 16)
        lo = int(digits[i + 1], 16)
        b.append((hi << 4) | lo)
    return bytes(b)


def decode_x121_address(data: bytes) -> str:
    if not data:
        return ''
    addr = ''
    for byte in data:
        hi = (byte >> 4) & 0x0F
        lo = byte & 0x0F
        if hi < 10:
            addr += str(hi)
        if lo < 10:
            addr += str(lo)
        else:
            break
    return addr


def encode_rose_header(lci: int, packet_type_raw: int, gfi: int = 1) -> bytes:
    b0, b1 = encode_gfi_lci(gfi, lci)
    return bytes([b0, b1, packet_type_raw & 0xFF])


def decode_rose_header(frame: bytes) -> dict:
    if len(frame) < 3:
        return {}
    gfi, lci = decode_gfi_lci(frame[0], frame[1])
    pt = frame[2]
    if pt in PACKET_TYPES:
        return {'gfi': gfi, 'lci': lci, 'packet_type': PACKET_TYPES[pt], 'packet_type_raw': pt}
    return {'gfi': gfi, 'lci': lci, 'packet_type': f'UNKNOWN(0x{pt:02x})', 'packet_type_raw': pt}


def encode_rose_call_req(lci: int, called_addr: str, calling_addr: str = '',
                         facilities: bytes = b'', gfi: int = 1) -> bytes:
    called_bcd = encode_x121_address(called_addr)
    frame = encode_rose_header(lci, 0x0B, gfi)
    frame += bytes([len(called_addr)])
    frame += called_bcd
    if calling_addr:
        frame += bytes([len(calling_addr)])
        frame += encode_x121_address(calling_addr)
    else:
        frame += b'\x00'
    if facilities:
        frame += facilities
    return frame


def encode_rose_call_acc(lci: int, calling_addr: str = '',
                         facilities: bytes = b'', gfi: int = 1) -> bytes:
    frame = encode_rose_header(lci, 0x0F, gfi)
    if calling_addr:
        frame += bytes([len(calling_addr)])
        frame += encode_x121_address(calling_addr)
    else:
        frame += b'\x00'
    if facilities:
        frame += facilities
    return frame


def encode_rose_clear_req(lci: int, cause: int = 0, diag: int = 0, gfi: int = 1) -> bytes:
    frame = encode_rose_header(lci, 0x13, gfi)
    frame += bytes([cause & 0xFF, diag & 0xFF])
    return frame


def encode_rose_clear_conf(lci: int, gfi: int = 1) -> bytes:
    return encode_rose_header(lci, 0x17, gfi)


def encode_rose_data(lci: int, ps: int, pr: int, data: bytes, m_bit: int = 0, gfi: int = 1) -> bytes:
    b0, b1 = encode_gfi_lci(gfi, lci)
    pkt = ((pr & 0x07) << 5) | ((m_bit & 0x01) << 4) | ((ps & 0x07) << 1)
    return bytes([b0, b1, pkt]) + data


def encode_rose_rr(lci: int, pr: int, gfi: int = 1) -> bytes:
    b0, b1 = encode_gfi_lci(gfi, lci)
    pkt = ((pr & 0x07) << 5) | 0x01
    return bytes([b0, b1, pkt])


def encode_rose_rnr(lci: int, pr: int, gfi: int = 1) -> bytes:
    b0, b1 = encode_gfi_lci(gfi, lci)
    pkt = ((pr & 0x07) << 5) | 0x05
    return bytes([b0, b1, pkt])


def _detect_rose_packet_type(pt_byte: int) -> str:
    if pt_byte in PACKET_TYPES:
        return PACKET_TYPES[pt_byte]
    if pt_byte & 0x01 == 0:
        return 'DATA'
    if pt_byte & 0x0F == 0x01:
        return 'RR'
    if pt_byte & 0x0F == 0x05:
        return 'RNR'
    return f'UNKNOWN(0x{pt_byte:02x})'


def decode_rose_frame(frame: bytes) -> dict:
    if len(frame) < 3:
        return {}
    result = {}
    gfi, lci = decode_gfi_lci(frame[0], frame[1])
    result['gfi'] = gfi
    result['lci'] = lci
    pt_byte = frame[2]
    q_bit = (pt_byte >> 7) & 0x01
    d_bit = (pt_byte >> 6) & 0x01
    result['q_bit'] = q_bit
    result['d_bit'] = d_bit
    ptype = _detect_rose_packet_type(pt_byte)
    result['packet_type'] = ptype
    result['packet_type_raw'] = pt_byte
    offset = 3
    if ptype == 'CALL_REQ':
        if len(frame) < offset + 1:
            return result
        called_len = frame[offset]
        offset += 1
        if called_len > 0 and offset + (called_len + 1) // 2 <= len(frame):
            end = offset + (called_len + 1) // 2
            result['called_addr'] = decode_x121_address(frame[offset:end])
            offset = end
        if offset < len(frame):
            calling_len = frame[offset]
            offset += 1
            if calling_len > 0 and offset + (calling_len + 1) // 2 <= len(frame):
                end = offset + (calling_len + 1) // 2
                result['calling_addr'] = decode_x121_address(frame[offset:end])
                offset = end
        if offset < len(frame):
            result['facilities'] = frame[offset:]
    elif ptype == 'CALL_ACC':
        if offset < len(frame):
            calling_len = frame[offset]
            offset += 1
            if calling_len > 0 and offset + (calling_len + 1) // 2 <= len(frame):
                end = offset + (calling_len + 1) // 2
                result['calling_addr'] = decode_x121_address(frame[offset:end])
                offset = end
        if offset < len(frame):
            result['facilities'] = frame[offset:]
    elif ptype == 'CLEAR_REQ':
        if len(frame) >= offset + 2:
            result['cause'] = frame[offset]
            result['diagnostic'] = frame[offset + 1]
    elif ptype == 'DATA':
        result['pr'] = (pt_byte >> 5) & 0x07
        result['m_bit'] = (pt_byte >> 4) & 0x01
        result['ps'] = (pt_byte >> 1) & 0x07
        result['payload'] = frame[offset:]
    elif ptype in ('RR', 'RNR'):
        result['pr'] = (pt_byte >> 5) & 0x07
    logger.debug(f"Decoded ROSE frame: {result.get('packet_type', '?')} LCI={lci}")
    return result
