""" List and read formats of mail boxes, as pure line parsers (no Tk, no I/O).

A format knows
  - is_rule(line):    the line that starts a list block (below the column header),
  - parse_row(line):  one list line -> ListRow or None,
  - read_end(line):   the end marker of an 'R n' output -> the message number, or None.

The column header itself is translated by the boxes (e.g. PoPT 'box_lm_header'), so a block is recognised by the
rule line and the form of the rows, never by the header text. """
import re
import unicodedata
from typing import NamedTuple, Optional

# Security hunt r42 (DEV-Security): any connected station can send a list. A longer line is no list line (PoPT rows
# are cut to 79 characters) and is never matched, so no pattern can take quadratic time in the Tk thread; the stored
# fields are cut, and control / bidi characters (Cc, Cf; U+202E, ESC) are removed before anything is shown.
MAX_LINE = 256
MAX_TITLE = 80
MAX_RAW = 160
MAX_FIELD = 12


def clean(text: str, limit: int) -> str:
    """ printable text, at most limit characters (tab -> space) """
    text = str(text or '').replace('\t', ' ')
    return ''.join(ch for ch in text if unicodedata.category(ch) not in ('Cc', 'Cf'))[:limit]


class ListRow(NamedTuple):
    nr: int
    flag: str          # type/status as the box shows it, e.g. 'B', 'P', 'PN'
    size: int
    to: str
    at: str
    frm: str
    date: str          # as shown, e.g. '1221/2315'
    title: str
    raw: str = ''      # the whole line, for rows of the tolerant parser (nothing is lost)


class PoptFormat:
    """ PoPT box (cli/cli_frontends/cliBOX.py): rule '===== ==== ====== ...', rows
        f"{nr:<5} {flag:<4} {size:<6} {to:<6}@{bbs:<6} {from:<6} {MMDD}/{HHMM} {title}"[:79],
        end of 'R n': '--- <text> #<nr> <text> BID:<bid> ---' (translated text, same form). """
    name = 'popt'
    _RULE = re.compile(r'^=====\s+====\s+======\s+======\s+======\s+======\s+====/====\s+======\s*\Z')
    _ROW = re.compile(r'^(\d{1,9})\s+(\S{1,4})\s+(\d{1,9})\s+([^\s@]*)\s*@(\S*)\s+(\S+)\s+(\d{4}/\d{4})(?:\s(.*))?\Z')
    _END = re.compile(r'^---\s[^#]*#(\d{1,9})\s.*\sBID:\S*\s---\s*\Z')

    def is_rule(self, line: str) -> bool:
        return bool(self._RULE.match(line))

    def parse_row(self, line: str) -> Optional[ListRow]:
        if len(line) > MAX_LINE:
            return None
        m = self._ROW.match(line.rstrip())
        if not m:
            return None
        nr, flag, size, to, at, frm, date, title = m.groups()
        return ListRow(int(nr), clean(flag, MAX_FIELD), int(size), clean(to, MAX_FIELD), clean(at, MAX_FIELD),
                       clean(frm, MAX_FIELD), date, clean((title or '').strip(), MAX_TITLE))

    def read_end(self, line: str) -> Optional[int]:
        if len(line) > MAX_LINE:
            return None
        m = self._END.match(line.strip())
        return int(m.group(1)) if m else None


FORMATS = {f.name: f for f in (PoptFormat(),)}


# ---------------------------------------------------------------------- tolerant fallback (unknown boxes)
# User (via KOORDINATION, 22.12.): many box programs (WinBox, DieBox, ...) have formats we do not know. Without a
# rule line a tolerant parser reads a list, but only where it is sure; otherwise nothing is guessed.
LOOSE_MIN_BLOCK = 3     # consecutive list-like lines before anything is taken

# R73 (KOORDINATION RE-DOLLAR): '\Z', not '$' - '$' also matches before a last '\n'
_CALL = re.compile(r'^(?:[A-Z]{1,2}\d|\d[A-Z])[A-Z0-9]{0,1}\d?[A-Z]{1,4}(?:-\d{1,2})?\Z')
_DATE = re.compile(r'^(?:\d{1,2}\.\d{1,2}\.(?:\d{2,4})?|\d{1,2}-[A-Za-z]{3}(?:-\d{2,4})?|\d{2}-\d{2}(?:-\d{2,4})?'
                   r'|\d{4}/\d{4}|\d{1,2}/\d{1,2}(?:/\d{2,4})?)\Z')
_TIME = re.compile(r'^\d{1,2}:\d{2}(?::\d{2})?[zZ]?\Z')
_NUM = re.compile(r'^\d{1,9}\Z')
_ADDR = re.compile(r'^([A-Za-z0-9#._-]{0,12})@([A-Za-z0-9#._-]{1,40})\Z')
_PROMPT = re.compile(r'^.{0,60}?(?:-->|=>|>)\s*\Z')
_WORD = re.compile(r'^[A-Za-z][A-Za-z0-9]{1,11}\Z')       # a plain word right before '@BBS'


def is_call(token: str) -> bool:
    return bool(_CALL.match(token.upper()))


# GCV-60 (KOORDINATION>BBS-310): the page stop of a box - an 'A' choice (abort / cancel, any language) and an end
# like '-->' / '--' / '>'. Known forms: '-- more, A=abort --' (TESTWACHE-213), 'ENTER=continue, A=Abort -->' (FBB
# language file, the form only), ' # (A)=Cancel, (R)=Read, (Return)=continue -->' (PoPT, 11 languages)
_PAGE_STOP = re.compile(r'^\s*(?:#\s*)?(?:.{0,60}?[\s,(-])?\(?A\)?\s*=\s*\w.{0,80}?(?:-->|--|>)\s*\Z', re.I)
PAGE_STOP_MAX = 120


def is_page_stop(line: str) -> bool:
    """ a page stop line of a box: skipped, it neither ends a list block nor is a list row (GCV-60) """
    line = str(line or '')
    return 0 < len(line) <= PAGE_STOP_MAX and bool(_PAGE_STOP.match(line))


def is_prompt(line: str) -> bool:
    """ a box prompt: short, ends with '>', '=>' or '-->', names a call ('de MD1BBS>', '(MD1USR)-->') """
    line = line.strip()
    if not line or len(line) > 60 or not _PROMPT.match(line) or line.startswith('>'):
        return False
    return any(is_call(t) for t in re.split(r'[\s()<>=\-:]+', line.rstrip('>=- ')) if t)


def parse_loose(line: str) -> Optional[ListRow]:
    """ one line of an unknown list, or None when it is not clearly a list line:
        it starts with the mail number and has a date and at least one call or 'TO@BBS'.
        A field that is not clear stays empty (from: only with exactly one call outside 'TO@BBS'). """
    if len(line) > MAX_LINE:
        return None
    tokens = line.split()
    if len(tokens) < 3 or not _NUM.match(tokens[0]):
        return None
    nr = int(tokens[0])
    to = at = ''
    calls, nums, date_i, last_i = [], [], None, 0
    for i, tok in enumerate(tokens[1:], start=1):
        m = _ADDR.match(tok)
        if m and not to:
            to, at, last_i = m.group(1), m.group(2), i
            if not m.group(1) and i > 1:
                prev = tokens[i - 1]        # 'MD1USR @MD1BBS', 'ALL @DEU': the word right before is the address
                if calls and calls[-1] == prev:
                    to = calls.pop()
                elif _WORD.match(prev) and not _DATE.match(prev):
                    to = prev
        elif _DATE.match(tok) and date_i is None:
            date_i = last_i = i
        elif _TIME.match(tok) and date_i is not None and i == date_i + 1:
            last_i = i
        elif is_call(tok):
            calls.append(tok)
            last_i = i
        elif _NUM.match(tok):
            nums.append(int(tok))
            last_i = i
        elif date_i is not None:
            break                   # text after the date: the title starts
    if date_i is None or not (calls or to):
        return None
    frm = calls[0] if len(calls) == 1 else ''
    if not to and len(calls) == 2:
        frm = ''                    # 'to from' or 'from to'? unknown order: nothing guessed
    size = nums[0] if len(nums) == 1 else 0
    date = ' '.join(tokens[date_i:date_i + 2]) if (date_i + 1 < len(tokens)
                                                  and _TIME.match(tokens[date_i + 1])) else tokens[date_i]
    title = ' '.join(tokens[last_i + 1:])
    return ListRow(nr, '', size, clean(to, MAX_FIELD), clean(at, MAX_FIELD), clean(frm, MAX_FIELD),
                   clean(date, MAX_FIELD + 8), clean(title, MAX_TITLE), clean(' '.join(tokens), MAX_RAW))


def loose_block_ok(rows) -> bool:
    """ a block is taken only with LOOSE_MIN_BLOCK lines or more and distinct numbers """
    nrs = [r.nr for r in rows]
    return len(rows) >= LOOSE_MIN_BLOCK and len(set(nrs)) == len(nrs)
