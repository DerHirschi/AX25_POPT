"""UDS1 codec (A3 S1): the wire format of the user DB sync, doc/protokolle/userdb_sync.md section 2.

Tk-free, stdlib only, no UserDB access (merge.py does the field checks and the rank rule).

    header  UDS1 <kind> <from> <base-ts base 36> <k=v ...> [s=<11 base64url>] LF      always plain text
    body    one line per record, see encode_line(); per part the shortest of raw, raw deflate with dictionary 1
            (z=1) and raw deflate without dictionary (z=2) - ' z=<m>' counted (S3, extremely data saving)

decode() is strict on the message (version, header, signature, size, decompression, record count: UDSError, nothing
is used) and lenient on single lines (a broken line or field is skipped and counted, the rest is used).
"""
import base64
import hashlib
import hmac
import re
import zlib
from typing import Dict, List, NamedTuple, Optional, Tuple

from prp.prp_const import PRP_FEND, PRP_FESC, PRP_FRAME_OVERHEAD, PRP_USERDB_SYNC_WIRE_MAX

VERSION = 'UDS1'
KINDS = ('DATA', 'REQ', 'SUM', 'FILE', 'NAK')
RECORD_KINDS = ('DATA', 'FILE')

# field code -> user DB key (userdb_meta.FIELDS); fixed, extended only by appending. E/I are reserved:
# E-mail and info only with a release per partner (later). Unknown codes are ignored.
CODES = {'N': 'name', 'Q': 'qth', 'L': 'loc', 'Z': 'zip', 'D': 'land', 'H': 'home_bbs', 'W': 'http',
         'T': 'typ', 'S': 'software',
         'A': 'axip_reported',          # PRIO 122 S2 (bbs_netx.md 2.5): appended; only the sender's own record
         'G': 'heard_reported'}         # PRIO 122 S3a: last heard YYMMDD, infrastructure only (rule I), first hop
KEYS = {v: k for k, v in CODES.items()}
RESERVED_CODES = frozenset('EI')
RANKS = 'MUWCFRBAKI'                # = userdb_meta.RANKS (kept here so the codec needs no UserDB import)

MAX_RECORDS = 500                   # per DATA message (all its parts)
MAX_BODY = 64 * 1024                # decompressed body per DATA message (all its parts)
MAX_PART = PRP_USERDB_SYNC_WIRE_MAX # bytes ON THE LINE per part, PRP frame counted (encode_parts, 2048)
MAX_DATA_WIRE = 4096                # decode: a DATA/REQ/... message on the wire (one record always fits)
MAX_PARTS = 64                      # parts of one DATA answer (500 records fit in far fewer)
MAX_LINE_PARTS = 32                 # TAB pieces per record line (9 fields + metas); more = broken line
FILE_MAX_RECORDS = 5000             # case (b): one file holds a whole BBS user list
FILE_MAX_BODY = 256 * 1024
FILE_MAX_WIRE = 64 * 1024
MAX_HEADER = 512
MAX_VALUE = 256                     # codec limit; the real limits per field are in userdb_meta.FIELDS
MAX_HOPS = 15
REV_STEP_MAX = 100000               # r=<from>-<to>: to at most from - 1 + this (3.1, range check)
REV_MAX = 2 ** 31 - 1
SIG_BYTES = 8                       # of HMAC-SHA256, sent as base64url without padding (S3, 11 characters)
SIG_LEN = 11

# Preset dictionary 1 for raw deflate: frequent pieces of UDS1 bodies (own text, no foreign tables). Never change
# it: a new content needs a new id. zlib prefers matches near the end, so the most frequent pieces come last.
DICTS = {
    1: (b'\tTAPRS-IGATE\tTAPRS-DIGI\tTDIGI\tTCONVERS\tTGATEWAY\tTOTHER\tTWX\tTBEACON\tTSYS-BBS'
        b'\tSPoPT-2.\tSLinBPQ\tSTNN\tSXNET\tSFBB\tSOpenBCM\tSJNOS\tSDireWolf'
        b'\tDDeutschland\tDDEU\tDAustria\tDOE\tDSchweiz\tDHB9\tDNetherlands\tDPA\tDBelgium\tDON'
        b'\tLJO\tLJN\tLJP\tLIO\tLIN\tQ\tN\tZ\tW\thttps://\thttp://www.'
        b'.DEU.EU\t.AUT.EU\t.CHE.EU\t.NLD.EU\t.BEL.EU\t.EU\tH@\t.#\tTNODE\tTBBS\tTSYSOP\t@'),
}
# Dictionary 3 (R67, spec 2.4): generic first names and parts of place names (own lists, never taken from a user
# database), then dictionary 1 unchanged - its pieces stay nearest to the data. Never change it.
DICTS[3] = (b'Bad Sankt Neu Alt Ober Unter Gross Klein dorf heim hausen berg burg feld stadt kirchen bach au '
            b'ingen hagen rode furt\tNAndreas\tNAnna\tNBernd\tNChristian\tNClaudia\tNDaniel\tNDieter\tNFrank'
            b'\tNGabi\tNHans\tNHeinz\tNHelmut\tNJan\tNJens\tNJ\xc3\xb6rg\tNJ\xc3\xbcrgen\tNKarin\tNKlaus\tNLars'
            b'\tNManfred\tNMarco\tNMarkus\tNMartin\tNMatthias\tNMichael\tNMonika\tNNorbert\tNOlaf\tNPeter'
            b'\tNPetra\tNRainer\tNRalf\tNReinhard\tNRolf\tNSabine\tNSebastian\tNStefan\tNThomas\tNTorsten'
            b'\tNUwe\tNWerner\tNWolfgang\tNG\xc3\xbcnter\tNGerhard\tNHorst\tNHolger\tNDirk\tNKurt' + DICTS[1])

# z=<method> of a compressed body (S3): raw deflate with the preset dictionary 1, or without one. Fixed and
# versioned like DICTS: a new method gets a new id; an unknown id refuses the message ('dictionary').
ZMETHODS = {'1': DICTS[1], '2': b'', '3': DICTS[3]}
SEND_METHODS = ('1', '2')           # z=3 only towards a partner that knows it (z3=True, spec 2.4)
# z=3 is signed only, and its HMAC takes the hash of dictionary 3 as well (not on the line): a receiver with
# another dictionary 3 refuses the message before it inflates anything (SECURITY>USERDB-40 V2')
Z3_SIGN_EXTRA = hashlib.sha256(DICTS[3]).digest()


def _signed_part(header: bytes, body: bytes, params: Dict[str, str]) -> bytes:
    return header + b'\n' + (Z3_SIGN_EXTRA if params.get('z') == '3' else b'') + body

# R73 (Testwache RE-DOLLAR): fullmatch only - a '$' at the end lets a trailing '\n' through
_CALL_RE = re.compile(r'[A-Z0-9]{2,6}(-([0-9]|1[0-5]))?')
_PARAM_RE = re.compile(r'([a-z]{1,8})=([\x21-\x7e]{0,300})')
_META_RE = re.compile(r'@(-?[0-9a-z]{1,8})([A-Z])(?:\^([0-9]{1,2}))?(?:/([A-Z0-9]{2,6}(?:-[0-9]{1,2})?))?')
_B36 = '0123456789abcdefghijklmnopqrstuvwxyz'


class UDSError(ValueError):
    """ The whole message is unusable; reason is a short word for logs and NAK (no text from the message). """

    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


class Field(NamedTuple):
    key: str            # user DB key (CODES values)
    value: str          # '' = cleared by the originator
    ts: int             # Unix seconds UTC (absolute after decode)
    src: str            # rank letter
    hops: int = 0
    origin: str = ''    # station that recorded the value; '' = the sender


class Record(NamedTuple):
    call: str
    fields: Tuple[Field, ...]


class Message(NamedTuple):
    kind: str
    sender: str
    base_ts: int
    params: Dict[str, str]
    records: Tuple[Record, ...] = ()
    skipped: int = 0            # lines or fields left out (broken), see decode()
    signed: bool = False        # a valid signature was checked
    body_len: int = 0           # decompressed body bytes (PartCollector sums them up)

    def param_int(self, name: str, default: int = 0) -> int:
        value = self.params.get(name, '')
        return int(value) if value.isdigit() and len(value) <= 12 else default


# ---------------------------------------------------------------- small pieces

def valid_call(call) -> bool:
    return isinstance(call, str) and bool(_CALL_RE.fullmatch(call))


def to36(number: int) -> str:
    if number < 0:
        return '-' + to36(-number)
    out = ''
    while True:
        number, rest = divmod(number, 36)
        out = _B36[rest] + out
        if not number:
            return out


def from36(text: str) -> int:
    neg = text.startswith('-')
    value = int(text[1:] if neg else text, 36)
    return -value if neg else value


def clean_value(value) -> str:
    """ One line without TAB/CR/LF and control characters, at most MAX_VALUE characters. """
    text = '' if value is None else str(value)
    text = ''.join(ch if ch.isprintable() else ' ' for ch in text)
    return ' '.join(text.split())[:MAX_VALUE]


def sign(key: bytes, signed_part: bytes) -> str:
    digest = hmac.new(key, signed_part, hashlib.sha256).digest()[:SIG_BYTES]
    return base64.urlsafe_b64encode(digest).decode('ascii').rstrip('=')


# ---------------------------------------------------------------- encode

TS_STEP = 60            # S3: times travel in whole minutes (KOORDINATION 25.12., userdb_meta.TS_RESOLUTION)


def encode_line(record: Record, sender: str, base_ts: int, chain: Optional[list] = None) -> str:
    """ CALL TAB @<dt36><src>[^hops][/origin] TAB <K><value> ...; a new @ only when the meta changes.
        dt (S3): minutes since the time of the @ before it in the message - chain = [minute] carries it from
        line to line (encode() keeps one per message); the first @ counts from the base minute. """
    chain = [int(base_ts) // TS_STEP] if chain is None else chain
    parts = [record.call]
    last = None
    for f in record.fields:
        code = KEYS.get(f.key)
        if code is None or f.src not in RANKS:
            continue
        origin = '' if f.origin in ('', sender) else f.origin
        hops = min(max(int(f.hops), 0), MAX_HOPS)
        minute = int(f.ts) // TS_STEP
        if (minute, f.src, hops, origin) != last:
            parts.append('@' + to36(minute - chain[0]) + f.src + (f'^{hops}' if hops else '')
                         + (f'/{origin}' if origin else ''))
            last = (minute, f.src, hops, origin)
            chain[0] = minute
        value = clean_value(f.value)
        if code == 'H' and value.startswith(record.call + '@'):
            value = value[len(record.call):]            # '@BBS...' = the call of this record
        parts.append(code + value)
    return '\t'.join(parts)


def _header(kind: str, sender: str, base_ts: int, params: Dict[str, str]) -> str:
    if kind not in KINDS:
        raise ValueError('kind')
    if not valid_call(sender):
        raise ValueError('sender')
    if int(base_ts) < 0:
        raise ValueError('base_ts')
    words = [VERSION, kind, sender, to36(int(base_ts))]
    for name, value in params.items():
        token = f'{name}={value}'
        if name == 's' or not _PARAM_RE.fullmatch(token):
            raise ValueError('param')
        words.append(token)
    return ' '.join(words)


def encode(kind: str, sender: str, base_ts: int, params: Optional[Dict[str, str]] = None, records=(),
           key: Optional[bytes] = None, compress: bool = True, z3: bool = False) -> bytes:
    """ One message (one part). params without s/z/k/n (set here). key: HMAC key of the partner, None = unsigned. """
    params = dict(params or {})
    body = b''
    if kind in RECORD_KINDS:
        chain = [int(base_ts) // TS_STEP]
        lines = [encode_line(r, sender, base_ts, chain) for r in records]
        lines = [line for line in lines if '\t' in line]
        body = ''.join(line + '\n' for line in lines).encode('utf-8')
        if compress and body:
            best, method = body, ''                 # the shortest of raw and each method, ' z=<m>' counted
            for zid in SEND_METHODS + (('3',) if z3 and key else ()):      # z=3 signed only (V1)
                zdict = ZMETHODS[zid]
                comp = (zlib.compressobj(9, zlib.DEFLATED, -15, 9, zlib.Z_DEFAULT_STRATEGY, zdict) if zdict
                        else zlib.compressobj(9, zlib.DEFLATED, -15, 9))
                packed = comp.compress(body) + comp.flush()
                if len(packed) + len(' z=') + len(zid) < len(best) + (len(' z=') + len(method) if method else 0):
                    best, method = packed, zid
            if method:
                body = best
                params['z'] = method
    elif records:
        raise ValueError('records')
    params.pop('n', None)
    header = _header(kind, sender, base_ts, params)
    if key:
        header += ' s=' + sign(key, _signed_part(header.encode('ascii'), body, params))
    return header.encode('ascii') + b'\n' + body


def prp_wire_len(payload: bytes) -> int:
    """ bytes of the OPT 29 frame on the line for this message: DEV-PRP's prp_wire_len, from the constants of
        prp_const only (prp_userdb_sync itself imports the hub - no cycle) """
    data = bytes(payload or b'')
    return PRP_FRAME_OVERHEAD + len(data) + data.count(PRP_FEND) + data.count(PRP_FESC)


def encode_parts(kind: str, sender: str, base_ts: int, params: Dict[str, str], records,
                 key: Optional[bytes] = None, max_part: int = MAX_PART, z3: bool = False) -> List[bytes]:
    """ DATA in parts with p=<i>/<total>, each at most max_part bytes ON THE LINE: prp_wire_len, PRP frame
        and escapes counted (KOORDINATION 25.12.). A single record that does not fit alone still goes in a
        part of its own. """
    # newest first: the minute steps between the lines stay small (S3, extremely data saving)
    records = sorted(records, key=lambda r: -max((int(f.ts) for f in r.fields), default=0))
    done: List[list] = []
    start = 0
    while start < len(records):
        # largest k with a part of records[start:start + k] <= max_part (binary search, at least 1)
        low, high = 1, len(records) - start
        while low < high:
            mid = (low + high + 1) // 2
            wire = encode(kind, sender, base_ts, dict(params, p='9999/9999'), records[start:start + mid], key,
                          z3=z3)
            if prp_wire_len(wire) <= max_part:
                low = mid
            else:
                high = mid - 1
        done.append(records[start:start + low])
        start += low
    if not done:
        done.append([])
    total = len(done)
    if total == 1:                                  # p= only when there are parts (S3: no p=1/1)
        return [encode(kind, sender, base_ts, dict(params), done[0], key, z3=z3)]
    return [encode(kind, sender, base_ts, dict(params, p=f'{i}/{total}'), group, key, z3=z3)
            for i, group in enumerate(done, 1)]


# ---------------------------------------------------------------- decode

def _parse_header(line: bytes) -> Tuple[str, str, int, Dict[str, str], str, bytes]:
    if len(line) > MAX_HEADER:
        raise UDSError('header')
    try:
        text = line.decode('ascii')
    except UnicodeDecodeError:
        raise UDSError('header')
    words = text.split(' ')
    if not words or words[0] != VERSION:
        raise UDSError('version' if words and words[0].startswith('UDS') else 'header')
    if len(words) < 4 or words[1] not in KINDS or not valid_call(words[2]) \
            or not re.fullmatch(r'[0-9a-z]{1,8}', words[3]):
        raise UDSError('header')
    params: Dict[str, str] = {}
    sig = ''
    for pos, word in enumerate(words[4:], 4):
        m = _PARAM_RE.fullmatch(word)
        if not m or m.group(1) in params:
            raise UDSError('header')
        if m.group(1) == 's':
            if pos != len(words) - 1 or not re.fullmatch(r'[A-Za-z0-9_-]{%d}' % SIG_LEN, m.group(2)):
                raise UDSError('header')
            sig = m.group(2)
            continue
        params[m.group(1)] = m.group(2)
    signed_header = line[:line.rfind(b' s=')] if sig else line
    return words[1], words[2], int(words[3], 36), params, sig, signed_header


def _inflate(body: bytes, params: Dict[str, str], max_body: int) -> bytes:
    if 'z' not in params:
        if len(body) > max_body:
            raise UDSError('size')
        return body
    zdict = ZMETHODS.get(params['z'])
    if zdict is None:
        raise UDSError('dictionary')
    try:
        d = zlib.decompressobj(-15, zdict) if zdict else zlib.decompressobj(-15)
        out = d.decompress(body, max_body + 1)
    except zlib.error:
        raise UDSError('inflate')
    if len(out) > max_body or d.unconsumed_tail:
        raise UDSError('size')
    if not d.eof or d.unused_data:
        raise UDSError('inflate')
    return out


def decode_line(line: str, sender: str, base_ts: int, chain: Optional[list] = None) -> Tuple[Optional[Record], int]:
    """ (record or None, number of fields left out). Unknown and reserved codes are ignored (not counted).
        chain = [minute] as in encode_line(); a broken @ does not move it. """
    chain = [int(base_ts) // TS_STEP] if chain is None else chain
    parts = line.split('\t', MAX_LINE_PARTS)
    call = parts[0]
    if len(parts) > MAX_LINE_PARTS or not valid_call(call):
        return None, 1                                  # SECURITY>USERDB-3 MUSS-1a: bounded work per line
    fields: List[Field] = []
    seen = set()
    meta = None
    skipped = 0
    for part in parts[1:]:
        if part.startswith('@'):
            m = _META_RE.fullmatch(part)
            meta = None
            if not m or m.group(2) not in RANKS:
                skipped += 1
                continue
            hops = int(m.group(3) or 0)
            origin = m.group(4) or sender
            if hops > MAX_HOPS or not valid_call(origin):
                skipped += 1
                continue
            minute = chain[0] + from36(m.group(1))
            chain[0] = minute
            meta = (minute * TS_STEP, m.group(2), hops, origin)
            continue
        if not part:
            continue
        code, value = part[0], part[1:]
        key = CODES.get(code)
        if key is None:
            continue                                    # unknown or reserved code: ignored
        if code in seen:
            skipped += 1                                # a field code counts once per record (spec 5.1) -
            continue                                    # also when its first one was broken (U1)
        seen.add(code)
        if meta is None or len(value) > MAX_VALUE or value != clean_value(value):
            skipped += 1
            continue
        if code == 'H' and value.startswith('@'):
            value = call + value
        fields.append(Field(key, value, meta[0], meta[1], meta[2], meta[3]))
    return Record(call, tuple(fields)), skipped


def decode(data: bytes, key: Optional[bytes] = None, need_signature: bool = False) -> Message:
    """ Raises UDSError for an unusable message. key given: a signature must be there and match.
        need_signature without key: always UDSError('signature') (nothing to check with). """
    if not isinstance(data, (bytes, bytearray)):
        raise UDSError('header')
    data = bytes(data)
    end = data.find(b'\n')
    if end < 0:
        raise UDSError('header')
    kind, sender, base_ts, params, sig, signed_header = _parse_header(data[:end])
    body = data[end + 1:]
    is_file = kind == 'FILE'
    if len(data) > (FILE_MAX_WIRE if is_file else MAX_DATA_WIRE):
        raise UDSError('size')                          # SECURITY>USERDB-3 MUSS-1c
    signed = False
    z3 = params.get('z') == '3'
    if key or need_signature or z3:
        if not key or not sig or not hmac.compare_digest(sig, sign(key, _signed_part(signed_header, body, params))):
            # z=3 with a key and a signature that does not fit: another dictionary 3 or a forged frame, told
            # apart by nobody - 'dictionary' (NAK, the sender falls back to z=1/z=2; SECURITY>USERDB-40 V3)
            raise UDSError('dictionary' if z3 and key and sig else 'signature')
        signed = True
    if kind not in RECORD_KINDS:
        if body:
            raise UDSError('body')
        return Message(kind, sender, base_ts, params, (), 0, signed)
    text = _inflate(body, params, FILE_MAX_BODY if is_file else MAX_BODY)
    lines = [line for line in text.split(b'\n') if line]
    if len(lines) > (FILE_MAX_RECORDS if is_file else MAX_RECORDS):
        raise UDSError('records')
    if 'n' in params and params['n'] != str(len(lines)):
        raise UDSError('count')
    records = []
    skipped = 0
    chain = [base_ts // TS_STEP]
    for raw in lines:
        try:
            line = raw.decode('utf-8')
        except UnicodeDecodeError:
            skipped += 1
            continue
        record, bad = decode_line(line, sender, base_ts, chain)
        skipped += bad
        if record is not None and record.fields:
            records.append(record)
    return Message(kind, sender, base_ts, params, tuple(records), skipped, signed, len(text))


def check_range(msg: Message, since: int) -> int:
    """ Section 3.1 (S3): r=<to> of a DATA answer to our REQ c=<since> - the records after since up to rev to
        (r=<since>: nothing new). Checked before anything is applied or the cursor moves: to within since ...
        since + REV_STEP_MAX and at most 2^31 - 1; else UDSError('range') """
    m = re.fullmatch(r'[0-9]{1,10}', msg.params.get('r', ''))
    if msg.kind != 'DATA' or not m or isinstance(since, bool) or not isinstance(since, int) or since < 0:
        raise UDSError('range')
    to = int(m.group(0))
    if not since <= to <= since + REV_STEP_MAX or to > REV_MAX:
        raise UDSError('range')
    return to


class PartCollector:
    """ Joins the parts p=i/n of one DATA answer, in order. add() returns the joined Message after the last
        part, None before. Out of order, a different sender, too many parts or records: UDSError - the caller
        starts again with REQ from the old cursor (section 5.3). """

    def __init__(self, max_records: int = MAX_RECORDS):
        self.max_records = max_records
        self.reset()

    def reset(self):
        self._parts: List[Message] = []
        self._total = 0

    def add(self, msg: Message) -> Optional[Message]:
        p = msg.params.get('p', '1/1')
        m = re.fullmatch(r'([0-9]{1,4})/([0-9]{1,4})', p)
        if msg.kind != 'DATA' or not m:
            self.reset()
            raise UDSError('part')
        i, total = int(m.group(1)), int(m.group(2))
        first = self._parts[0] if self._parts else None
        if i != len(self._parts) + 1 or total < 1 or i > total or total > MAX_PARTS \
                or (first is not None and (total != self._total or msg.sender != first.sender
                                           or msg.params.get('r') != first.params.get('r'))):
            self.reset()
            raise UDSError('part')
        self._total = total
        self._parts.append(msg)
        if sum(len(x.records) for x in self._parts) > self.max_records:
            self.reset()
            raise UDSError('records')
        if sum(x.body_len for x in self._parts) > MAX_BODY:     # over all parts (SECURITY>USERDB-3 MUSS-1b)
            self.reset()
            raise UDSError('size')
        if i < total:
            return None
        parts, self._parts = self._parts, []
        records = tuple(r for x in parts for r in x.records)
        params = dict(parts[0].params)
        params.pop('p', None)
        params['n'] = str(len(records))
        return Message('DATA', parts[0].sender, parts[0].base_ts, params, records,
                       sum(x.skipped for x in parts), all(x.signed for x in parts), sum(x.body_len for x in parts))
