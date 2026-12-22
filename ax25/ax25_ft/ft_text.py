"""
Text lines of the file transfer status for the CLI command FT (F5.3 step 2, SKIZZE_FT_CLI): Tk-free, no IO.

Input are the rows of ax25.ax25_ft.ft_status (active_rows, history_rows) and ft_ask.pending() copies; texts come
from the FT string table through get(key). Every line is at most WIDTH characters. The symbols of the GUI texts
(arrows, ticks, '‖') become ASCII. Control characters, symbols and emoji outside Latin-1 and double-width
characters become '?': names and calls may come from the peer, and the other side is often a plain AX.25
terminal. Letters, digits and punctuation of every script stay (F5.2: the texts exist in Czech, Polish, Russian,
Ukrainian ...); the CLI encodes its output for each station as for every other command (transliterate).

    list_lines(rows, get)          numbered list of the running and queued transfers
    detail_lines(nr, row, get)     one transfer in detail
    ask_lines(asks, get)           numbered open accept questions
    history_lines(rows, get, n)    the last n history entries
"""
import unicodedata

from ax25.ax25_ft.ft_status import fmt_secs, fmt_size, reason_text

WIDTH = 79
BAR_WIDTH = 10
_SYMBOLS = {'↑': '', '↓': '', '✓': 'ok', '✕': 'x', '×': 'x', '‖': '||', '…': '...', '–': '-', '—': '-', '·': '-',
            '›': '>', '„': '"', '“': '"', '”': '"', '‘': "'", '’': "'", '№': 'No', '«': '"', '»': '"'}


def _plain_letter(ch: str) -> bool:
    """ a letter, digit or punctuation mark of one column (no symbol, emoji, combining mark or wide character) """
    return unicodedata.category(ch)[0] in 'LNP' and unicodedata.east_asian_width(ch) not in ('W', 'F')


def clean(text, max_len: int = 0) -> str:
    """ one line of plain text: symbols to ASCII, control characters, other symbols and wide characters to '?', trimmed;
    max_len > 0: cut, the last character becomes '~' """
    out = []
    for ch in str(text if text is not None else ''):
        if ch in _SYMBOLS:
            out.append(_SYMBOLS[ch])
        elif ch == '\t':
            out.append(' ')
        elif not ch.isprintable() or (ord(ch) > 0xFF and not _plain_letter(ch)):
            out.append('?')
        else:
            out.append(ch)
    text = ''.join(out).strip()
    if max_len > 0 and len(text) > max_len:
        text = text[:max_len - 1] + '~'
    return text


def ascii_bar(pct, width: int = BAR_WIDTH) -> str:
    """ '########..  81%' """
    try:
        pct = max(0.0, min(100.0, float(pct)))
    except (TypeError, ValueError):
        pct = 0.0
    full = int(round(pct / 100 * width))
    return f"{'#' * full}{'.' * (width - full)} {int(pct):3d}%"


def _col(text, width: int) -> str:
    """ a cell: at least one space to the next column """
    return clean(text, width - 1).ljust(width)


def _fit(line: str) -> str:
    line = line.rstrip()
    return line if len(line) <= WIDTH else line[:WIDTH - 1] + '~'


def _dir(value) -> str:
    return value if value in ('TX', 'RX') else '??'


# column widths of the list: Nr, Ch, Dir, call, file, protocol, progress, state = rest (26: '? wartet auf Ihre Antwort')
_LIST = (3, 3, 3, 10, 13, 8, 14)
LIST_BAR = 8


def list_lines(rows, get) -> list:
    """ header + one line per transfer, numbered from 1 in the order of rows; [] if there is none """
    if not rows:
        return []
    head = ('Nr', 'Ch', '', 'Call', get('ft_col_file'), 'Proto', get('ft_col_progress'))
    lines = [_fit(''.join(_col(t, w) for t, w in zip(head, _LIST)) + clean(get('ft_col_state')))]
    for nr, row in enumerate(rows, 1):
        progress = ascii_bar(row.get('pct', 0), LIST_BAR) if row.get('bar') else ''
        cells = (str(nr), str(row.get('ch', '')), _dir(row.get('dir')), row.get('call', ''), row.get('name', ''),
                 row.get('proto', ''), progress)
        lines.append(_fit(''.join(_col(t, w) for t, w in zip(cells, _LIST)) + clean(get(row.get('state', '')))))
    return lines


def detail_lines(nr: int, row, get) -> list:
    """ the transfer of list number nr """
    lines = [_fit(f"#{nr}  {_dir(row.get('dir'))}  {clean(row.get('name', ''))}"),
             _fit(f"  Call: {clean(row.get('call', ''))}  Ch {row.get('ch', '')}  Proto: {clean(row.get('proto', ''))}"),
             _fit(f"  {row.get('done', 0)} / {row.get('size', 0)} B  {ascii_bar(row.get('pct', 0))}  "
                  f"{int(row.get('baud', 0) or 0)} Bd  {fmt_secs(row.get('spent'))} / "
                  f"{clean(get('ft_col_rest'))} {fmt_secs(row.get('left'))}"),
             _fit(f"  {clean(get('ft_col_state'))}: {clean(get(row.get('state', '')))}")]
    if row.get('target'):
        lines.append(_fit(f"  -> {clean(row['target'])}"))
    if row.get('dir') == 'TX' and row.get('wait'):
        lines.append(_fit(f"  {clean(get('ft_det_wait'))} {int(row['wait'])} s"))
    return lines


# open questions: Nr, Ch, call, file, size, seconds left
_ASK = (3, 3, 10, 30, 13)


def ask_lines(asks, get) -> list:
    """ header + one line per open accept question, numbered from 1; [] if there is none """
    if not asks:
        return []
    head = ('Nr', 'Ch', 'Call', get('ft_col_file'), get('ft_col_size'))
    lines = [_fit(''.join(_col(t, w) for t, w in zip(head, _ASK)) + clean(get('ft_col_rest')))]
    for nr, ask in enumerate(asks, 1):
        cells = (str(nr), str(ask.get('ch_index', '')), ask.get('call', ''), ask.get('name', ''),
                 fmt_size(ask.get('size'), get))
        lines.append(_fit(''.join(_col(t, w) for t, w in zip(cells, _ASK)) +
                          f"{int(ask.get('remaining', 0) or 0)} s"))
    return lines


# history: time, Dir, call, file, result + reason
_HIST = (13, 3, 10, 20)


def history_lines(rows, get, n: int = 10) -> list:
    """ header + the first n rows (newest first, as ft_history keeps them); [] if there is none """
    rows = list(rows or ())[:max(0, int(n))]
    if not rows:
        return []
    head = (get('ft_col_time'), '', 'Call', get('ft_col_file'))
    lines = [_fit(''.join(_col(t, w) for t, w in zip(head, _HIST)) + clean(get('ft_col_result')))]
    for row in rows:
        result = clean(get(row.get('result', '')))
        reason = clean(reason_text(row.get('reason', ''), get))
        cells = (row.get('time', ''), _dir(row.get('dir')), row.get('call', ''), row.get('name', ''))
        lines.append(_fit(''.join(_col(t, w) for t, w in zip(cells, _HIST)) +
                          (f"{result}: {reason}" if reason else result)))
    return lines
