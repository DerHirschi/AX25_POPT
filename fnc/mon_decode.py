"""Monitor payload decoding with a fall back chain (user report 22.12.: UTF-8 chosen, a node help text in CP437 /
Latin-1 was shown as <BIN>).

Packet radio text is often CP437 (ASCII art, frames ┌─┐, ░▒▓) or Latin-1. A strict decode error is no reason for
<BIN>: the chosen encoding is tried first, then UTF-8, then CP437 or Latin-1 (whichever fits the high bytes better).
<BIN> is only for real binary data: NUL bytes inside the text, many control characters, or a known file header.

No GUI dependency (used by the text monitor, the table monitor, the CLI monitor and the PRP admin monitor).
"""
import codecs

CTRL_RATIO = 0.10           # more control characters (not CR/LF/TAB/ESC/BEL/FF/BS) than this: binary
TEXT_CTRL = frozenset((7, 8, 9, 10, 12, 13, 27))
BIN_HEADERS = (
    (0, b'PK\x03\x04'),     # ZIP
    (0, b'\x1f\x8b'),       # gzip
    (0, b'7z\xbc\xaf'),     # 7-Zip
    (0, b'Rar!'),           # RAR
    (2, b'-lh'),            # LHA/LZH (-lh5-)
    (0, b'\x89PNG'),        # PNG
    (0, b'\xff\xd8\xff'),   # JPEG
    (0, b'GIF8'),           # GIF
)
MARK_7PLUS = (b' go_7+.', b' go_text.', b' stop_7+.')


def _known(enc: str) -> bool:
    try:
        codecs.lookup(enc)
    except (LookupError, TypeError):
        return False
    return True


def binary_kind(data: bytes, ctrl_ratio: float = CTRL_RATIO) -> str:
    """ '' for text, else a short name: 'BIN', '7PLUS' or the file type found in the header """
    data = bytes(data)
    if not data:
        return ''
    for start in MARK_7PLUS:
        if data.startswith(start) or (b'\r' + start) in data or (b'\n' + start) in data:
            return '7PLUS'
    for offset, head in BIN_HEADERS:
        if data[offset:offset + len(head)] == head:
            return 'BIN'
    body = data.rstrip(b'\x00')         # some nodes end a text with NUL
    if b'\x00' in body:
        return 'BIN'
    if not body:
        return 'BIN'
    ctrl = sum(1 for b in body if (b < 32 and b not in TEXT_CTRL) or b == 127)
    if ctrl / len(body) > ctrl_ratio:
        return 'BIN'
    return ''


def _is_letter(b) -> bool:
    return 65 <= b <= 90 or 97 <= b <= 122


def guess_8bit(data: bytes) -> str:
    """ CP437 or LATIN_1 for text with bytes >= 0x80 that is no UTF-8.
    0x80-0x9F are control characters in Latin-1 but letters (é, ä, Ü …) in CP437: CP437.
    Else each high byte votes: next to an ASCII letter it is a letter of a word (Latin-1 ä ö ü ß …),
    between spaces and other high bytes it is a frame or block character of CP437 (┌─┐ ░▒▓). """
    data = bytes(data)
    if any(0x80 <= b <= 0x9F for b in data):
        return 'CP437'
    latin = cp437 = 0
    for i, b in enumerate(data):
        if b < 0xA0:
            continue
        near_letter = (i > 0 and _is_letter(data[i - 1])) or (i + 1 < len(data) and _is_letter(data[i + 1]))
        if near_letter:
            latin += 1
        else:
            cp437 += 1
    return 'LATIN_1' if latin > cp437 else 'CP437'


def decode_payload(data: bytes, wanted: str = 'Auto', ctrl_ratio: float = CTRL_RATIO):
    """ -> (text or None, label). text None: binary, label is then 'BIN', '7PLUS' …
    label: the encoding used; 'UTF-8→CP437' when the chosen one did not fit and another was taken. """
    data = bytes(data)
    kind = binary_kind(data, ctrl_ratio)
    if kind:
        return None, kind
    wanted = str(wanted or 'Auto')
    auto = wanted.lower() == 'auto' or not _known(wanted)
    if not auto:
        try:
            return data.decode(wanted), wanted
        except UnicodeDecodeError:
            pass
        except Exception:       # a broken codec must not stop the monitor
            pass
    if all(b < 0x80 for b in data):
        used = 'ASCII'
        text = data.decode('ascii')
    else:
        try:
            text, used = data.decode('utf-8'), 'UTF-8'
        except UnicodeDecodeError:
            used = guess_8bit(data)
            text = data.decode(used, 'replace')
    if auto:
        return text, f'Auto: {used}'
    if used == 'ASCII':
        return text, wanted
    return text, f'{wanted}→{used}'


def payload_text(data: bytes, wanted: str = 'Auto', ctrl_ratio: float = CTRL_RATIO):
    """ -> (text, label): like decode_payload, binary as '<BIN> n Bytes' (or '<7PLUS> n Bytes') """
    text, label = decode_payload(data, wanted, ctrl_ratio)
    if text is None:
        return f'<{label}> {len(bytes(data))} Bytes', label
    return text, label
