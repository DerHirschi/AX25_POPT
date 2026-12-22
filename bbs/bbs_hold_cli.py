"""
R41 held mails in the BOX (sketch SKIZZE_HELD_MAILS §3, agreement DEV-CLI CLI>BBS-31/32): number parsing and the
ASCII text of LH / RH. No CLI state, no DB: the BOX handlers (cliBOX) call the facade (bbs_hold.BBSHold) and these
functions. Width at most 79 characters, only cleaned fields from the facade.
"""
import time

LINE_MAX   = 79
PAGE_ROWS  = 20         # LH rows per page; 'LH <from>' shows the next page
NUMS_MAX   = 50         # numbers in one command (RE 1-200 would be a mistake more often than not)


def parse_numbers(args) -> list:
    """ 'RE 1,3', 'RE 1 3', 'RE 2-5' -> [1, 3] / [2, 3, 4, 5] (sorted, unique). ValueError on anything else, on 0 and
        on more than NUMS_MAX numbers. """
    words = []
    for arg in args or ():
        if isinstance(arg, (bytes, bytearray)):
            arg = bytes(arg).decode('ascii', 'replace')
        words += [w for w in str(arg).replace(',', ' ').split() if w]
    if not words:
        raise ValueError('no number')
    nums = set()
    for word in words:
        if '-' in word:
            first, _sep, last = word.partition('-')
            if not (first.isdigit() and last.isdigit()):
                raise ValueError(word)
            lo, hi = int(first), int(last)
            if lo > hi or hi - lo >= NUMS_MAX:
                raise ValueError(word)
            nums.update(range(lo, hi + 1))
        elif word.isdigit():
            nums.add(int(word))
        else:
            raise ValueError(word)
        if len(nums) > NUMS_MAX:
            raise ValueError('too many numbers')
    if 0 in nums:
        raise ValueError('0')
    return sorted(nums)


def _cut(text: str, width: int) -> str:
    text = '' if text is None else str(text)
    return text if len(text) <= width else text[:max(0, width - 1)] + '~'


def fmt_time(ts, now=None) -> str:
    """ 'DD.MM. HH:MM' (local time), '-' if unknown """
    if ts is None:
        return '-'
    try:
        return time.strftime('%d.%m. %H:%M', time.localtime(float(ts)))
    except (TypeError, ValueError, OverflowError, OSError):
        return '-'


def reason_text(row: dict, texts: dict) -> str:
    """ texts: {'rule': 'Regel {}', 'passive_pn': ..., 'no_crc': ..., 'old': ...} (string table of the user) """
    key = row.get('reason', 'old')
    text = texts.get(key) or texts.get('old', '')
    if key == 'rule':
        return text.format(row.get('reason_arg') or '?')
    return text


def _row(nr, typ, frm, to, subject, size, reason, when) -> str:
    """ one LH line: 3+1+1+1+13+1+13+1+14+1+6+1+10+1+12 = 79 characters """
    line = (f"{_cut(nr, 3):>3} {_cut(typ, 1):1} {_cut(frm, 13):13} {_cut(to, 13):13} {_cut(subject, 14):14} "
            f"{_cut(size, 6):>6} {_cut(reason, 10):10} {_cut(when, 12)}")
    return _cut(line.rstrip(), LINE_MAX)


def format_list(rows: list, texts: dict, start: int = 1) -> str:
    """ LH: rows from BBSHold.list() (nr from 1), the page from number start. texts: 'head' ({count}), 'cols',
        'more' ({rest}, {next}), reason texts. CR line ends. """
    count = len(rows)
    page = [r for r in rows if r['nr'] >= start][:PAGE_ROWS]
    out = [texts['head'].format(count=count), _row(*(texts['cols'].split('|') + [''] * 8)[:8])]
    for r in page:
        out.append(_row(r['nr'], r['typ'], r['frm'], r['to'], r['subject'], r['size'], reason_text(r, texts),
                        fmt_time(r['rx_ts'])))
    rest = [r for r in rows if r['nr'] > (page[-1]['nr'] if page else start)]
    if rest:
        out.append(texts['more'].format(rest=len(rest), next=rest[0]['nr']))
    return '\r'.join(out) + '\r'


def format_view(nr: int, mail: dict, texts: dict, encoding: str = 'latin-1') -> str:
    """ RH: header lines, separator, cleaned body, footer. texts: 'view_head' ({reason}, {since}), 'view_addr'
        ({frm}, {to}, {bid}, {size}), 'view_subj' ({subject}), 'view_foot' ({nr}), reason texts. """
    sep = '-' * 78
    body = bytes(mail.get('body') or b'').replace(b'\r\n', b'\r').replace(b'\n', b'\r')
    body_text = body.decode(encoding, 'replace').rstrip('\r')
    lines = [texts['view_head'].format(reason=reason_text(mail, texts), since=fmt_time(mail.get('rx_ts'))),
             texts['view_addr'].format(frm=mail['frm'], to=mail['to'], bid=mail['bid'], size=mail['size']),
             texts['view_subj'].format(subject=mail['subject']),
             sep, body_text, sep, texts['view_foot'].format(nr=nr)]
    return '\r'.join(lines) + '\r'


def login_hint(summary: dict, text: str) -> str:
    """ The line after the BOX login of a sysop; '' without held mails. text: {count} {pn} {bl} {oldest} """
    count = int((summary or {}).get('count', 0) or 0)
    if count <= 0:
        return ''
    return text.format(count=count, pn=int(summary.get('pn', 0) or 0), bl=int(summary.get('bl', 0) or 0),
                       oldest=fmt_time(summary.get('oldest_ts')))
