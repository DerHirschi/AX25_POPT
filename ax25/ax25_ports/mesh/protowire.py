"""
Minimal protobuf wire format (encoding rules of the public protobuf specification): varint, fixed32/64,
length delimited. Own code, no library, no generated code. Only what the mesh drivers need.

    wire type 0 varint | 1 fixed64 | 2 length delimited | 5 fixed32      (3/4 groups: refused)

The decoder is for untrusted bytes from a device: every read is bounds checked, unknown fields are skipped,
errors raise ProtoError (never IndexError), varints are limited to 10 bytes.
"""
import struct

WT_VARINT = 0
WT_FIXED64 = 1
WT_LEN = 2
WT_FIXED32 = 5

MAX_VARINT_BYTES = 10
UINT32 = 0xFFFFFFFF
UINT64 = 0xFFFFFFFFFFFFFFFF


class ProtoError(ValueError):
    """ Malformed protobuf bytes. """


# ---------------------------------------------------------------------- encoding
def varint(value: int) -> bytes:
    """ Unsigned varint; negative values as 64 bit two's complement (int32/int64 fields). """
    value = int(value)
    if value < 0:
        value &= UINT64
    out = bytearray()
    while True:
        byte = value & 0x7F
        value >>= 7
        if value:
            out.append(byte | 0x80)
        else:
            out.append(byte)
            return bytes(out)


def key(field: int, wire_type: int) -> bytes:
    if not 1 <= field <= 0x1FFFFFFF:
        raise ValueError(f'field number {field}')
    return varint((field << 3) | wire_type)


def field_varint(field: int, value: int) -> bytes:
    return key(field, WT_VARINT) + varint(value)


def field_bool(field: int, value: bool) -> bytes:
    return field_varint(field, 1 if value else 0)


def field_fixed32(field: int, value: int) -> bytes:
    return key(field, WT_FIXED32) + struct.pack('<I', int(value) & UINT32)


def field_float(field: int, value: float) -> bytes:
    return key(field, WT_FIXED32) + struct.pack('<f', float(value))


def field_bytes(field: int, value: bytes) -> bytes:
    value = bytes(value)
    return key(field, WT_LEN) + varint(len(value)) + value


def field_string(field: int, value: str) -> bytes:
    return field_bytes(field, str(value).encode('utf-8'))


# ---------------------------------------------------------------------- decoding
def read_varint(data: bytes, pos: int) -> tuple:
    """ (value, new pos) """
    result = 0
    shift = 0
    for _ in range(MAX_VARINT_BYTES):
        if pos >= len(data):
            raise ProtoError('truncated varint')
        byte = data[pos]
        pos += 1
        result |= (byte & 0x7F) << shift
        if not byte & 0x80:
            return result & UINT64, pos
        shift += 7
    raise ProtoError('varint too long')


def fields(data: bytes):
    """ Yields (field number, wire type, value) of one message. value: int (varint, fixed32, fixed64) or bytes. """
    data = bytes(data)
    pos = 0
    end = len(data)
    while pos < end:
        tag, pos = read_varint(data, pos)
        field, wire_type = tag >> 3, tag & 7
        if field == 0:
            raise ProtoError('field number 0')
        if wire_type == WT_VARINT:
            value, pos = read_varint(data, pos)
        elif wire_type == WT_FIXED32:
            if pos + 4 > end:
                raise ProtoError('truncated fixed32')
            value = struct.unpack_from('<I', data, pos)[0]
            pos += 4
        elif wire_type == WT_FIXED64:
            if pos + 8 > end:
                raise ProtoError('truncated fixed64')
            value = struct.unpack_from('<Q', data, pos)[0]
            pos += 8
        elif wire_type == WT_LEN:
            size, pos = read_varint(data, pos)
            if size > end - pos:
                raise ProtoError('truncated length delimited field')
            value = data[pos:pos + size]
            pos += size
        else:
            raise ProtoError(f'unsupported wire type {wire_type}')
        yield field, wire_type, value


def as_int32(value: int) -> int:
    """ varint of an int32/int64 field -> signed (two's complement, 64 bit on the wire). """
    value &= UINT64
    return value - (1 << 64) if value & (1 << 63) else value


def as_float(value: int) -> float:
    """ fixed32 bits -> float """
    return struct.unpack('<f', struct.pack('<I', value & UINT32))[0]


def as_text(value: bytes, limit: int = 0) -> str:
    text = bytes(value).decode('utf-8', 'replace')
    return text[:limit] if limit else text
