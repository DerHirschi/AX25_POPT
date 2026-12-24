"""
PACSAT File Header (doc/protokolle/PACSAT_BROADCAST.md section 2.3; Ward/Price, CNC 1990).

    0xAA 0x55 | item* | 00 00 00 | body          item = id 2 B LE | length 1 B | data

parse_pfh(buf) reads the header from the start of a file (buf = the bytes from offset 0 that are present in a row)
and checks every rule of [PB-9]/[PB-10]/[PB-11]; it never reads beyond buf or pfh_max. Checksums: 16-bit sums.
"""
import hashlib
import struct
import time

MAGIC = b'\xaa\x55'
END_ITEM = b'\x00\x00\x00'
PFH_MAX = 1024

ID_FILE_NUMBER = 0x01
ID_NAME = 0x02
ID_EXT = 0x03
ID_SIZE = 0x04
ID_CREATE = 0x05
ID_MODIFIED = 0x06
ID_SEU = 0x07
ID_TYPE = 0x08
ID_BODY_SUM = 0x09
ID_HEADER_SUM = 0x0A
ID_BODY_OFFSET = 0x0B
ID_SOURCE = 0x10
ID_EXPIRE = 0x17
ID_COMPRESSION = 0x19
ID_BID = 0x21
ID_TITLE = 0x22
ID_KEYWORDS = 0x23
ID_FILE_DESC = 0x24
ID_USER_NAME = 0x26
ID_POPT_SHA256 = 0x8050         # PoPT-own user-defined item (bit 15 set): SHA-256 of the body

# mandatory items in this order, each with its fixed length
MANDATORY = ((ID_FILE_NUMBER, 4), (ID_NAME, 8), (ID_EXT, 3), (ID_SIZE, 4), (ID_CREATE, 4), (ID_MODIFIED, 4),
             (ID_SEU, 1), (ID_TYPE, 1), (ID_BODY_SUM, 2), (ID_HEADER_SUM, 2), (ID_BODY_OFFSET, 2))

FILE_TYPES = {0x00: 'ASCII text', 0x01: 'RLI/MBL message', 0x02: 'RLI/MBL import', 0x03: 'UoSAT WOD',
              0x04: 'Microsat WOD', 0x05: 'UoSAT CPE', 0x06: 'MS-DOS .exe', 0x07: 'MS-DOS .com',
              0x08: 'Keps NASA 2-line', 0x09: 'Keps AMSAT', 0x0A: 'compressed ASCII', 0xFF: 'escape'}
COMPRESSION = {0: 'none', 1: 'PKARC', 2: 'PKZIP', 0xFF: 'escape'}

# parse results
INCOMPLETE = 'incomplete'       # more bytes from offset 0 are needed
INVALID = 'invalid'             # the header breaks a rule [PB-9]/[PB-10]


def sum16(data) -> int:
    """ sum of the bytes mod 2^16 (body and header checksum) """
    return sum(bytes(data)) & 0xFFFF


def _text(raw: bytes) -> str:
    return bytes(raw).decode('latin-1')


class Pfh:
    """ a parsed header: values of the known items, all items in order, the raw header bytes """

    def __init__(self, raw: bytes, items: list):
        self.raw = bytes(raw)
        self.items = items                  # [(id, data bytes)]
        first = {}
        for item_id, data in items:
            first.setdefault(item_id, data)
        u32 = lambda i: struct.unpack('<I', first[i])[0]      # noqa: E731
        u16 = lambda i: struct.unpack('<H', first[i])[0]      # noqa: E731
        self.file_number = u32(ID_FILE_NUMBER)
        self.name = _text(first[ID_NAME]).rstrip(' ')
        self.ext = _text(first[ID_EXT]).rstrip(' ')
        self.file_size = u32(ID_SIZE)
        self.create_time = u32(ID_CREATE)
        self.modified_time = u32(ID_MODIFIED)
        self.seu = first[ID_SEU][0]
        self.file_type = first[ID_TYPE][0]
        self.body_sum = u16(ID_BODY_SUM)
        self.header_sum = u16(ID_HEADER_SUM)
        self.body_offset = u16(ID_BODY_OFFSET)
        self.user_file_name = first.get(ID_USER_NAME, b'')
        self.title = _text(first.get(ID_TITLE, b''))
        self.source = _text(first.get(ID_SOURCE, b''))
        comp = first.get(ID_COMPRESSION, b'')
        self.compression = comp[0] if len(comp) == 1 else 0
        exp = first.get(ID_EXPIRE, b'')
        self.expire_time = struct.unpack('<I', exp)[0] if len(exp) == 4 else 0
        sha = first.get(ID_POPT_SHA256, b'')
        self.sha256 = bytes(sha) if len(sha) == 32 else b''

    @property
    def body_size(self) -> int:
        return self.file_size - self.body_offset

    def header_sum_ok(self) -> bool:
        return header_checksum(self.raw) == self.header_sum

    def to_dict(self) -> dict:
        """ every item decoded where known, unknown ones as hex (the .pfh.json next to a received file) """
        items = []
        for item_id, data in self.items:
            items.append(dict(id=f'0x{item_id:04X}', len=len(data), hex=data.hex()))
        return dict(file_number=self.file_number, name=self.name, ext=self.ext, file_size=self.file_size,
                    create_time=self.create_time, modified_time=self.modified_time, seu=self.seu,
                    file_type=self.file_type, file_type_text=FILE_TYPES.get(self.file_type, ''),
                    body_checksum=self.body_sum, header_checksum=self.header_sum, body_offset=self.body_offset,
                    user_file_name=_text(self.user_file_name), title=self.title, source=self.source,
                    compression=self.compression, compression_text=COMPRESSION.get(self.compression, ''),
                    expire_time=self.expire_time, sha256=self.sha256.hex(), items=items)


def _walk(buf: bytes, limit: int):
    """ (items, end position) or (None, INCOMPLETE / INVALID): item syntax only, never beyond buf/limit """
    if len(buf) < 2:
        return None, INCOMPLETE if MAGIC.startswith(buf) else INVALID
    if buf[:2] != MAGIC:
        return None, INVALID
    pos = 2
    items = []
    while True:
        if pos + 3 > limit:
            return None, INVALID
        if pos + 3 > len(buf):
            return None, INCOMPLETE
        item_id, length = struct.unpack('<HB', buf[pos:pos + 3])
        if item_id == 0 and length == 0:
            return items, pos + 3
        end = pos + 3 + length
        if end > limit:
            return None, INVALID            # [PB-10]: an item running past the header
        if end > len(buf):
            return None, INCOMPLETE
        items.append((item_id, bytes(buf[pos + 3:end])))
        pos = end


def parse_pfh(buf, pfh_max: int = PFH_MAX, max_size: int = 0):
    """
    (Pfh, '') or (None, INCOMPLETE) or (None, INVALID).
    buf: the bytes of the file from offset 0 that are present without a gap. max_size > 0: a larger file size is
    INVALID ([PB-9]). Unknown items are skipped ([PB-11]).
    """
    buf = bytes(buf)
    items, end = _walk(buf, max(5, int(pfh_max)))
    if items is None:
        return None, end
    if len(items) < len(MANDATORY):
        return None, INVALID
    for (want_id, want_len), (item_id, data) in zip(MANDATORY, items):
        if item_id != want_id or len(data) != want_len:
            return None, INVALID
    mandatory_ids = {item_id for item_id, _len in MANDATORY}
    if any(item_id in mandatory_ids for item_id, _data in items[len(MANDATORY):]):
        return None, INVALID                # a mandatory item twice
    pfh = Pfh(buf[:end], items)
    if pfh.body_offset != end or pfh.file_size < pfh.body_offset:
        return None, INVALID
    if max_size and pfh.file_size > max_size:
        return None, INVALID
    return pfh, ''


def header_checksum(raw) -> int:
    """ sum of all header bytes with the two data bytes of item 0x0A taken as 0 (spec 2.3) """
    raw = bytes(raw)
    items, end = _walk(raw, len(raw))
    if items is None:
        return -1
    total = sum16(raw[:end])
    for item_id, data in items:
        if item_id == ID_HEADER_SUM and len(data) == 2:
            return (total - data[0] - data[1]) & 0xFFFF
    return total


def build_pfh(body: bytes, file_number: int = 0, name: str = '', ext: str = '', file_type: int = 0,
              create_time: int = None, user_file_name: bytes = b'', title: str = '', with_sha: bool = True,
              extra_items=()) -> bytes:
    """ a valid header (mandatory items, optional user file name, title, PoPT SHA-256) followed by the body """
    now = int(time.time()) if create_time is None else int(create_time)

    def item(item_id, data):
        return struct.pack('<HB', item_id, len(data)) + bytes(data)

    def head(body_sum, head_sum, body_offset, file_size):
        out = MAGIC
        out += item(ID_FILE_NUMBER, struct.pack('<I', file_number & 0xFFFFFFFF))
        out += item(ID_NAME, name.encode('latin-1', 'replace')[:8].ljust(8, b' '))
        out += item(ID_EXT, ext.encode('latin-1', 'replace')[:3].ljust(3, b' '))
        out += item(ID_SIZE, struct.pack('<I', file_size))
        out += item(ID_CREATE, struct.pack('<I', now))
        out += item(ID_MODIFIED, struct.pack('<I', now))
        out += item(ID_SEU, b'\x00')
        out += item(ID_TYPE, bytes([file_type & 0xFF]))
        out += item(ID_BODY_SUM, struct.pack('<H', body_sum))
        out += item(ID_HEADER_SUM, struct.pack('<H', head_sum))
        out += item(ID_BODY_OFFSET, struct.pack('<H', body_offset))
        if user_file_name:
            out += item(ID_USER_NAME, bytes(user_file_name)[:255])
        if title:
            out += item(ID_TITLE, title.encode('latin-1', 'replace')[:255])
        if with_sha:
            out += item(ID_POPT_SHA256, hashlib.sha256(body).digest())
        for item_id, data in extra_items:
            out += item(item_id, data)
        return out + END_ITEM

    body = bytes(body)
    body_sum = sum16(body)
    size = len(head(0, 0, 0, 0))
    raw = head(body_sum, 0, size, size + len(body))
    raw = head(body_sum, sum16(raw), size, size + len(body))
    return raw + body


def pfh_fields(data, pfh_max: int = PFH_MAX, max_size: int = 2 * 1024 * 1024):
    """
    Testwache contract (tests/pacsat_spec_adapter.py, parse_pfh): None if INCOMPLETE/INVALID, else a dict of the
    values (name/ext raw bytes) with header_sum_ok as a flag (a wrong header checksum is not None) and
    items {id: [bytes, ...]}.
    """
    header, _reason = parse_pfh(data, pfh_max, max_size)
    if header is None:
        return None
    items = {}
    for item_id, raw in header.items:
        items.setdefault(item_id, []).append(raw)
    # name and ext as the raw, space padded item bytes (the contract compares bytes)
    return dict(file_number=header.file_number, name=items[ID_NAME][0], ext=items[ID_EXT][0],
                file_size=header.file_size,
                create_time=header.create_time, modified_time=header.modified_time, seu=header.seu,
                file_type=header.file_type, body_checksum=header.body_sum, header_checksum=header.header_sum,
                body_offset=header.body_offset, header_sum_ok=header.header_sum_ok(), items=items)
