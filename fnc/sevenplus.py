"""
7PLUS - 7-bit text coding of binary files for packet-radio mailboxes (encode and decode).

Own implementation, written only from
    - the format description in the 7PLUS manual (doc-other/specs/7plus.txt, section "7PLUS-Theorie") and
    - the clean-room description of the check values (DEV-FileTransfer/berichte/7PLUS_PRUEFSUMMEN_REINRAUM.md,
      written in own words from the behaviour of 7plus 2.25, approved by the user as N114 option A).
No foreign source text was used. Spec: doc/protokolle/7plus.md.

Format in short (details in the spec):
    - alphabet of 216 code characters (21-29, 2B-7E, 80-90, 92, 94-FC, ascending); 31 bytes <-> 32 characters
      (248-bit big-endian number, 8 values of 31 bits, each written as 4 base-216 digits, lowest first)
    - every line is 69 characters: code lines = 64 data characters + 3 inner check (14-bit check over the data,
      9-bit line number) + 2 outer check (15 bit over characters 0..66 backwards, used for 1-character repair)
    - header ' go_7+. 001 of 003 NAME.EXT     0001234 0800 020 (7PLUS v2.2) ' + B0 B1 B2 m + mini check + outer
      check; the optional long-name line '/name////...' and the footer ' stop_7+. (NAME.P01/03) [time]' alike
    - every check is R(bytes) = M(x) mod (x^16 + x^12 + x^5 + 1) over the code characters, start 0, no reflection

Safety (data from the network): sizes, part counts and repair work are bounded before anything is decoded, the
file name is reduced to a plain name without any path, nothing is written to disk. Not implemented: .err/.cor.
For callers that take mails from the network (BBS, DEV-Security review 7plus):
    - pass one RepairBudget per sender/session, so many small calls cannot add up repair work;
    - never decode in a port or BBS receive thread;
    - store files with ax25_ft.ft_rx_guard.sanitize_filename and RxFile, not with the name alone.
"""
import binascii
import re
import threading
import time
from dataclasses import dataclass, field

# ---------------------------------------------------------------------------------- format constants
LINE_BYTES     = 62                         # data bytes per code line (2 groups of 31)
GROUP_BYTES    = 31
GROUP_CHARS    = 32
DATA_CHARS     = 2 * GROUP_CHARS            # 64
LINE_CHARS     = DATA_CHARS + 3 + 2         # + inner check + outer check = 69
TEXT_CHARS     = 62                         # header/footer/long-name text before the marker block
MAX_LINES      = 512                        # 9-bit line number
MAX_PARTS      = 255
MAX_FILE_SIZE  = MAX_PARTS * MAX_LINES * LINE_BYTES     # 8 094 720 bytes: the most the format can carry
DEFAULT_SPLIT  = 138                        # lines per part when splitting (8556 bytes, manual: split from 8557)
MAX_REPAIRS    = 64                         # damaged lines a decode_mails() call tries to repair (CPU bound)
VERSION_TEXT   = b'(7PLUS v2.2)'            # 12 characters, 2 tokens; not interpreted by decoders

_CODE_BYTES = bytes(list(range(0x21, 0x2A)) + list(range(0x2B, 0x7F)) + list(range(0x80, 0x91)) + [0x92] +
                    list(range(0x94, 0xFD)))
assert len(_CODE_BYTES) == 216
_VALUE = {c: v for v, c in enumerate(_CODE_BYTES)}
_TEXT_SET = _CODE_BYTES[:-1] + b' '         # repair candidates for header/footer: FC replaced by space
_MARK = b'\xb0\xb1\xb2'
_MARK_LONG, _MARK_NONE = b'*', b'\xdb'

_FOOT_TIME = re.compile(rb'\[([0-9A-Fa-f]{1,16})\]')
_NAME_OK = re.compile(r'[A-Za-z0-9_\-]')
_WIN_RESERVED = {'CON', 'PRN', 'AUX', 'NUL', *(f'COM{i}' for i in range(1, 10)), *(f'LPT{i}' for i in range(1, 10))}


class SevenPlusError(ValueError):
    """ malformed 7PLUS data """


# ---------------------------------------------------------------------------------- check values
def r16(data: bytes) -> int:
    """ R(bytes) = M(x) mod P(x), P = 0x11021, MSB first, start 0, without the usual x^16 augmentation.
        Equal to CRC16/XMODEM of all but the last two bytes, XOR the last two bytes. """
    data = bytes(data)
    if len(data) < 2:
        return data[0] if data else 0
    return binascii.crc_hqx(data[:-2], 0) ^ (data[-2] << 8 | data[-1])


def _digits(value: int, count: int) -> bytes:
    out = bytearray()
    for _ in range(count):
        value, d = divmod(value, 216)
        out.append(_CODE_BYTES[d])
    return bytes(out)


def _number(chars: bytes):
    """ base-216 number, lowest digit first; None if a character is not in the alphabet """
    n = 0
    for c in reversed(chars):
        v = _VALUE.get(c)
        if v is None:
            return None
        n = n * 216 + v
    return n


def _outer(line67: bytes) -> bytes:
    """ 2 characters: R over characters 0..66 in reverse order, 15 bits """
    return _digits(r16(line67[66::-1]) & 0x7FFF, 2)


def _outer_ok(line: bytes) -> bool:
    return len(line) == LINE_CHARS and _number(line[67:69]) == r16(line[66::-1]) & 0x7FFF


def _inner(data64: bytes, number: int) -> bytes:
    return _digits((number & 0x1FF) << 14 | (r16(data64) & 0x3FFF), 3)


def _inner_ok(line: bytes) -> bool:
    """ data and line number intact. Only characters 0..66 count: damage in the outer check alone (also a
        missing or extra character there) does not lose the line. """
    if not LINE_CHARS - 2 <= len(line) <= LINE_CHARS + 1:
        return False
    v = _number(line[64:67])
    return v is not None and v & 0x3FFF == r16(line[:64]) & 0x3FFF


def _mini_ok(line: bytes) -> bool:
    """ mini check of header, long-name line and footer: A[R(line up to and with the marker) mod 216] """
    p = line.find(_MARK[:2])
    if p < 0 or p + 4 >= len(line):
        return False
    return _VALUE.get(line[p + 4]) == r16(line[:p + 4]) % 216


def _text_line(text: bytes, mark: bytes, pad: bytes = b' ') -> bytes:
    """ header/long-name/footer line: text padded to 62, marker block, mini check, outer check """
    head = text[:TEXT_CHARS].ljust(TEXT_CHARS, pad) + _MARK + mark
    head += _CODE_BYTES[r16(head) % 216:r16(head) % 216 + 1]
    return head + _outer(head)


def _repair(line: bytes, accept, charset: bytes = _CODE_BYTES):
    """ one substituted, missing or extra character (line length 69, 68, 70): the first candidate whose outer
        check and own check (accept) both pass, searched from the end as 7plus does; None if there is none """
    n = len(line)
    if n == LINE_CHARS:
        cands = (line[:j] + bytes((c,)) + line[j + 1:] for j in range(66, -1, -1) for c in charset if c != line[j])
    elif n == LINE_CHARS - 1:
        cands = (line[:j] + bytes((c,)) + line[j:] for j in range(66, -1, -1) for c in charset)
    elif n == LINE_CHARS + 1:
        cands = (line[:j] + line[j + 1:] for j in range(67, -1, -1))
    else:
        return None
    for cand in cands:
        if _outer_ok(cand) and accept(cand):
            return cand
    return None


# ---------------------------------------------------------------------------------- RADIX216
def encode_group(data: bytes) -> bytes:
    """ 31 bytes -> 32 code characters. Shorter data is padded with zero bytes. """
    if len(data) > GROUP_BYTES:
        raise SevenPlusError('group longer than 31 bytes')
    bits = int.from_bytes(bytes(data).ljust(GROUP_BYTES, b'\0'), 'big')
    return b''.join(_digits((bits >> (31 * (7 - i))) & 0x7FFFFFFF, 4) for i in range(8))


def decode_group(chars: bytes) -> bytes:
    """ 32 code characters -> 31 bytes; SevenPlusError for a character outside the set or N >= 2^31 """
    if len(chars) != GROUP_CHARS:
        raise SevenPlusError('group is not 32 characters')
    bits = 0
    for i in range(0, GROUP_CHARS, 4):
        n = _number(chars[i:i + 4])
        if n is None:
            raise SevenPlusError('character is not a 7PLUS code character')
        if n >> 31:
            raise SevenPlusError('code group out of range')
        bits = (bits << 31) | n
    return bits.to_bytes(GROUP_BYTES, 'big')


def code_line(data62: bytes, number: int) -> bytes:
    """ one 69-character code line for up to 62 bytes (padded with zero bytes) and line number 0..511 """
    data62 = bytes(data62).ljust(LINE_BYTES, b'\0')
    body = encode_group(data62[:GROUP_BYTES]) + encode_group(data62[GROUP_BYTES:])
    body += _inner(body, number)
    return body + _outer(body)


# ---------------------------------------------------------------------------------- names
def safe_name(name) -> str:
    """ a plain file name from a header or long-name line: no path, no drive, no leading dot, only letters,
        digits, '_', '-' and dots between parts; at most 64 characters. Never empty. """
    if isinstance(name, (bytes, bytearray)):
        name = bytes(name).decode('latin-1')
    name = re.split(r'[/\\:]', str(name))[-1].strip()
    parts = [''.join(ch if _NAME_OK.fullmatch(ch) else '_' for ch in p) for p in name.split('.')]
    parts = [p for p in parts if p.strip('_')]
    if parts and parts[0].upper() in _WIN_RESERVED:
        parts[0] = '_' + parts[0]           # CON, NUL, COM1 ... (also with an extension)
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
    """ data -> list of part texts (bytes; lines end with CR as on packet radio).
        part_lines: code lines per part (1..512). timestamp: MS-DOS packed date/time for the footer.
        A name that does not fit 8.3 is sent in a long-name line (part 1). """
    data = bytes(data)
    if not 1 <= int(part_lines) <= MAX_LINES:
        raise SevenPlusError('part_lines must be 1..512')
    if not 0 < len(data) <= MAX_FILE_SIZE:
        raise SevenPlusError('7PLUS needs 1 .. 8 094 720 bytes')
    part_bytes = part_lines * LINE_BYTES
    total = -(-len(data) // part_bytes)
    if total > MAX_PARTS:
        raise SevenPlusError('more than 255 parts: use more lines per part')
    dname = dos_83(name)
    long_name = safe_name(name)[:60]
    with_long = long_name != dname
    base = (dname.rpartition('.')[0] or dname).encode('ascii')
    out = []
    for p in range(1, total + 1):
        chunk = data[(p - 1) * part_bytes:p * part_bytes]
        rows = -(-len(chunk) // LINE_BYTES)
        text = b' go_7+. %03d of %03d %-12s %07d %04X %03X %s ' % (p, total, dname.encode('ascii'), len(data),
                                                                  (64 * rows) & 0xFFFF, part_lines, VERSION_TEXT)
        lines = [_text_line(text, _MARK_LONG if with_long and p == 1 else _MARK_NONE)]
        if with_long and p == 1:
            lines.append(_text_line(b'/' + long_name.encode('ascii') + b'/', _MARK_LONG, pad=b'/'))
        lines += [code_line(chunk[i * LINE_BYTES:(i + 1) * LINE_BYTES], i) for i in range(rows)]
        ext = b'7PL' if total == 1 else b'P%02X/%02X' % (p, total)
        lines.append(_text_line(b' stop_7+. (%s.%s) [%X]' % (base, ext, timestamp & 0xFFFFFFFF), _MARK_NONE))
        out.append(b'\r'.join(lines) + b'\r')
    return out


# ---------------------------------------------------------------------------------- decoder
@dataclass
class _Part:
    number: int
    total: int
    name: bytes
    size: int
    block: int
    long: bool = False                              # header marker '*': a long-name line follows (part 1)
    long_name: bytes = None
    lines: dict = field(default_factory=dict)       # line number -> 62 bytes
    bad: int = 0                                    # lines that failed the checks, also after repair
    repaired: int = 0
    stop: bool = False
    timestamp: int = None
    errors: list = field(default_factory=list)

    def rows(self) -> int:
        """ code lines this part must have """
        part_bytes = self.block * LINE_BYTES
        return max(0, -(-min(part_bytes, self.size - (self.number - 1) * part_bytes) // LINE_BYTES))


@dataclass
class FileResult:
    """ one file found in the mails. data is None unless complete. """
    name: str                       # plain name, safe to join to a directory (long name if one was sent)
    size: int                       # original length from the header
    parts_total: int
    parts_found: list               # part numbers found (sorted)
    missing: list                   # part numbers missing
    missing_lines: dict             # part number -> line numbers (0-based) missing or damaged in a found part
    complete: bool                  # all parts and lines there and checked
    verified: bool                  # every line used passed the 7PLUS checks (True when complete)
    data: bytes = None
    name83: str = ''                # the 8.3 name of the header
    timestamp: int = None           # MS-DOS date/time from a checked footer
    repaired: int = 0               # lines repaired (one character)
    errors: list = field(default_factory=list)
    warnings: list = field(default_factory=list)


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


class _Budget:
    """ repairs of one decode_mails() call """
    def __init__(self, n, shared=None):
        self.left = n
        self._shared = shared

    def take(self) -> bool:
        if self.left <= 0 or (self._shared is not None and not self._shared.take()):
            return False
        self.left -= 1
        return True


class RepairBudget:
    """ repairs allowed for one source (sender, session) across decode_mails() calls: at most per_window repairs
        per window_s seconds (token bucket, refilled evenly). Thread-safe. One object per sender, kept by the
        caller (DEV-Security review 7plus, MUSS). """
    def __init__(self, per_window: int = MAX_REPAIRS, window_s: float = 600.0, clock=time.monotonic):
        self._cap = max(0, int(per_window))
        self._rate = self._cap / max(1.0, float(window_s))
        self._tokens = float(self._cap)
        self._clock = clock
        self._t = clock()
        self._lock = threading.Lock()

    def take(self) -> bool:
        with self._lock:
            now = self._clock()
            self._tokens = min(float(self._cap), self._tokens + (now - self._t) * self._rate)
            self._t = now
            if self._tokens < 1.0:
                return False
            self._tokens -= 1.0
            return True


def _checked(line: bytes, accept, budget: _Budget, charset=_CODE_BYTES):
    """ (line, repaired) if the line passes, or passes after a 1-character repair; (None, False) otherwise """
    if accept(line):
        return line, False
    if LINE_CHARS - 1 <= len(line) <= LINE_CHARS + 1 and budget.take():
        fixed = _repair(line, accept, charset)
        if fixed is not None:
            return fixed, True
    return None, False


def _is_head(line) -> bool:
    return line.lstrip(b' ').startswith(b'go_7+.')


def _is_foot(line) -> bool:
    return line.lstrip(b' ').startswith(b'stop_7+.')


def _parse_head(line: bytes, limits: dict, budget):
    """ _Part from a header line, or None if it is not a valid header (mini check fails, fields wrong).
        budget None: no repair. """
    if budget is None:
        good, _rep = (line, False) if _mini_ok(line) else (None, False)
    else:
        good, _rep = _checked(line, _mini_ok, budget, _TEXT_SET)
    if good is None:
        return None
    p = good.find(_MARK[:2])
    tok = good[:p].split()
    if len(tok) < 8 or tok[0] != b'go_7+.' or tok[2] != b'of':
        return None
    part, total, name, size, block = tok[1], tok[3], tok[4], tok[5], tok[7]
    if not (re.fullmatch(rb'[0-9]{1,3}', part) and re.fullmatch(rb'[0-9]{1,3}', total) and
            re.fullmatch(rb'[0-9]{1,9}', size) and re.fullmatch(rb'[0-9A-Fa-f]{1,3}', block)):
        return None
    res = _Part(int(part), int(total), name, int(size), int(block, 16))
    res.repaired = int(_rep)
    res.long = good[p + 3:p + 4] == _MARK_LONG
    if not 1 <= res.number <= res.total <= limits['max_parts']:
        res.errors.append(f'part {res.number} of {res.total}: number outside 1..{limits["max_parts"]}')
    if not 1 <= res.size <= limits['max_size']:
        res.errors.append(f'size {res.size} outside 1..{limits["max_size"]}')
    if not 1 <= res.block <= MAX_LINES:
        res.errors.append(f'block size {res.block} lines outside 1..512')
    return res


def _take_long_name(cur, line: bytes, budget: _Budget):
    good, rep = _checked(line, _mini_ok, budget, _TEXT_SET)
    if good is not None:
        cur.long_name = good[1:good.find(_MARK[:2])].split(b'/')[0][:60]
        cur.repaired += int(rep)


def _split_parts(raw: bytes, limits: dict, budget: _Budget) -> list:
    """ all go_7+ ... stop_7+ blocks of one mail text; text around them is ignored """
    parts = []
    cur = None
    expect_long = False
    pending = None                          # damaged header: repaired only when a good code line follows
    pending_long = None                     # the long-name line right after a damaged header (spec 3.2 step 4)
    for line in re.split(rb'\r\n|\r|\n', raw):
        if _is_head(line):
            head = _parse_head(line, limits, None)
            pending = None
            pending_long = None
            if head is None:
                cur = None
                if LINE_CHARS - 1 <= len(line) <= LINE_CHARS + 1:
                    pending = line
            else:                           # a new header also ends a part whose footer is missing
                cur = head
                parts.append(cur)
                expect_long = cur.long and cur.number == 1
            continue
        if cur is None:
            if pending is not None and pending_long is None and line.startswith(b'/') and not _inner_ok(line):
                pending_long = line         # kept until the header is repaired (it comes before the code lines)
                continue
            if pending is None or not _inner_ok(line):
                continue
            cur = _parse_head(pending, limits, budget)      # a real part follows: now the repair is worth it
            pending = None
            long_line, pending_long = pending_long, None
            if cur is None:
                continue
            parts.append(cur)
            expect_long = False
            if long_line is not None and cur.long and cur.number == 1:
                _take_long_name(cur, long_line, budget)
        if _is_foot(line):
            good, rep = _checked(line, _mini_ok, budget, _TEXT_SET)
            cur.stop = True
            cur.repaired += int(rep)
            if good is not None:
                m = _FOOT_TIME.search(good)
                cur.timestamp = int(m.group(1), 16) & 0xFFFFFFFF if m else None
            cur = None
            continue
        if expect_long:
            expect_long = False
            if line.startswith(b'/'):
                _take_long_name(cur, line, budget)
                continue
        if not LINE_CHARS - 1 <= len(line) <= LINE_CHARS + 1:
            continue                        # not a code line (BBS text, empty line)
        good, rep = _checked(line, _inner_ok, budget)
        if good is None:
            cur.bad += 1
            continue
        n = _number(good[64:67]) >> 14
        if n >= cur.rows() or n in cur.lines:
            if n >= cur.rows():
                cur.bad += 1
            continue
        try:
            cur.lines[n] = decode_group(good[:GROUP_CHARS]) + decode_group(good[GROUP_CHARS:DATA_CHARS])
        except SevenPlusError:
            cur.bad += 1
            continue
        cur.repaired += int(rep)
    return parts


def decode_mails(texts, max_size: int = MAX_FILE_SIZE, max_parts: int = MAX_PARTS, max_files: int = 256,
                 max_repairs: int = MAX_REPAIRS, budget: RepairBudget = None) -> list:
    """ list of mail texts (str or bytes, in any order, with any other text around) -> list of FileResult,
        one per file (8.3 name, size, part count, lines per part, footer time). Writes nothing.
        Lines of the same part from several mails complement each other; missing parts and lines are listed.
        Two versions of a file (same name and size, other footer time) are never mixed (Testwache 7P-1).
        budget: the RepairBudget of the sender; repairs need a token from it and from max_repairs. """
    limits = {'max_size': min(int(max_size), MAX_FILE_SIZE), 'max_parts': min(int(max_parts), MAX_PARTS)}
    budget = _Budget(int(max_repairs), budget)
    parts = []
    for text in texts:
        raw = _to_bytes(text)
        if raw is not None:
            parts.extend(_split_parts(raw, limits, budget))
    times = {}                                  # file key -> footer times seen
    for part in parts:
        if part.timestamp is not None:
            times.setdefault((part.name.upper(), part.size, part.total, part.block), set()).add(part.timestamp)
    groups = {}
    order = []
    for part in parts:
        base = (part.name.upper(), part.size, part.total, part.block)
        stamp = part.timestamp
        if stamp is None and len(times.get(base, ())) == 1:
            stamp = next(iter(times[base]))     # part without a (checked) footer: the only version there is
        key = base + (stamp,)
        if key not in groups:
            if len(groups) >= max_files:
                continue
            groups[key] = {}
            order.append(key)
        groups[key].setdefault(part.number, []).append(part)
    return [_result(key, groups[key], limits, len(times.get(key[:4], ())) > 1) for key in order]


def _result(key, found: dict, limits: dict, versions: bool) -> FileResult:
    name, size, total, block, _stamp = key
    long_name = next((c.long_name for n in sorted(found) for c in found[n] if c.long_name), None)
    long_name = safe_name(long_name) if long_name else 'unnamed'
    res = FileResult(name=long_name if long_name != 'unnamed' else safe_name(name), name83=safe_name(name),
                     size=size, parts_total=total, parts_found=sorted(found), missing_lines={}, complete=False,
                     verified=False,
                     missing=[n for n in range(1, min(total, limits['max_parts']) + 1) if n not in found])
    if versions:
        res.warnings.append('several versions of this file (other footer times); kept apart')
    need = -(-size // (block * LINE_BYTES)) if block and size > 0 else 0
    if need and total != need:
        res.errors.append(f'{total} parts announced, size {size} with {block} lines per part needs {need}')
    chunks = {}
    for n in sorted(found):
        copies = found[n]
        errors = [e for c in copies for e in c.errors]
        if errors:
            res.errors.extend(dict.fromkeys(errors))
            continue
        lines = {}
        clash = set()
        for c in copies:                    # several copies of a part complement each other
            for i, d in c.lines.items():
                if lines.setdefault(i, d) != d:
                    clash.add(i)
        if clash:                           # same line number, other content: never mix two versions
            res.errors.append(f'part {n}: copies differ in lines {sorted(clash)[:10]}')
            continue
        res.repaired += sum(c.repaired for c in copies)
        if not any(c.stop for c in copies):
            res.warnings.append(f'part {n}: stop_7+ line missing')
        if res.timestamp is None:
            res.timestamp = next((c.timestamp for c in copies if c.timestamp is not None), None)
        rows = copies[0].rows()
        gone = [i for i in range(rows) if i not in lines]
        if gone:
            res.missing_lines[n] = gone
            continue
        part_len = min(block * LINE_BYTES, size - (n - 1) * block * LINE_BYTES)
        chunks[n] = b''.join(lines[i] for i in range(rows))[:part_len]
    if not res.missing and not res.errors and not res.missing_lines and len(chunks) == total:
        data = b''.join(chunks[n] for n in range(1, total + 1))
        if len(data) == size:
            res.data, res.complete, res.verified = data, True, True
        else:
            res.errors.append(f'{len(data)} bytes decoded, header says {size}')
    return res
