"""
NETX T1 (bbs_netx.md 3.9.2): parser of FBB WP update lines (FBB docwp.htm), replaces the unused extract_wp_data.

    On <yymmdd> <CALL>/<U|G|I> @ <haddr> zip <zip> <name> <qth>

One line per entry; a missing /X is read as /G. '?' is an unknown field and is never returned. Printable Latin-1
only (no control sign); call, home BBS and zip strict ASCII, name and QTH free text (a UTF-8 sign is mended, see
_free, then spelled out in 7 bit by ascii7; KOORDINATION>BBS-290); a line over LINE_MAX characters or of any other shape is skipped and counted.
A call is 2-6 signs A-Z/0-9 like everywhere in the BBS (bbs_submit.CALL_RE, AX.25): CB calls with three or more
letters before the digit, without a digit or of digits only are calls (BBS-290, the ham pattern dropped them). Query lines (a call and '?',
no '@') are counted and returned apart: only the WP server answers them (T4). At most MAIL_MAX bytes and
LINES_MAX lines of a mail are read. Pure: no DB, no network, no clock but the one given.

    parse(text, now) -> WpResult(rows, queries, skipped, cut)
    rows: [dict(call, kind, date, haddr?, zip?, name?, qth?)] - date as datetime.date, kind 'U' / 'G' / 'I'

T4 (bbs_netx.md 3.11.2): the answer of a WP server - the FBB answer form 'On <yymmdd> <CALL> @ ...' (no /X) and the
update form both count; the trailer '[ From WP @ <box> ]' and '***  <call> not found.' are skipped silently (not
counted); query lines are not taken; names and QTH come unfiltered from foreign boxes (a prompt was seen as a name):
a line with a prompt or markup character in name or QTH is dropped.

    parse_answer(text, now) -> WpResult (queries always [])
"""
import datetime
import re
from collections import namedtuple

LINE_MAX = 120
MAIL_MAX = 64 * 1024
LINES_MAX = 1000
NAME_MAX = 12
QTH_MAX = 30
HADDR_MAX = 64
FUTURE_DAYS = 1

WpResult = namedtuple('WpResult', 'rows queries skipped cut')

CALL = r'[A-Z0-9]{2,6}'      # = bbs_submit.CALL_RE / fnc.ax25_fnc (CB-capable), also bbs_wp_out and bbs_wp_server
_CALL = CALL
_LINE_RE = re.compile(r'^On (\d{6}) (' + _CALL + r')(?:-\d{1,2})?(?:/([UGI]))? @ (\S+) zip (\S+)(?: (\S+))?(?: (.+))?\Z')
_QUERY_RE = re.compile(r'^(?:ON \d{6} )?(' + _CALL + r')(?:-\d{1,2})?(?:/[UGI])? \?\Z')
_HADDR_RE = re.compile(r'^' + _CALL + r'(?:\.#?[A-Z0-9-]{1,8}){0,6}\Z')
_ZIP_RE = re.compile(r'^[A-Za-z0-9-]{1,10}\Z')
_PRINTABLE = re.compile(r'^[\x20-\x7e\xa0-\xff]*\Z')       # printable Latin-1 (BBS-290: a name with an umlaut)
_ASCII = {'ä': 'ae', 'ö': 'oe', 'ü': 'ue', 'Ä': 'Ae', 'Ö': 'Oe', 'Ü': 'Ue', 'ß': 'ss', 'é': 'e', 'è': 'e',
          'à': 'a', 'ç': 'c', 'ñ': 'n', 'ø': 'o', 'å': 'a', 'Æ': 'Ae', 'æ': 'ae'}


def ascii7(text) -> str:
    """ 7-bit printable ASCII: common letters spelled out, anything else dropped, no '?' (that means unknown) """
    out = ''.join(_ASCII.get(ch, ch) for ch in str(text or ''))
    return ' '.join(''.join(ch for ch in out if ' ' <= ch <= '~' and ch != '?').split())


def _free(value: str) -> str:
    """ name / QTH (free text): a UTF-8 text read as Latin-1 ('JÃ¼rgen') becomes 'Jürgen'; Latin-1 stays """
    try:
        return value.encode('latin-1').decode('utf-8')
    except (UnicodeEncodeError, UnicodeDecodeError):
        return value


def _date(text: str):
    try:
        return datetime.datetime.strptime(text, '%y%m%d').date()
    except ValueError:
        return None


def _known(value) -> bool:
    return bool(value) and value != '?'


def parse_line(line: str, today: datetime.date):
    """ -> ('row', dict) / ('query', call) / ('skip', None) / ('empty', None) """
    line = line.strip()
    if not line:
        return 'empty', None
    if len(line) > LINE_MAX or not _PRINTABLE.match(line):
        return 'skip', None
    query = _QUERY_RE.match(line.upper())
    if query:
        return 'query', query.group(1)
    m = _LINE_RE.match(line)
    if not m:
        return 'skip', None
    date_s, call, kind, haddr, zip_code, name, qth = m.groups()
    date = _date(date_s)
    if date is None or date > today + datetime.timedelta(days=FUTURE_DAYS):
        return 'skip', None
    row = {'call': call, 'kind': kind or 'G', 'date': date}
    haddr = haddr.upper()
    if _known(haddr):
        if len(haddr) > HADDR_MAX or not _HADDR_RE.match(haddr):
            return 'skip', None
        row['haddr'] = haddr
    if _known(zip_code):
        if not _ZIP_RE.match(zip_code):
            return 'skip', None
        row['zip'] = zip_code
    # BBS-290: free text spelled out in 7 bit ('Jürgen' -> 'Juergen'; the user DB keeps 7 bit and dropped the sign)
    name = ascii7(_free(name)) if _known(name) else ''
    if _known(name):
        row['name'] = name[:NAME_MAX]
    qth = ascii7(_free(qth)) if qth is not None else ''
    if _known(qth):
        row['qth'] = qth[:QTH_MAX]
    return 'row', row


def parse(text, now=None) -> WpResult:
    """ a WP mail (bytes or str) -> WpResult """
    if isinstance(text, (bytes, bytearray)):
        raw = bytes(text)
        cut = len(raw) > MAIL_MAX
        text = raw[:MAIL_MAX].decode('latin-1')
    else:
        text = str(text or '')
        cut = len(text) > MAIL_MAX
        text = text[:MAIL_MAX]
    now = datetime.datetime.now() if now is None else now
    today = now.date() if isinstance(now, datetime.datetime) else now
    lines = text.replace('\r\n', '\r').replace('\n', '\r').split('\r')
    if len(lines) > LINES_MAX:
        lines, cut = lines[:LINES_MAX], True
    rows, queries, skipped = [], [], 0
    for line in lines:
        what, value = parse_line(line, today)
        if what == 'row':
            rows.append(value)
        elif what == 'query':
            queries.append(value)
        elif what == 'skip':
            skipped += 1
    return WpResult(rows, queries, skipped, cut)


_TRAILER_RE = re.compile(r'^\[ From WP @ \S+ \]\Z')
_NOT_FOUND_RE = re.compile(r'^\*\*\* +\S* ?not found\.\Z')
_PROMPT_CHARS = set('<>()[]{}:$|\\#*')


def _plain(value) -> bool:
    return not value or not (set(value) & _PROMPT_CHARS)


def parse_answer(text, now=None) -> WpResult:
    """ an answer PN of a WP server (bytes or str) -> WpResult; see the module head """
    res = parse(text, now)
    rows = [r for r in res.rows if _plain(r.get('name')) and _plain(r.get('qth'))]
    skipped = res.skipped + len(res.rows) - len(rows) + len(res.queries)
    if isinstance(text, (bytes, bytearray)):
        text = bytes(text)[:MAIL_MAX].decode('latin-1')
    lines = str(text or '')[:MAIL_MAX].replace('\r\n', '\r').replace('\n', '\r').split('\r')
    quiet = sum(1 for ln in lines if _TRAILER_RE.match(ln.strip()) or _NOT_FOUND_RE.match(ln.strip()))
    return WpResult(rows, [], max(0, skipped - quiet), res.cut)
