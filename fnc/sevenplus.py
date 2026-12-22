"""
7PLUS - 7-bit text coding of binary files for packet-radio mailboxes (encode and decode).

Own implementation, written only from the format description (doc-other/specs/7plus.txt, 7PLUS manual v2.1,
section "7PLUS-Theorie"); no foreign source text was used. Spec: doc/protokolle/7plus.md.

What the format description gives and this module implements:
    - character set of 216 code characters and RADIX216: 31 data bytes <-> 32 code characters
    - header line ' go_7+. 005 of 010 TEST.TXT     0010453 6488 166 (7PLUS v2.1) XXXXYZZ'
    - code lines: 2 groups of 32 code characters + PPP (line check, 3 characters) + QQ (correction check, 2)
    - footer line ' stop_7+. (TEST.P05/0A) [18398BE4] ... XXXXYZZ'
    - at most 512 code lines per part and 255 parts

NOT implemented yet: the check values PPP, QQ and XXXXYZZ. The manual only refers to the program source for
them ("Berechnung der Pruefsummen, siehe 7PLUS.C"); how to get a description is open (N114). Until then:
    - the decoder does not verify lines (FileResult.verified is False, FileResult.checks says so),
    - the encoder writes the code value 0 into all check fields, so its output is NOT readable by 7PLUS.
Two orders are not stated in the manual either and are marked ASSUMPTION below (character order inside a group
of 4, bit order of the 31 bytes); they must be confirmed together with the checks.

Safety (data from the network): sizes and part counts are bounded before anything is decoded, the file name
from the header is reduced to a plain name without any path, nothing is written to disk.
"""
import re
from dataclasses import dataclass, field

# ---------------------------------------------------------------------------------- format constants
LINE_BYTES     = 62                         # data bytes per code line (2 groups of 31)
GROUP_BYTES    = 31
GROUP_CHARS    = 32
LINE_CHARS     = 2 * GROUP_CHARS + 3 + 2     # 64 code characters + PPP + QQ = 69
MAX_LINES      = 512                        # 9-bit line number
MAX_PARTS      = 255
MAX_FILE_SIZE  = MAX_PARTS * MAX_LINES * LINE_BYTES     # 8 094 720 bytes: the most the format can carry
DEFAULT_SPLIT  = 138                        # lines per part when splitting (8556 bytes, manual: split from 8557)
PROGRAM        = b'PoPT 7plus'

# 21-29, 2B-7E, 80-90, 92, 94-FC (manual, "Zeichensatz"); value 0 = 0x21 ... ASSUMPTION: ascending order
_CODE_BYTES = bytes(list(range(0x21, 0x2A)) + list(range(0x2B, 0x7F)) + list(range(0x80, 0x91)) + [0x92] +
                    list(range(0x94, 0xFD)))
assert len(_CODE_BYTES) == 216
_VALUE = {c: v for v, c in enumerate(_CODE_BYTES)}
_ZERO = _CODE_BYTES[0:1]

_HEAD_RE = re.compile(rb'^ ?go_7\+\. +(\d{1,3}) +of +(\d{1,3}) +(\S{1,12}) +(\d{1,8}) +([0-9A-Fa-f]{1,8}) +'
                      rb'([0-9A-Fa-f]{1,3}) +\(([^)]{0,40})\) *(\S{0,7})\s*$')
_FOOT_RE = re.compile(rb'^ ?stop_7\+\. +\((\S{1,12})/([0-9A-Fa-f]{1,2})\) +\[([0-9A-Fa-f]{8})\].*$')
_NAME_OK = re.compile(r'[A-Za-z0-9_\-]')


class SevenPlusError(ValueError):
    """ malformed 7PLUS data """


# ---------------------------------------------------------------------------------- RADIX216
def encode_group(data: bytes) -> bytes:
    """ 31 bytes -> 32 code characters. Shorter data is padded with zero bytes. """
    if len(data) > GROUP_BYTES:
        raise SevenPlusError('group longer than 31 bytes')
    bits = int.from_bytes(bytes(data).ljust(GROUP_BYTES, b'\0'), 'big')   # ASSUMPTION: first byte = top bits
    out = bytearray()
    for i in range(8):
        n = (bits >> (31 * (7 - i))) & 0x7FFFFFFF
        for _ in range(4):                                  # ASSUMPTION: A1 (n mod 216) first
            n, a = divmod(n, 216)
            out.append(_CODE_BYTES[a])
    return bytes(out)


def decode_group(chars: bytes) -> bytes:
    """ 32 code characters -> 31 bytes; SevenPlusError for a character outside the set or N >= 2^31 """
    if len(chars) != GROUP_CHARS:
        raise SevenPlusError('group is not 32 characters')
    bits = 0
    for i in range(0, GROUP_CHARS, 4):
        n = 0
        for c in reversed(chars[i:i + 4]):
            v = _VALUE.get(c)
            if v is None:
                raise SevenPlusError(f'character 0x{c:02X} is not a 7PLUS code character')
            n = n * 216 + v
        if n >> 31:
            raise SevenPlusError('code group out of range')
        bits = (bits << 31) | n
    return bits.to_bytes(GROUP_BYTES, 'big')


# ---------------------------------------------------------------------------------- names
def safe_name(name) -> str:
    """ a plain file name from a header or footer: no path, no drive, no leading dot, only letters, digits, '_',
        '-' and dots between parts; at most 64 characters. Never empty. """
    if isinstance(name, (bytes, bytearray)):
        name = bytes(name).decode('latin-1')
    name = re.split(r'[/\\:]', str(name))[-1].strip()
    parts = [''.join(ch if _NAME_OK.fullmatch(ch) else '_' for ch in p) for p in name.split('.')]
    parts = [p for p in parts if p.strip('_')]
    return '.'.join(parts)[:64] or 'unnamed'


def dos_83(name: str) -> str:
    """ the 8.3 name written into the header (the manual: all systems get an MS-DOS compatible name) """
    base, _, ext = safe_name(name).upper().rpartition('.')
    if not base:
        base, ext = ext, ''
    base = base.replace('.', '_')[:8]
    return f'{base}.{ext[:3]}' if ext else base


# ---------------------------------------------------------------------------------- encoder
def encode(data: bytes, name: str, part_lines: int = DEFAULT_SPLIT, timestamp: int = 0) -> list:
    """ data -> list of part texts (bytes, lines separated by CR as on packet radio).
        part_lines: code lines per part (1..512). NOTE: check fields are not computed yet (see module doc). """
    data = bytes(data)
    if not 1 <= int(part_lines) <= MAX_LINES:
        raise SevenPlusError('part_lines must be 1..512')
    if len(data) > MAX_FILE_SIZE:
        raise SevenPlusError('file too large for 7PLUS')
    part_bytes = part_lines * LINE_BYTES
    total = max(1, -(-len(data) // part_bytes))
    if total > MAX_PARTS:
        raise SevenPlusError('more than 255 parts: use more lines per part')
    dname = dos_83(name)
    base = dname.rpartition('.')[0] or dname
    out = []
    for p in range(1, total + 1):
        chunk = data[(p - 1) * part_bytes:p * part_bytes]
        lines = [b' go_7+. %03d of %03d %-12s %07d %04X %03X (%s) %s'
                 % (p, total, dname.encode('ascii'), len(data), len(chunk), part_lines, PROGRAM, _ZERO * 7)]
        for off in range(0, len(chunk), LINE_BYTES):
            row = chunk[off:off + LINE_BYTES]
            lines.append(encode_group(row[:GROUP_BYTES]) + encode_group(row[GROUP_BYTES:]) + _ZERO * 5)
        ext = b'7PL' if total == 1 else b'P%02X' % p
        lines.append(b' stop_7+. (%s.%s/%02X) [%08X] %s' % (base.encode('ascii'), ext, total, timestamp & 0xFFFFFFFF,
                                                             _ZERO * 7))
        out.append(b'\r'.join(lines) + b'\r')
    return out


# ---------------------------------------------------------------------------------- decoder
@dataclass
class _Part:
    number: int
    total: int
    name: bytes
    length: int
    block_lines: int
    lines: list
    stop: bool
    errors: list = field(default_factory=list)


@dataclass
class FileResult:
    """ one file found in the mails. data is None unless complete. """
    name: str                       # plain name, safe to join to a directory
    size: int                       # original length from the header
    parts_total: int
    parts_found: list               # part numbers found (sorted)
    missing: list                   # part numbers missing
    complete: bool                  # all parts there, all lines decoded, size exact
    verified: bool                  # line checks verified - always False until the checks are implemented
    data: bytes = None
    errors: list = field(default_factory=list)
    checks: str = 'not verified: check sums not implemented (7PLUS.C only)'


def _to_bytes(text):
    """ mail text as bytes. A str is taken as decoded with latin-1 (lossless); if it does not fit, as cp437
        (box-drawing characters show it was decoded that way). None if neither fits. """
    if isinstance(text, (bytes, bytearray)):
        return bytes(text)
    for enc in ('latin-1', 'cp437'):
        try:
            return str(text).encode(enc)
        except UnicodeEncodeError:
            continue
    return None


def _new_part(m, limits: dict) -> _Part:
    p, t = int(m.group(1)), int(m.group(2))
    length, block = int(m.group(4)), int(m.group(6), 16)
    part = _Part(p, t, m.group(3), length, block, [], False)
    if not 1 <= p <= t <= limits['max_parts']:
        part.errors.append(f'part {p} of {t}: number outside 1..{limits["max_parts"]}')
    if length > limits['max_size']:
        part.errors.append(f'size {length} above the limit {limits["max_size"]}')
    if not 1 <= block <= MAX_LINES:
        part.errors.append(f'block size {block} lines outside 1..512')
    return part


def _split_parts(raw: bytes, limits: dict) -> list:
    """ all go_7+ ... stop_7+ blocks of one mail text; text around them is ignored """
    parts = []
    cur = None
    for line in re.split(rb'\r\n|\r|\n', raw):
        m = _HEAD_RE.match(line)
        if m is not None:                   # a new header also ends a part whose footer is missing
            cur = _new_part(m, limits)
            parts.append(cur)
            continue
        if cur is None:
            continue
        if _FOOT_RE.match(line):
            cur.stop = True
            cur = None
        elif len(cur.lines) >= MAX_LINES:
            cur.errors.append('more than 512 code lines')
            cur = None
        elif line.strip():
            cur.lines.append(line.rstrip(b' \t'))   # a line of the wrong length is reported when decoded
    return parts


def _decode_part(part: _Part, part_len: int) -> bytes:
    want = -(-part_len // LINE_BYTES)
    if len(part.lines) != want:
        raise SevenPlusError(f'part {part.number}: {len(part.lines)} code lines, expected {want}')
    out = bytearray()
    for i, line in enumerate(part.lines, 1):
        if len(line) != LINE_CHARS:
            raise SevenPlusError(f'part {part.number} line {i}: {len(line)} characters, expected {LINE_CHARS}')
        out += decode_group(line[:GROUP_CHARS]) + decode_group(line[GROUP_CHARS:2 * GROUP_CHARS])
    return bytes(out[:part_len])


def decode_mails(texts, max_size: int = MAX_FILE_SIZE, max_parts: int = MAX_PARTS, max_files: int = 256) -> list:
    """ list of mail texts (str or bytes, in any order, with any other text around) -> list of FileResult,
        one per file (name, size, part count). Writes nothing. Missing parts are listed in FileResult.missing.
        A part found twice is used once; differing copies are reported. """
    limits = {'max_size': min(int(max_size), MAX_FILE_SIZE), 'max_parts': min(int(max_parts), MAX_PARTS)}
    groups = {}
    order = []
    for text in texts:
        raw = _to_bytes(text)
        if raw is None:
            continue
        for part in _split_parts(raw, limits):
            key = (part.name.upper(), part.length, part.total, part.block_lines)
            if key not in groups:
                if len(groups) >= max_files:
                    continue
                groups[key] = {}
                order.append(key)
            groups[key].setdefault(part.number, []).append(part)
    results = []
    for key in order:
        name, length, total, block = key
        found = groups[key]
        res = FileResult(name=safe_name(name), size=length, parts_total=total, parts_found=sorted(found),
                         missing=[n for n in range(1, min(total, limits['max_parts']) + 1) if n not in found],
                         complete=False, verified=False)
        part_bytes = block * LINE_BYTES
        need = max(1, -(-length // part_bytes)) if part_bytes else 0
        if total != need:
            res.errors.append(f'{total} parts announced, size {length} with {block} lines per part needs {need}')
        chunks = {}
        for n in sorted(found):
            copies = found[n]
            if len({tuple(c.lines) for c in copies}) > 1:
                res.errors.append(f'part {n}: copies differ')
            part = copies[0]
            if part.errors:
                res.errors.extend(part.errors)
                continue
            if not part.stop:
                res.errors.append(f'part {n}: stop_7+ line missing')
            try:
                part_len = max(0, min(part_bytes, length - (n - 1) * part_bytes))
                chunks[n] = _decode_part(part, part_len)
            except SevenPlusError as e:
                res.errors.append(str(e))
        if not res.missing and not res.errors and len(chunks) == total:
            data = b''.join(chunks[n] for n in range(1, total + 1))
            if len(data) == length:
                res.data, res.complete = data, True
            else:
                res.errors.append(f'{len(data)} bytes decoded, header says {length}')
        results.append(res)
    return results
