"""
Text -> print data (R40 stage 1). Tk-free. Lines are cleaned (received text never drives the printer: every
control character except the line break goes, ESC included), wrapped at the configured columns, put on pages
(margins, optional header with title, date and page), joined with the line end (CR LF, LF or CR), form feeds
as configured, encoded in the code page. The control codes of core/printer/escp.py come before and after.
"""
import time
import unicodedata
from typing import List, Optional

from cfg.printer_cfg import EOL_BYTES, MIN_TEXT_COLUMNS, fit_margins
from core.printer import escp

EOL = '\r\n'          # default line end (printer_cfg 'eol')
FORM_FEED = '\f'
TAB_SIZE = 8
HEADER_GAP = 1          # empty lines below the header

_ASCII_MAP = {'ä': 'ae', 'ö': 'oe', 'ü': 'ue', 'Ä': 'Ae', 'Ö': 'Oe', 'Ü': 'Ue', 'ß': 'ss', '€': 'EUR',
              '–': '-', '—': '-', '„': '"', '“': '"', '”': '"', '‚': "'", '‘': "'", '’': "'", '…': '...',
              '°': 'o', '§': 'S'}
# ISO 646 German (ESC/P 'ESC R 2'): these ASCII positions print as the German letters
_GERMANY_MAP = {'Ä': '[', 'Ö': '\\', 'Ü': ']', 'ä': '{', 'ö': '|', 'ü': '}', 'ß': '~', '§': '@'}


def clean_line(line: str) -> str:
    line = line.expandtabs(TAB_SIZE)
    return ''.join(ch for ch in line if ch >= ' ' and not (0x7f <= ord(ch) <= 0x9f)).rstrip()


def wrap_line(line: str, width: int) -> List[str]:
    """ break at the last space within width, else hard; an empty line stays one empty line """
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


def to_germany(text: str) -> str:
    """ umlauts on the replaced ASCII positions, everything else ASCII """
    return to_ascii(''.join(_GERMANY_MAP.get(ch, ch) for ch in text))


def _prepare(text: str, cfg: dict) -> str:
    """ characters the code page cannot hold, before wrapping ('ä' -> 'ae' makes a line longer) """
    if cfg.get('codec') == 'germany':
        return to_germany(text)
    if cfg.get('codec') == 'ascii':
        return to_ascii(text)
    return text


def body_lines(text: str, columns: int) -> List[str]:
    text = (text or '').replace('\r\n', '\n').replace('\r', '\n')
    if text.endswith('\n'):
        text = text[:-1]
    if not text:
        return []
    lines = []
    for raw in text.split('\n'):
        lines.extend(wrap_line(clean_line(raw), columns))
    return lines


def header_line(title: str, page: int, pages: int, columns: int, stamp: str) -> str:
    right = f'{stamp}  {page}/{pages}'
    left = clean_line(title)[:max(0, columns - len(right) - 1)]
    return left + ' ' * (columns - len(left) - len(right)) + right


def paginate(lines: List[str], cfg: dict, title: Optional[str], stamp: str) -> List[List[str]]:
    """ pages of print lines: top margin, header, body; the left margin is put on every line that has text.
    Without a form feed after every page, all pages but the last are filled up to page_lines (bottom margin
    as empty lines), so the next page starts at the top of the sheet. """
    cfg = fit_margins(dict(cfg))
    width = cfg['columns'] - cfg['margin_left']
    with_header = bool(cfg.get('header')) and title is not None
    per_page = (cfg['page_lines'] - cfg['margin_top'] - cfg['margin_bottom']
                - (1 + HEADER_GAP if with_header else 0))
    chunks = [lines[i:i + per_page] for i in range(0, len(lines), per_page)] or [[]]
    indent = ' ' * cfg['margin_left']
    pages = []
    for num, chunk in enumerate(chunks, 1):
        page = [''] * cfg['margin_top']
        if with_header:
            page.append(header_line(_prepare(title, cfg), num, len(chunks), width, stamp))
            page.extend([''] * HEADER_GAP)
        page.extend(chunk)
        page = [indent + line if line else '' for line in page]
        if cfg.get('form_feed') != 'page' and num < len(chunks):
            page.extend([''] * (cfg['page_lines'] - len(page)))
        pages.append(page)
    return pages


def encode(text: str, cfg: dict) -> bytes:
    if cfg.get('codec') in ('ascii', 'germany'):
        return to_ascii(text).encode('ascii', 'replace')
    return text.encode(cfg.get('codec', 'cp437'), 'replace')


def format_text(text: str, cfg: dict, title: Optional[str] = None, now: Optional[float] = None) -> bytes:
    """ the print data of a text with the settings cfg (normalized printer_cfg) """
    stamp = time.strftime('%Y-%m-%d %H:%M', time.localtime(time.time() if now is None else now))
    eol = EOL_BYTES.get(cfg.get('eol', 'crlf'), EOL)
    width = max(1, cfg['columns'] - min(cfg.get('margin_left', 0), cfg['columns'] - MIN_TEXT_COLUMNS))
    lines = body_lines(_prepare(text or '', cfg), width)
    pages = paginate(lines, cfg, title, stamp)
    form_feed = cfg.get('form_feed', 'page')
    joiner = eol + (FORM_FEED if form_feed == 'page' else '')
    content = joiner.join(eol.join(page) for page in pages) + eol
    if form_feed in ('page', 'end'):
        content += FORM_FEED
    return wrap_control(encode(content, cfg), cfg)


_KEEP_BYTES = frozenset(b'\t\n\r\x0c')
_DROP_BYTES = bytes(b for b in range(32) if b not in _KEEP_BYTES) + b'\x7f'


def clean_bytes(data: bytes) -> bytes:
    """ ready print data from elsewhere (QSO export): control bytes go except TAB, LF, CR, FF, so text received
    from other stations never drives the printer (ESC, BEL, SI ...). Bytes from 0x80 stay: code page letters
    (cp437/cp850 umlauts are 0x80-0x9F). """
    return bytes(data).translate(None, _DROP_BYTES)


def wrap_control(data: bytes, cfg: dict) -> bytes:
    """ prologue and epilogue of the control family around print data """
    return escp.prologue(cfg) + data + escp.epilogue(cfg)


def ruler(columns: int) -> List[str]:
    tens = ''.join(str(i // 10 % 10) if i % 10 == 0 else ' ' for i in range(1, columns + 1))
    ones = ''.join(str(i % 10) for i in range(1, columns + 1))
    return [tens, ones]


def test_page_text(cfg: dict) -> str:
    """ text of the test page: columns, character set, settings (English: printed on paper, not shown) """
    lines = ['PoPT printer test page', '']
    lines += ruler(max(1, cfg['columns'] - cfg['margin_left']))      # the text width: the margin comes on top
    lines += ['', 'Characters: ABCDEFGHIJKLMNOPQRSTUVWXYZ abcdefghijklmnopqrstuvwxyz 0123456789',
              'Umlauts:    Ä Ö Ü ä ö ü ß §',
              'Box:        +-----+  |  #',
              '',
              f"Target {cfg['target']}, code page {cfg['codec']}, {cfg['columns']} columns, "
              f"{cfg['page_lines']} lines per page, control {cfg['control']}",
              f"Margins left {cfg['margin_left']}, top {cfg['margin_top']}, bottom {cfg['margin_bottom']}; "
              f"line end {cfg['eol'].upper()}, form feed {cfg['form_feed']}"]
    return '\n'.join(lines) + '\n'
