""" UDB LIST [pattern] [page] (R74, user wish): the calls of the user DB, sorted, several columns, one page at a
time (radio bandwidth). Only for a sysop with SYS login (the calls are data of third parties); the rights check is
the caller's (cli_cmd_userDB). Pure: no I/O, no Tk, no log. """
import fnmatch
import re

PAGE_CALLS = 60                 # calls per page: 10 lines of 6 columns
COLUMNS = 6
COL_WIDTH = 11                  # a call has at most 9 characters (6 + '-15'); 6 * 11 = 66 < 79
PATTERN_MAX = 12
_PATTERN_RE = re.compile(r'[A-Z0-9/*?-]{1,%d}' % PATTERN_MAX)
_PAGE_RE = re.compile(r'[0-9]{1,5}')


def parse_args(args) -> tuple:
    """ args after LIST -> (pattern or '', page >= 1) or None for a bad argument """
    rest = [str(a).strip().upper() for a in args if str(a).strip()]
    if len(rest) > 2:
        return None
    if len(rest) == 1 and _PAGE_RE.fullmatch(rest[0]):
        rest = ['', rest[0]]
    pattern = rest[0] if rest else ''
    page = rest[1] if len(rest) == 2 else '1'
    if (pattern and not _PATTERN_RE.fullmatch(pattern)) or not _PAGE_RE.fullmatch(page) or int(page) < 1:
        return None
    return pattern, int(page)


def matching(calls, pattern: str) -> list:
    """ sorted calls (without 'ALL'); pattern with * and ?, no wildcard = prefix """
    pat = pattern or '*'
    if not any(ch in pat for ch in '*?'):
        pat += '*'
    return sorted(c for c in {str(c).upper() for c in calls} if c and c != 'ALL' and fnmatch.fnmatchcase(c, pat))


def page_lines(calls: list, page: int) -> tuple:
    """ (lines of this page, number of pages); a page past the end: no lines """
    pages = max(1, -(-len(calls) // PAGE_CALLS))
    part = calls[(page - 1) * PAGE_CALLS:page * PAGE_CALLS]
    lines = []
    for i in range(0, len(part), COLUMNS):
        lines.append(''.join(c[:COL_WIDTH - 1].ljust(COL_WIDTH) for c in part[i:i + COLUMNS]).rstrip())
    return lines, pages


def udb_list(calls, args, tr) -> str:
    """ the whole answer (CR line ends). tr(key) -> text of the string table:
        cli_udb_list_syntax, cli_udb_list_none, cli_udb_list_head ({pattern} {n} {page} {pages}),
        cli_udb_list_more ({cmd}) """
    parsed = parse_args(args)
    if parsed is None:
        return '\r' + tr('cli_udb_list_syntax') + '\r'
    pattern, page = parsed
    found = matching(calls, pattern)
    if not found:
        return '\r' + tr('cli_udb_list_none').format(pattern=pattern or '*') + '\r'
    pages = page_lines(found, 1)[1]
    page = min(page, pages)             # E12.75: a page past the end shows the last one (was 'page 2/1', empty)
    lines, pages = page_lines(found, page)
    out = [tr('cli_udb_list_head').format(pattern=pattern or '*', n=len(found), page=page, pages=pages)]
    out += lines
    if page < pages:
        out.append(tr('cli_udb_list_more').format(cmd=('UDB LIST ' + (pattern + ' ' if pattern else '') +
                                                        str(page + 1))))
    return '\r' + '\r'.join(out) + '\r'
