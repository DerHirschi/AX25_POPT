""" List and read formats of mail boxes, as pure line parsers (no Tk, no I/O).

A format knows
  - is_rule(line):    the line that starts a list block (below the column header),
  - parse_row(line):  one list line -> ListRow or None,
  - read_end(line):   the end marker of an 'R n' output -> the message number, or None.

The column header itself is translated by the boxes (e.g. PoPT 'box_lm_header'), so a block is recognised by the
rule line and the form of the rows, never by the header text. """
import re
from typing import NamedTuple, Optional


class ListRow(NamedTuple):
    nr: int
    flag: str          # type/status as the box shows it, e.g. 'B', 'P', 'PN'
    size: int
    to: str
    at: str
    frm: str
    date: str          # as shown, e.g. '1221/2315'
    title: str


class PoptFormat:
    """ PoPT box (cli/cli_frontends/cliBOX.py): rule '===== ==== ====== ...', rows
        f"{nr:<5} {flag:<4} {size:<6} {to:<6}@{bbs:<6} {from:<6} {MMDD}/{HHMM} {title}"[:79],
        end of 'R n': '--- <text> #<nr> <text> BID:<bid> ---' (translated text, same form). """
    name = 'popt'
    _RULE = re.compile(r'^=====\s+====\s+======\s+======\s+======\s+======\s+====/====\s+======\s*$')
    _ROW = re.compile(r'^(\d{1,9})\s+(\S{1,4})\s+(\d{1,9})\s+(\S*?)\s*@(\S*)\s+(\S+)\s+(\d{4}/\d{4})(?:\s(.*))?$')
    _END = re.compile(r'^---\s.*#(\d{1,9})\s.*\sBID:\S*\s---\s*$')

    def is_rule(self, line: str) -> bool:
        return bool(self._RULE.match(line))

    def parse_row(self, line: str) -> Optional[ListRow]:
        m = self._ROW.match(line.rstrip())
        if not m:
            return None
        nr, flag, size, to, at, frm, date, title = m.groups()
        return ListRow(int(nr), flag, int(size), to, at, frm, date, (title or '').strip())

    def read_end(self, line: str) -> Optional[int]:
        m = self._END.match(line.strip())
        return int(m.group(1)) if m else None


FORMATS = {f.name: f for f in (PoptFormat(),)}
