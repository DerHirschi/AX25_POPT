""" Charset handling at the edge to local users.

Host links stay latin-1 (lossless: lines pass through to other links byte for byte). A TNN
conversd does not convert at all, so the net carries UTF-8 and 8-bit charsets side by side.
Local users get text in their own charset; two cases are repaired here:
- input: a line that is valid UTF-8 (with non-ASCII bytes) is read as UTF-8, whatever the
  user's charset says (a UTF-8 terminal on a station that defaults to CP437/latin-1);
- output: a line whose latin-1 bytes are valid UTF-8 came in as UTF-8 over a host link and
  was decoded latin-1 there; it is shown as UTF-8 to the local user.
"""
import codecs


def _is_utf8(encoding: str) -> bool:
    try:
        return codecs.lookup(encoding or 'UTF-8').name == 'utf-8'
    except LookupError:
        return False


def decode_input(raw: bytes, encoding: str) -> str:
    """ One input line of a local user -> str """
    raw = bytes(raw)
    if not any(b >= 0x80 for b in raw):
        return raw.decode('ascii')
    try:
        return raw.decode('utf-8')
    except UnicodeDecodeError:
        pass    # not UTF-8: an 8-bit charset, handled below
    if _is_utf8(encoding):
        # a UTF-8 user typing 8-bit text: latin-1 instead of replacement characters
        return raw.decode('latin-1')
    try:
        return raw.decode(encoding, 'replace')
    except LookupError:
        return raw.decode('latin-1')


def _repair_line(line: str) -> str:
    if not any('\x80' <= c <= '\xff' for c in line) or any(c > '\xff' for c in line):
        return line
    try:
        return line.encode('latin-1').decode('utf-8')
    except UnicodeDecodeError:
        return line


def repair_output(text: str) -> str:
    """ Text for a local user: lines that are UTF-8 read as latin-1 are decoded as UTF-8 """
    if not any('\x80' <= c <= '\xff' for c in text):
        return text
    return '\r'.join(_repair_line(part) for part in text.split('\r'))
