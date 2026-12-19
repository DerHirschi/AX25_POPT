"""QSO export for printing (DEV-GUI G8b, question 14 stage 1) - Tk-free.

Text file for line printers: at most WIDTH columns, a form feed between pages, optional header line with the
page number, CRLF line ends, encoded as CP437 or ASCII. Characters the code page cannot hold are
transliterated (ASCII: umlauts -> ae/oe/ue/ss) or replaced by '?'. Control characters other than the line
break are removed (an exported file must not drive the printer).
"""
import unicodedata
from typing import List, Optional

WIDTH = 80
PAGE_LINES_DEFAULT = 66         # 11 inch at 6 lines per inch (endless paper); A4 = 70
PAGE_LINES_MIN = 20
PAGE_LINES_MAX = 200
CODECS = ('cp437', 'ascii')
FORM_FEED = '\f'
EOL = '\r\n'
TAB_SIZE = 8
HEADER_GAP = 1                  # empty lines below the header

_ASCII_MAP = {'ä': 'ae', 'ö': 'oe', 'ü': 'ue', 'Ä': 'Ae', 'Ö': 'Oe', 'Ü': 'Ue', 'ß': 'ss',
              '€': 'EUR', '–': '-', '—': '-', '„': '"', '“': '"', '”': '"', '‚': "'", '‘': "'", '’': "'",
              '…': '...', '°': 'o'}


def clean_page_lines(value, default=PAGE_LINES_DEFAULT) -> int:
    try:
        num = int(value)
    except (TypeError, ValueError):
        return default
    return min(max(num, PAGE_LINES_MIN), PAGE_LINES_MAX)


def _clean_line(line: str) -> str:
    line = line.expandtabs(TAB_SIZE)
    return ''.join(ch for ch in line if ch >= ' ' and not (0x7f <= ord(ch) <= 0x9f)).rstrip()


def wrap_line(line: str, width: int = WIDTH) -> List[str]:
    """Break at the last space within width, else hard; an empty line stays one empty line."""
    out = []
    while len(line) > width:
        cut = line.rfind(' ', 0, width + 1)
        if cut <= 0:
            out.append(line[:width])
            line = line[width:]
        else:
            out.append(line[:cut].rstrip())
            line = line[cut + 1:]
    out.append(line)
    return out


def body_lines(text: str, width: int = WIDTH) -> List[str]:
    text = (text or '').replace('\r\n', '\n').replace('\r', '\n')
    if text.endswith('\n'):
        text = text[:-1]
    if not text:
        return []
    lines = []
    for raw in text.split('\n'):
        lines.extend(wrap_line(_clean_line(raw), width))
    return lines


def header_line(title: str, page: int, pages: int, page_word: str, width: int = WIDTH) -> str:
    right = f'{page_word} {page}/{pages}'
    left = _clean_line(title)[:max(0, width - len(right) - 1)]
    return left + ' ' * (width - len(left) - len(right)) + right


def paginate(text: str, page_lines: int = PAGE_LINES_DEFAULT, title: Optional[str] = None,
             page_word: str = 'Page', width: int = WIDTH) -> List[List[str]]:
    """Pages as lists of lines (header included when a title is given)."""
    page_lines = clean_page_lines(page_lines)
    lines = body_lines(text, width)
    per_page = page_lines - (1 + HEADER_GAP if title is not None else 0)
    chunks = [lines[i:i + per_page] for i in range(0, len(lines), per_page)] or [[]]
    pages = []
    for num, chunk in enumerate(chunks, 1):
        page = []
        if title is not None:
            page.append(header_line(title, num, len(chunks), page_word, width))
            page.extend([''] * HEADER_GAP)
        page.extend(chunk)
        pages.append(page)
    return pages


def to_ascii(text: str) -> str:
    out = []
    for ch in text:
        if ord(ch) < 128:
            out.append(ch)
        elif ch in _ASCII_MAP:
            out.append(_ASCII_MAP[ch])
        else:
            base = unicodedata.normalize('NFKD', ch).encode('ascii', 'ignore').decode('ascii')
            out.append(base or '?')
    return ''.join(out)


def export_bytes(text: str, codec: str = 'cp437', page_lines: int = PAGE_LINES_DEFAULT,
                 title: Optional[str] = None, page_word: str = 'Page', width: int = WIDTH) -> bytes:
    """The file content: pages separated by a form feed, CRLF, final line break, encoded."""
    codec = codec if codec in CODECS else CODECS[0]
    if codec == 'ascii':            # transliterate before wrapping: 'ä' -> 'ae' makes the line longer
        text = to_ascii(text or '')
        title = to_ascii(title) if title is not None else None
        page_word = to_ascii(page_word)
    pages = paginate(text, page_lines, title, page_word, width)
    content = (EOL + FORM_FEED).join(EOL.join(page) for page in pages) + EOL
    if codec == 'ascii':
        return to_ascii(content).encode('ascii', 'replace')
    return content.encode('cp437', 'replace')
