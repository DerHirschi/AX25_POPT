"""
The bulletins of the BBS as newsgroups for NNTP (doc/protokolle/bbs_nntp.md 2.3, 3.3-3.6, 6.3). Tk-free.

- A group is a rubric with at least one visible bulletin (typ 'B', flag not DL/H): '<prefix>.<rubric>', the rubric
  in lower case (default) or as in the box (group_case 'upper', R68).
  The list is read at most once per GROUPS_TTL seconds and shared by every session of a server.
- Article number = MSGID. An article is rendered with maildrop.render(news=...) - the POP3 rules (no header
  injection, limits, charset, flowed text, attachments).
- The overview never renders (SECURITY-280 N2): its fields come from the row, :bytes is the stored size and
  :lines the number of CR in the stored text (an estimate, RFC 3977 8.5 allows it).
- Wildmat (RFC 3977 4.2): only '*', '?', ',' and '!' are special; '[' and '\\' are ordinary characters; matched
  without recursion and without re (SECURITY-280 S1).
- Message-IDs: <BID@OWN.popt.invalid>, at most 250 bytes, printable ASCII, no '>' inside (S2); the BID is
  searched as a bound parameter only.
"""
import logging
import threading
import time
from collections import namedtuple
from email.utils import format_datetime

from bbs.mail_server.maildrop import (DOMAIN, MaildropOff, addr_part, body_files, clean, from_value, header_value,
                                      mail_date, message_id, render)
from cfg.log_helpers import log_throttled
from cfg.logger_config import logger

EXCLUDE = ('DL', 'H')
GROUPS_TTL = 60.0
GROUPS_MAX = 500
RUBRIC_MAX = 8
MSGID_MAX = 250
WILDMAT_MAX = 64
WILDMAT_STARS = 8
WILDMAT_ITEMS = 8
OVERVIEW_FMT = ('Subject:', 'From:', 'Date:', 'Message-ID:', 'References:', ':bytes', ':lines', 'Xref:full')
OVER_FIELDS = ('subject', 'from', 'date', 'message-id', 'references', ':bytes', ':lines', 'xref')
SUBJECT_MAX = 200
# NNTP_OVER_COLS of sql_db/db_bbs_nntp.py
O_MSGID, O_BID, O_FROM, O_FROM_BBS, O_TO, O_TO_BBS, O_SUBJECT, O_TIME, O_RX_TIME, O_SIZE, O_CR = range(11)

Group = namedtuple('Group', 'name rubric count low high first')


# ---------------------------------------------------------------------- names
def rubric_ok(rubric) -> bool:
    text = str(rubric or '')
    return 1 <= len(text) <= RUBRIC_MAX and text.isascii() and text.isalnum() and text == text.upper()


def group_name(prefix: str, rubric: str, case: str = 'lower') -> str:
    """ case 'upper' (R68): the rubric as the box writes it, bbs.AFU; else bbs.afu. The prefix is always lower """
    return f"{prefix}.{rubric.upper() if case == 'upper' else rubric.lower()}"


# ---------------------------------------------------------------------- wildmat
def wildmat_ok(pattern) -> bool:
    """ the limits of spec 5: at most 64 chars, 8 '*', 8 list items, printable ASCII """
    if not isinstance(pattern, str) or not pattern or len(pattern) > WILDMAT_MAX:
        return False
    if not all('!' <= ch <= '~' for ch in pattern):
        return False
    return pattern.count('*') <= WILDMAT_STARS and len(pattern.split(',')) <= WILDMAT_ITEMS


def _glob(pattern: str, text: str) -> bool:
    """ '*' and '?' only, linear: two pointers and one fall-back point (the last '*') """
    p = t = 0
    star, mark = -1, 0
    while t < len(text):
        if p < len(pattern) and (pattern[p] == '?' or pattern[p] == text[t]):
            p += 1
            t += 1
        elif p < len(pattern) and pattern[p] == '*':
            star, mark = p, t
            p += 1
        elif star >= 0:
            p = star + 1
            mark += 1
            t = mark
        else:
            return False
    while p < len(pattern) and pattern[p] == '*':
        p += 1
    return p == len(pattern)


def wildmat(pattern: str, name: str) -> bool:
    """ RFC 3977 4.2: the last element of the list that matches decides; '!' negates it """
    result = False
    for item in pattern.split(','):
        neg = item.startswith('!')
        if _glob(item[1:] if neg else item, name):
            result = not neg
    return result


# ---------------------------------------------------------------------- message-ids
def parse_msgid(text, own_call: str):
    """ '<BID@OWN.popt.invalid>' -> the BID, or None for a wrong form (501) / '' for another host (430) """
    if not isinstance(text, str) or len(text.encode('utf-8', 'replace')) > MSGID_MAX:
        return None
    if len(text) < 3 or text[0] != '<' or text[-1] != '>':
        return None
    inner = text[1:-1]
    if not inner or not all('!' <= ch <= '~' for ch in inner) or '>' in inner or '<' in inner:
        return None
    local, sep, domain = inner.rpartition('@')
    own = (addr_part(own_call, 12) or 'POPT') + '.' + DOMAIN
    if not sep or not local or domain.lower() != own.lower():
        return ''
    return local


def _field(value) -> str:
    """ an overview value: no TAB, CR or LF (RFC 3977 8.3.2) """
    return str(value).replace('\t', ' ').replace('\r', '').replace('\n', '')


# ---------------------------------------------------------------------- feed
class Newsfeed:
    """ the bulletins of one BBS for the sessions of one NNTP server (thread-safe: the group cache has a lock) """

    def __init__(self, db, own_call: str, own_bbs: str, cfg: dict, attachments=None, clock=time.time):
        self._db = db
        self.own_call, self.own_bbs = own_call, own_bbs
        self.cfg = cfg                          # the NNTP part of the config, read live
        self._attachments = attachments         # (bid) -> [(name, bytes)]
        self._clock = clock
        self._lock = threading.Lock()
        self._groups = None                     # [Group] of the last read
        self._read_at = -GROUPS_TTL - 1.0
        self.skipped = 0                        # rubrics not offered (no valid name): server state

    @property
    def prefix(self) -> str:
        return str(self.cfg.get('group_prefix') or 'bbs')

    @property
    def case(self) -> str:
        return 'upper' if self.cfg.get('group_case') == 'upper' else 'lower'

    def _call(self, what: str, fnc, *args, **kwargs):
        if self._db is None:
            return None
        try:
            return fnc(*args, **kwargs)
        except Exception as ex:     # noqa: BLE001 - the session answers 403, the server goes on
            log_throttled(logger, logging.WARNING, ('nntp_db', what, type(ex).__name__),
                          f'NNTP: database not usable ({what}: {type(ex).__name__})')
            return None

    # ------------------------------------------------------------------ groups
    def groups(self) -> list:
        """ [Group] sorted by name, read at most once per GROUPS_TTL; raises MaildropOff if the DB is off (also
        with an old list: DB off is 403 for every group command, spec 5) """
        with self._lock:
            now = self._clock()
            if self._groups is not None and now - self._read_at < GROUPS_TTL:
                return list(self._groups)
            rows = self._call('groups', getattr(self._db, 'bbs_nntp_groups', None), EXCLUDE, GROUPS_MAX) \
                if self._db is not None else None
            if rows is None:
                self._groups = None
                raise MaildropOff('groups')
            hide = self._hidden()
            out, bad = [], []
            for rubric, count, low, high, first in rows:
                if rubric in hide:
                    continue
                if not rubric_ok(rubric):
                    bad.append(rubric)
                    continue
                out.append(Group(group_name(self.prefix, rubric, self.case), rubric, int(count), int(low), int(high), first))
            skipped = len(bad)
            if skipped and skipped != self.skipped:
                # R68: which ones - shown with repr() and cut (a stored rubric may hold any byte), at most 5
                names = ', '.join(repr(str(r)[:RUBRIC_MAX + 4]) for r in bad[:5]) + (' ...' if skipped > 5 else '')
                logger.info(f'NNTP: {skipped} rubric(s) without a valid group name not offered: {names} (a group '
                            f'name needs {RUBRIC_MAX} letters or digits at most, upper case in the box)')
            self.skipped = skipped
            self._groups = sorted(out, key=lambda g: g.name)
            self._read_at = now
            return list(self._groups)

    def group(self, name: str):
        """ the Group of a name, None if it is not offered. R68 (live case, KOORDINATION>BBS-162): a name without a
            dot is taken as the rubric itself (GROUP AFU -> bbs.afu): readers subscribed by hand with the rubric
            names of the box. Only GROUP / LISTGROUP select by name; the answer names the group as listed (spec 3.3).
            The lists (LIST, NEWGROUPS) never show the short form. Any case (also with group_case 'upper'): a
            subscription of before the switch goes on working. """
        name = str(name or '').lower()
        groups = self.groups()
        for grp in groups:
            if grp.name.lower() == name:
                return grp
        if name and '.' not in name:
            for grp in groups:
                if grp.rubric.lower() == name:
                    return grp
        return None

    def description(self, grp: Group) -> str:
        return f'Rubrik {grp.rubric} (PoPT BBS {addr_part(self.own_call, 12) or "POPT"})'

    def stat(self, grp: Group) -> tuple:
        """ (count, low, high) now; an empty group gives (0, high + 1, high) with the last known high """
        res = self._call('stat', self._db.bbs_nntp_stat, grp.rubric, EXCLUDE)
        if res is None:
            raise MaildropOff('stat')
        count, low, high = res
        if not count:
            high = max(high, grp.high)
            return 0, high + 1, high
        return count, low, high

    def step(self, grp: Group, number: int, forward: bool = True) -> int:
        res = self._call('step', self._db.bbs_nntp_step, grp.rubric, int(number), bool(forward), EXCLUDE)
        if res is None:
            raise MaildropOff('step')
        return res

    def newgroups(self, since) -> list:
        """ the groups whose oldest visible article came after since (an aware datetime) """
        out = []
        for grp in self.groups():
            first = mail_date(grp.first)
            if first is not None and first > since:
                out.append(grp)
        return out

    # ------------------------------------------------------------------ numbers and overview
    def numbers(self, grp: Group, low: int = 0, high=None, limit: int = 1000) -> list:
        res = self._call('numbers', self._db.bbs_nntp_numbers, grp.rubric, low, high, EXCLUDE, limit)
        if res is None:
            raise MaildropOff('numbers')
        return res

    def over(self, grp, low: int = 0, high=None, limit: int = 1000) -> list:
        """ [(number, {field: value})] of a group range, never rendered """
        rows = self._call('over', self._db.bbs_nntp_over, grp.rubric, low, high, EXCLUDE, limit)
        if rows is None:
            raise MaildropOff('over')
        return [(int(r[O_MSGID]), self.over_fields(r)) for r in rows]

    def over_bid(self, bid: str):
        """ (number, fields) of the article with this BID, None if there is none """
        row = self._call('over_bid', self._db.bbs_nntp_over_bid, bid, EXCLUDE)
        if row is None:
            raise MaildropOff('over_bid')
        if not row or not self._offered(row[O_TO]):
            return None
        return int(row[O_MSGID]), self.over_fields(row)

    def dist_of(self, bid: str) -> str:
        """ R74 (KOORDINATION, user bug): the distributor of an offered bulletin with this BID (its to_bbs, first
            label, capitals), '' if there is none or the DB is off - the distributor of a reply in its group """
        row = self._call('over_bid', self._db.bbs_nntp_over_bid, bid, EXCLUDE) if self._db is not None else None
        if not row or not self._offered(row[O_TO]):
            return ''
        return str(row[O_TO_BBS] or '').strip().upper().split('.')[0]

    def _offered(self, rubric) -> bool:
        return rubric_ok(rubric) and rubric not in self._hidden()

    def _hidden(self) -> set:
        """ hide_rubrics in capitals, whatever reached the live config (R68 Testwache B) """
        return {str(h).strip().upper() for h in (self.cfg.get('hide_rubrics') or ())}

    def over_fields(self, row) -> dict:
        when = mail_date(row[O_TIME], row[O_RX_TIME])
        grp = group_name(self.prefix, str(row[O_TO] or ''), self.case)
        return {
            'subject': _field(header_value('Subject', clean(row[O_SUBJECT], SUBJECT_MAX))),
            'from': _field(header_value('From', from_value(row[O_FROM], row[O_FROM_BBS]))),
            'date': _field(format_datetime(when)) if when else '',
            'message-id': _field(message_id(row[O_BID], row[O_MSGID], self.own_call)),
            'references': '',
            ':bytes': str(max(0, int(row[O_SIZE] or 0))),
            ':lines': str(max(0, int(row[O_CR] or 0))),
            'xref': f'{addr_part(self.own_call, 12) or "POPT"} {grp}:{int(row[O_MSGID])}',
        }

    # ------------------------------------------------------------------ articles
    def article(self, number: int, grp=None):
        """ (number, group name, rendered bytes) of an offered bulletin, None if there is none; MaildropOff """
        row = self._call('get', self._db.bbs_nntp_get, int(number), grp.rubric if grp else None, EXCLUDE)
        return self._rendered(row)

    def article_by_bid(self, bid: str):
        row = self._call('by_bid', self._db.bbs_nntp_by_bid, bid, EXCLUDE)
        return self._rendered(row)

    def _rendered(self, row):
        if row is None:
            raise MaildropOff('get')
        if not row or not self._offered(row[4]):
            return None
        max_size = int(self.cfg.get('max_size', 2 * 1024 * 1024))
        files = body_files(row[8], max_size)
        if self._attachments is not None:
            try:
                have = {(name, len(data)) for name, data in files}
                files += [f for f in self._attachments(str(row[1] or '')) or ()
                          if (f[0], len(f[1] or b'')) not in have]
            except Exception:     # noqa: BLE001 - without the file the text still goes
                pass
        name = group_name(self.prefix, str(row[4]), self.case)
        data = render(row, self.own_call, self.own_bbs, files, max_size, news={'group': name})
        return int(row[0]), name, data
