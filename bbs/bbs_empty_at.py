"""
KOORDINATION>BBS-106 repair: bulletins received before the fix with an empty @BBS ('WP@', 'Z@').

The proposal that carried their distribution area (EU, WW, ...) is not stored, so the sysop names it. Nothing runs
by itself: preview() only reads, apply() changes only the mails the sysop picked and only while they still have no
@BBS. A mail the forward check had taken as local is checked again and goes into the forward queue; a held mail
keeps waiting for its release. Own local bulletins (sent from this BBS) are never offered.
"""
import os
import re
import textwrap

from bbs.bbs_charset import display_addr, prop_addr_ok
from cfg.logger_config import BBS_LOG

PREVIEW_KEYS = ('mid', 'bid', 'from_call', 'from_bbs', 'to_call', 'subject', 'rx_time', 'flag')
LOG_FILES_MAX = 31                  # BBS logs (one a day) searched for the proposal, newest first
LOG_BYTES_MAX = 64 * 1024 * 1024    # and at most this much of them
LINE_MAX = 79
PAGE_ROWS = 20
# 'BBS-Conn (MD3AAA): RX-Header-Parser> Add : BID-MID: 4711_MD3AAA' and its field lines '...>   recipient_bbs : EU'
# (the time stamp in front is left out of the session prefix: it differs from line to line)
_STAMP = r'^(?:\S+ \S+ - [A-Z]+: )?'
_ADD_RE = re.compile(_STAMP + r'(.*RX-Header-Parser>) Add : BID-MID: (\S+)\s*\Z')
_AT_LINE_RE = re.compile(_STAMP + r'(.*RX-Header-Parser>)\s+recipient_bbs : (\S+)\s*\Z')
_AT_RE = re.compile(r'[A-Z0-9][A-Z0-9.#-]*')


def clean_at(to_bbs) -> str:
    """ the @BBS the sysop typed, upper case; '' if it is no valid distribution area / BBS address """
    value = str(to_bbs or '').strip().upper().lstrip('@')
    if not prop_addr_ok(value) or not _AT_RE.fullmatch(value) or '..' in value or value.endswith('.'):
        return ''
    return value


def _text(value) -> str:
    if isinstance(value, (bytes, bytearray)):
        return bytes(value).decode('latin-1', 'replace')
    return '' if value is None else str(value)


def log_proposals(bids, log_dir: str) -> dict:
    """ {bid: @BBS of its FB/FA proposal} from the BBS logs ('Add : BID-MID' block of the header parser), newest
        log first; a BID not found (log gone, other log level) is left out - nothing is guessed. """
    wanted = {str(b) for b in bids if b}
    found = {}
    if not wanted:
        return found
    try:
        names = sorted((n for n in os.listdir(log_dir) if n.startswith('bbs') and n.endswith('.log')), reverse=True)
    except OSError:
        return found
    budget = LOG_BYTES_MAX
    for name in names[:LOG_FILES_MAX]:
        open_bid = {}                       # session prefix -> BID of its open 'Add' block
        try:
            with open(os.path.join(log_dir, name), 'r', encoding='latin-1', errors='replace') as fh:
                for line in fh:
                    budget -= len(line)
                    if budget < 0:
                        return found
                    match = _ADD_RE.match(line)
                    if match:
                        open_bid[match.group(1)] = match.group(2)
                        continue
                    match = _AT_LINE_RE.match(line)
                    if match:
                        bid = open_bid.pop(match.group(1), '')
                        at = clean_at(match.group(2))
                        if bid in wanted and at and bid not in found:
                            found[bid] = at
        except OSError:
            continue
        if wanted <= set(found):
            break
    return found


def preview(db, own_call: str, log_dir: str = '') -> list:
    """ [{mid, bid, from_call, from_bbs, to_call, subject, rx_time, flag, proposal}], read only. proposal: the
        @BBS of the FB/FA proposal found in the BBS logs of log_dir, else '' """
    rows = db.bbs_in_empty_at(own_call) or []
    out = [{key: (int(row[0]) if key == 'mid' else _text(val)) for key, val in zip(PREVIEW_KEYS, row)}
           for row in rows]
    hints = log_proposals([r['bid'] for r in out], log_dir) if log_dir else {}
    for row in out:
        row['proposal'] = hints.get(row['bid'], '')
    return out


def _cut(text, width: int) -> str:
    text = '' if text is None else str(text)
    return text if len(text) <= width else text[:max(0, width - 1)] + '~'


def _row(nr, bid, frm, to, proposal, when) -> str:
    """ 3+1+13+1+10+1+10+1+12+1+16 = 69 characters """
    line = (f"{_cut(nr, 3):>3} {_cut(bid, 13):13} {_cut(frm, 10):10} {_cut(to, 10):10} {_cut(proposal, 12):12} "
            f"{_cut(when, 16)}")
    return _cut(line.rstrip(), LINE_MAX)


def format_list(rows: list, texts: dict, start: int = 1) -> str:
    """ ATFIX: numbered rows (nr from 1), the page from number start. texts: 'head' ({count}), 'cols' (6 parts
        with '|'), 'more' ({rest}, {next}), 'foot'. Addresses cleaned for display. CR line ends. """
    page = [(nr, r) for nr, r in enumerate(rows, 1) if nr >= start][:PAGE_ROWS]
    out = [texts['head'].format(count=len(rows)), _row(*(texts['cols'].split('|') + [''] * 6)[:6])]
    for nr, r in page:
        out.append(_row(nr, display_addr(r['bid']), display_addr(r['from_call']), display_addr(r['to_call']),
                        display_addr(r['proposal']) or '-', display_addr(r['rx_time'][:16])))
    last = page[-1][0] if page else start
    if last < len(rows):
        out.append(texts['more'].format(rest=len(rows) - last, next=last + 1))
    out += textwrap.wrap(texts['foot'], LINE_MAX) or ['']
    return '\r'.join(out) + '\r'


def apply(db, mids, to_bbs, by: str = '') -> list:
    """ set the @BBS of the picked mails -> [mid changed]. ValueError for a bad @BBS or an empty pick. """
    at = clean_at(to_bbs)
    if not at:
        raise ValueError(f'no valid @BBS: {to_bbs!r}')
    mids = sorted({int(m) for m in (mids or ())})
    if not mids:
        raise ValueError('no mail picked')
    if len(mids) > db.EMPTY_AT_MAX:
        raise ValueError(f'at most {db.EMPTY_AT_MAX} mails at once')
    changed = db.bbs_in_set_empty_at(mids, at) or []
    BBS_LOG.info(f"BBS-Repair> empty @BBS set to {at} by {by or '?'}: {len(changed)} of {len(mids)} mails "
                 f"(MSGID {', '.join(str(m) for m in changed) or '-'})")
    return changed
