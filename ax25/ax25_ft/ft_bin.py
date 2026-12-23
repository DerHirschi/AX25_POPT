"""
#BIN# protocol (DK4NB, extended by SP 1994; PLAN_DATEI Anhang A1): header and answer parsing,
DOS date field. Tk-free, no IO.

Header (sender A):   #BIN#<len>[#|<crc>][#$<dosdate>[?]][#<name>]<CR>
    len      decimal size
    crc      CRC of the whole file, decimal (fnc.crc_fnc.get_crc)
    dosdate  DOS 'struct ftime' as 8 hex digits; a trailing '?' = sender can resume
    name     file name (foreign input: sanitized later by ft_rx_guard)
Answers (receiver B):
    #OK#<CR>   #OK#<name><CR>   #OK#<name>#$<n>#<crc><CR> (resume: B has n bytes with this crc)
    #NO#<reason><CR>
Abort (both sides, a frame of its own): <CR>#ABORT#<CR>
Chat from A while sending: frames starting with 'SP\\-' are text, not file data.
"""
import re
import time
import unicodedata

ABORT_FRAME = b'\r#ABORT#\r'
CHAT_PREFIX = b'SP\\-'
CHAT_MAX_LEN = 80           # text bytes per chat frame (one line, Anhang A1.4)
_MAX_SIZE_DIGITS = 15


_TX_TRANSLIT = {'ä': 'ae', 'ö': 'oe', 'ü': 'ue', 'Ä': 'Ae', 'Ö': 'Oe', 'Ü': 'Ue', 'ß': 'ss'}


def tx_name(path: str, charset: str = 'latin-1') -> str:
    """
    The file name we announce (TX): the last path element only - also a Windows path, never the local folder.
    NFC: macOS writes umlauts decomposed ('u' + U+0308), sent as 'u?' before. A character the header cannot
    carry (charset) becomes its base letter ('é' -> 'e'; ASCII: 'ü' -> 'ue') or '_', never '?' - no valid
    name on Windows (live hunt r44).
    """
    name = re.split(r'[\\/]', str(path or ''))[-1]
    out = []
    for char in unicodedata.normalize('NFC', name):
        if _fits(char, charset):
            out.append(char)
            continue
        alt = _TX_TRANSLIT.get(char) if charset == 'ascii' else None
        if alt is None:
            alt = ''.join(c for c in unicodedata.normalize('NFKD', char) if not unicodedata.combining(c))
        out.append(alt if alt and _fits(alt, charset) else '_')
    return ''.join(out)


def _fits(text: str, charset: str) -> bool:
    try:
        text.encode(charset)
    except UnicodeEncodeError:
        return False
    return True


def autobin_name(name: str) -> str:
    """ the name PoPT's AutoBIN sender announces: ASCII (tx_name), '_' for a blank, capitals. ft_resume compares
        fragments of AutoBIN and DIDADIT by it (FT-N1: 'Probe Datei.Bin' / 'PROBE_DATEI.BIN') """
    return tx_name(name, 'ascii').replace(' ', '_').upper()


def _digits(value: bytes, max_len: int):
    """ int of an ASCII decimal field, None if empty / not digits / too long """
    if not value or len(value) > max_len or not value.isdigit():
        return None
    return int(value)


def is_chat_frame(frame: bytes) -> bool:
    """
    RX: a 'SP\\-' chat frame of the sender (a text line ending with CR), not file data. A data frame that
    happens to look like this is lost - the CRC then reports the damage (Anhang A1.4, risk).
    """
    return frame.startswith(CHAT_PREFIX) and frame.endswith(b'\r')


def parse_bin_header(line):
    """
    A '#BIN#...' line (with or without CR) -> dict(size, crc, date, resume, name) or None.
    crc / date None when missing; name bytes (b'' when missing); resume True if '$...?' was sent.
    Unknown or broken optional fields make the header invalid (None): better QSO text than a
    wrongly read transfer.
    """
    line = bytes(line).strip(b'\r\n')
    if not line.startswith(b'#BIN#'):
        return None
    fields = line[5:].split(b'#')
    size = _digits(fields[0], _MAX_SIZE_DIGITS)
    if size is None:
        return None
    ret = dict(size=size, crc=None, date=None, resume=False, name=b'')
    i = 1
    while i < len(fields):
        field = fields[i]
        if field.startswith(b'|') and ret['crc'] is None and ret['date'] is None:
            crc = _digits(field[1:], 5)
            if crc is None or crc > 0xFFFF:
                return None
            ret['crc'] = crc
        elif field.startswith(b'$') and ret['date'] is None:
            value = field[1:]
            if value.endswith(b'?'):
                ret['resume'] = True
                value = value[:-1]
            if value and not _is_hex(value, 8):
                return None
            ret['date'] = int(value, 16) if value else None
        else:
            # the name is the rest (it may contain '#'); a '|'/'$' field after it = broken header
            if any(f[:1] in (b'|', b'$') for f in fields[i + 1:]):
                return None
            ret['name'] = b'#'.join(fields[i:])
            break
        i += 1
    return ret


def _is_hex(value: bytes, max_len: int) -> bool:
    if not value or len(value) > max_len:
        return False
    try:
        int(value, 16)
    except ValueError:
        return False
    return all(c in b'0123456789abcdefABCDEF' for c in value)


def is_plain_bin(info: dict) -> bool:
    """ '#BIN#<len>' only: the old BIN mode (no handshake answer needed by the sender) """
    return info['crc'] is None and info['date'] is None and not info['name'] and not info['resume']


def build_bin_header(size: int, crc: int, date=None, name: str = '', resume: bool = False) -> bytes:
    date_hex = '%08X' % (date or 0)
    return f"#BIN#{int(size)}#|{int(crc)}#${date_hex}{'?' if resume else ''}#{name}\r".encode('ASCII', 'replace')


def parse_ok_answer(line):
    """
    The receiver's answer line -> ('ok', offset, crc) / ('no', reason, None) / None (not an answer).
    offset/crc: resume offer (#OK#name#$n#crc), else 0/None.
    """
    line = bytes(line).strip(b'\r\n')
    if line.startswith(b'#NO#'):
        return 'no', line[4:].decode('ASCII', 'replace'), None
    if not line.startswith(b'#OK#'):
        return None
    fields = line[4:].split(b'#')
    if len(fields) >= 3 and fields[-2].startswith(b'$'):
        offset = _digits(fields[-2][1:], _MAX_SIZE_DIGITS)
        crc = _digits(fields[-1], 5)
        if offset is not None and crc is not None and crc <= 0xFFFF:
            return 'ok', offset, crc
    return 'ok', 0, None


# -- DOS 'struct ftime' (Borland): sec/2:5, min:6, hour:5, day:5, month:4, year-1980:7 (low bits first)
def dos_ftime_encode(ts=None) -> int:
    tm = time.localtime(time.time() if ts is None else ts)
    if tm.tm_year < 1980:
        return 0
    return ((tm.tm_sec // 2) | (tm.tm_min << 5) | (tm.tm_hour << 11) | (tm.tm_mday << 16)
            | (tm.tm_mon << 21) | ((min(tm.tm_year, 2107) - 1980) << 25))


def dos_ftime_decode(value):
    """ timestamp (local time) or None when 0 / not a valid date / in the future """
    if not value:
        return None
    sec = (value & 0x1F) * 2
    minute = (value >> 5) & 0x3F
    hour = (value >> 11) & 0x1F
    day = (value >> 16) & 0x1F
    month = (value >> 21) & 0x0F
    year = ((value >> 25) & 0x7F) + 1980
    if not (1 <= month <= 12 and 1 <= day <= 31 and hour < 24 and minute < 60 and sec < 60):
        return None
    try:
        ts = time.mktime((year, month, day, hour, minute, sec, 0, 0, -1))
    except (OverflowError, ValueError):
        return None
    if ts > time.time() + 86400:
        return None
    return ts
