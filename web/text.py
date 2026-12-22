"""
Radio text -> browser text (DEV-Web W1, PLAN_WEB B2). Mails are bytes in the DB; the BOX decodes
them with the encoding of the connection, the user DB default is CP437.

Order: UTF-8 (strict - valid UTF-8 with non-ASCII bytes is practically never an accident), then
the user's encoding, then CP437 (decodes every byte). Line ends CR/CRLF -> LF; other control
characters become visible symbols (U+2400 block), so nothing invisible reaches the page.
All text from the radio is hostile: the page only inserts it with textContent.
"""
import codecs

FALLBACK = 'cp437'
_KEEP = {'\n', '\t'}
_CONTROL = {chr(c): chr(0x2400 + c) for c in range(32) if chr(c) not in _KEEP}
_CONTROL['\x7f'] = '␡'
_TABLE = str.maketrans(_CONTROL)


def _codec(name: str) -> str:
    try:
        return codecs.lookup(str(name or '')).name
    except LookupError:
        return ''


def decode_radio(data, user_encoding: str = '') -> str:
    if data is None:
        return ''
    if isinstance(data, str):
        text = data
    else:
        data = bytes(data)
        text = None
        for enc in ('utf-8', _codec(user_encoding), FALLBACK):
            if not enc:
                continue
            try:
                text = data.decode(enc)
                break
            except UnicodeDecodeError:
                continue
        if text is None:        # pragma: no cover - cp437 decodes every byte
            text = data.decode('latin-1')
    text = text.replace('\r\n', '\n').replace('\r', '\n')
    return text.translate(_TABLE)


def decode_line(data, user_encoding: str = '', limit: int = 200) -> str:
    """ One line (subject, call): no line breaks, bounded. """
    return decode_radio(data, user_encoding).replace('\n', ' ').replace('\t', ' ')[:limit]


def addr_text(value) -> str:
    """ Address field (call, BBS, BID) for the page: everything but printable ASCII becomes '?' - also C1 and
    Unicode format characters (bidi overrides), which decode_radio leaves alone. Same rule as
    bbs.bbs_charset.display_addr (DEV-BBS, TESTWACHE>BBS-3: old DB rows may still hold ESC and the like). """
    return ''.join(ch if ' ' <= ch <= '~' else '?' for ch in str(value if value is not None else ''))


def decode_addr(data, user_encoding: str = '', limit: int = 40) -> str:
    """ One stored address field -> page text: decoded like a line, then addr_text, bounded. """
    return addr_text(decode_radio(data, user_encoding))[:limit]
