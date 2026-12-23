"""
Read facade of the BBS sysop area in System-Web (R43 stage A, read only; DEV-BBS/berichte/SKIZZE_BBS_SYSOP_WEB.md).

The page lives in SYS-Web, never in BBS-Web: a BBS account is never sysop (user decision H6). DEV-Web calls the
functions below behind its own login, roles and checks; nothing here knows about HTTP.

Rules:
* read only: no function here changes the BBS, the queue or the DB (stage B actions come with their own module
  after DEV-Security, SECURITY>BBS-28);
* allowlist: every answer is built field by field from fixed names (FIELDS); no password, S&F or FWDNEG secret,
  no header or path of a PN, no PN text and no PN subject (None; reading a PN is a stage B action with audit);
* fail closed: a section that fails gives None for that section only - never partial data, never an exception
  into the request; one throttled ERROR line per section and error class, without calls or text from the net;
* texts from the network are made one display line (no control characters, length limited); addresses in
  error texts are masked (core.notify.targets.mask_ips);
* fp(row): fingerprint over the visible fields of a row; a stage B action sends it back and gets 409 when the
  row changed in between (WEB>BBS-13).
"""
import hashlib
import json
import logging

from bbs.bbs_charset import display_addr, display_text
from bbs.bbs_hold import BBSHold, clean_body
from bbs.bbs_status import PENDING_FLAGS
from cfg.log_helpers import log_throttled
from cfg.logger_config import logger

TYP_PN = 'P'
TYP_BL = 'B'
LIST_MAX = 500              # rows of the partner, queue and hold lists
PAGE_MAX = 50               # rows of one mail page (keyset 'before', like BBS-Web)
SUBJECT_MAX = 80
REASON_MAX = 120
SUBJECT_FILTER_MAX = 40
BODY_MAX = 64 * 1024        # characters of a bulletin text shown
HOLD_LOG_MAX = 100
QUEUE_DONE_FLAGS = ('S+', 'DL')     # sent / deleted: not in the queue view
MAIL_HIDDEN_FLAGS = ('DL',)         # deleted mails are not listed; held ones are, the hold view tells why

# visible fields per section (the allowlist; DEV-Web builds the page from these names)
FIELDS = {
    'overview': ('bbs_call', 'h_addr', 'fwd_on', 'fwd_paused', 'active', 'new', 'hold', 'queue', 'partners',
                 'errors'),
    'partner': ('call', 'port_id', 'state', 'progress', 'q_pn', 'q_bl', 'last_ts', 'last_ok', 'next_ts',
                'errors', 'reason'),
    'queue': ('fwd_id', 'bid', 'partner', 'typ', 'from_call', 'to_call', 'to_bbs', 'subject', 'subject_hidden',
              'size', 'flag', 'pending', 'tx_ts'),
    'hold': ('bid', 'typ', 'frm', 'to', 'subject', 'subject_hidden', 'size', 'reason', 'reason_arg', 'rx_ts'),
    'hold_log': ('ts', 'bid', 'action', 'reason', 'by', 'via'),
    'mail': ('mid', 'bid', 'typ', 'from_call', 'from_bbs', 'to_call', 'to_bbs', 'subject', 'subject_hidden', 'size',
             'rx_ts', 'new'),
    'bulletin': ('mid', 'bid', 'from_call', 'from_bbs', 'to_call', 'to_bbs', 'subject', 'size', 'rx_ts', 'body'),
}

# minimum SYS-Web role per (route, action); the server checks against this table, unknown -> 400 (WEB>BBS-13).
# Stage A has only reads; stage B rows are added per step (decisions F1-F4, SECURITY>BBS-28).
ROLES = {
    ('overview', 'read'): 'viewer',
    ('partners', 'read'): 'viewer',
    ('queue', 'read'): 'viewer',
    ('hold', 'read'): 'viewer',
    ('mail', 'read'): 'viewer',
    ('bulletin', 'read'): 'viewer',
    # stage B2, hold (decision F3, WEB>BBS-16): operator may hold a mail, only admin releases, discards or restores
    ('hold', 'set'): 'operator',
    ('hold', 'release'): 'admin',
    ('hold', 'discard'): 'admin',
    ('hold', 'restore'): 'admin',
    # stage B3, mails (decision F2): only to the trash and back (BBS.get_mail_trash), admin
    ('mail', 'trash'): 'admin',
    ('mail', 'untrash'): 'admin',
}

_WEB_IN_FIELDS = ('mid', 'bid', 'from_call', 'from_bbs', 'to_call', 'to_bbs', 'subject', 'size', 'time', 'rx_time',
                  'new')


# --- helpers ---------------------------------------------------------------------------------------------------
def _line(value, max_len: int = SUBJECT_MAX) -> str:
    """ one display line of a text from the network: decoded (UTF-8 / CP437 / cp1252 / latin-1), no control
        characters, length limited """
    text = display_text(value if value is not None else '')
    text = ''.join(ch if ch.isprintable() else '?' for ch in text)
    return text if len(text) <= max_len else text[:max_len - 1] + '…'


def _subject(typ, value):
    """ SECURITY (stage A, review b17756922): the subject of a private mail is private like its text - only a
        bulletin shows it; a PN (and any other type, e.g. NTS 'T') gives None """
    return _line(value) if display_addr(typ).upper() == TYP_BL else None


def _hidden(typ) -> bool:
    return display_addr(typ).upper() != TYP_BL


def _call(value) -> str:
    return _line(display_addr(value), 12)


def _addr(value) -> str:
    return _line(display_addr(value), 60)


def _num(value) -> int:
    if isinstance(value, bool):
        return int(value)
    try:
        return max(0, int(value))
    except (TypeError, ValueError):
        return 0


def _ts(value):
    """ epoch seconds (int) or None; datetime and SQL time strings are accepted """
    if value is None or value == '':
        return None
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return int(value) if value > 0 else None
    stamp = getattr(value, 'timestamp', None)
    if callable(stamp):
        try:
            return int(stamp())
        except (OverflowError, OSError, ValueError):
            return None
    try:
        from datetime import datetime
        from cfg.constant import SQL_TIME_FORMAT
        return int(datetime.strptime(str(value), SQL_TIME_FORMAT).timestamp())
    except (ValueError, OverflowError, OSError):
        return None


def _mask(text: str) -> str:
    try:
        from core.notify.targets import mask_ips
        return mask_ips(text)
    except ImportError:         # pragma: no cover - part of PoPT; without it no address text at all
        return ''


def _pick(section: str, row: dict) -> dict:
    """ only the allowlisted fields, in their order """
    return {name: row.get(name) for name in FIELDS[section]}


def _before(value):
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        return None
    return value


def fp(row: dict) -> str:
    """ fingerprint of a row as shown (stage B: the action sends it back; changed row -> 409) """
    data = json.dumps(row, sort_keys=True, ensure_ascii=True, default=str).encode('ascii')
    return hashlib.sha256(data).hexdigest()[:16]


def _with_fp(row: dict) -> dict:
    row['fp'] = fp(row)
    return row


# --- facade ----------------------------------------------------------------------------------------------------
class BbsSysopRead:
    """ get_bbs: function returning the running BBS (or None). Every public function returns a plain dict or None
        (not available). """

    def __init__(self, get_bbs):
        self._get_bbs = get_bbs

    # one guard for every section
    def _section(self, name: str, fnc, *args):
        try:
            return fnc(*args)
        except Exception as ex:     # noqa: BLE001  fail closed: this section is "not available", nothing else
            log_throttled(logger, logging.ERROR, ('bbs_web_sysop', name, type(ex).__name__),
                          f'BBS sysop web: section {name} not available ({type(ex).__name__})')
            return None

    def _bbs(self):
        bbs = self._get_bbs() if callable(self._get_bbs) else None
        if bbs is None:
            raise LookupError('no BBS')
        return bbs

    def _db(self):
        db = self._bbs().get_db()
        if db is None:
            raise LookupError('no database')
        return db

    # ------------------------------------------------------------------ overview / partners (memory only)
    def overview(self):
        return self._section('overview', self._overview)

    def _overview(self) -> dict:
        snap = self._bbs().get_status_snapshot() or {}
        partners = list(snap.get('partners') or [])
        row = dict(bbs_call=_call(snap.get('bbs_call')), h_addr=_addr(snap.get('h_addr')),
                   fwd_on=bool(snap.get('fwd_on')), fwd_paused=bool(snap.get('fwd_paused')),
                   active=_num(snap.get('active')),
                   new=None if snap.get('new') is None else _num(snap.get('new')),
                   hold=None if snap.get('hold') is None else _num(snap.get('hold')),
                   queue=_num(snap.get('queue')), partners=len(partners) + _num(snap.get('more')),
                   errors=len([p for p in partners if (p or {}).get('state') == 'error']))
        return _pick('overview', row)

    def partners(self):
        return self._section('partners', self._partners)

    def _partners(self) -> dict:
        snap = self._bbs().get_status_snapshot() or {}
        items = []
        for part in list(snap.get('partners') or [])[:LIST_MAX]:
            part = part if isinstance(part, dict) else {}
            port = part.get('port_id')
            row = dict(call=_call(part.get('call')),
                       port_id=port if isinstance(port, int) and not isinstance(port, bool) else None,
                       state=_line(part.get('state'), 16), progress=_line(part.get('progress'), 8),
                       q_pn=_num(part.get('q_pn')), q_bl=_num(part.get('q_bl')),
                       last_ts=_ts(part.get('last_ts')), last_ok=None if part.get('last_ok') is None
                       else bool(part.get('last_ok')),
                       next_ts=_ts(part.get('next_ts')), errors=_num(part.get('errors')),
                       reason=_mask(_line(part.get('reason'), REASON_MAX)))
            items.append(_with_fp(_pick('partner', row)))
        return {'items': items, 'more': _num(snap.get('more'))}

    # ------------------------------------------------------------------ forward queue (DB)
    def queue(self, partner: str = ''):
        return self._section('queue', self._queue, partner)

    def _queue(self, partner: str) -> dict:
        partner = display_addr(partner or '').upper()
        rows = self._db().pms_get_active_fwd_q_for_GUI() or []
        items = []
        total = 0
        for row in rows:
            (fwd_id, bid, from_call, _from_bbs_call, to_call, to_bbs_call, fwd_bbs_call, typ, subject, size, flag,
             tx_time) = tuple(row)[:12]
            flag = display_addr(flag)
            if flag in QUEUE_DONE_FLAGS:
                continue
            fwd_call = display_addr(fwd_bbs_call).upper()
            if partner and fwd_call != partner:
                continue
            total += 1
            if len(items) >= LIST_MAX:
                continue
            item = dict(fwd_id=_line(fwd_id, 24), bid=_line(bid, 16), partner=_call(fwd_call),
                        typ=_line(typ, 2), from_call=_call(from_call), to_call=_call(to_call),
                        to_bbs=_addr(to_bbs_call), subject=_subject(typ, subject), subject_hidden=_hidden(typ),
                        size=_num(size), flag=_line(flag, 3),
                        pending=flag in PENDING_FLAGS, tx_ts=_ts(tx_time))
            items.append(_with_fp(_pick('queue', item)))
        return {'items': items, 'total': total}

    # ------------------------------------------------------------------ hold (DB, via BBSHold)
    def hold(self):
        return self._section('hold', self._hold)

    def _hold(self) -> dict:
        hold = BBSHold(self._db())
        items = []
        for entry in hold.list(LIST_MAX):
            row = dict(bid=_line(entry.get('bid'), 16), typ=_line(entry.get('typ'), 2), frm=_addr(entry.get('frm')),
                       to=_addr(entry.get('to')), subject=_subject(entry.get('typ'), entry.get('subject')),
                       subject_hidden=_hidden(entry.get('typ')),
                       size=_num(entry.get('size')),
                       reason=_line(entry.get('reason'), 40), reason_arg=_line(entry.get('reason_arg'), 40),
                       rx_ts=_ts(entry.get('rx_ts')))
            items.append(_with_fp(_pick('hold', row)))
        log = []
        for entry in hold.log(HOLD_LOG_MAX):
            row = dict(ts=_ts(entry.get('ts')), bid=_line(entry.get('bid'), 16), action=_line(entry.get('action'), 12),
                       reason=_line(entry.get('reason'), 40), by=_call(entry.get('by')),
                       via=_line(entry.get('via'), 8))
            log.append(_pick('hold_log', row))
        return {'items': items, 'log': log}

    # ------------------------------------------------------------------ mails (DB, headers only)
    def mail(self, typ: str, before=None, subject: str = '', to_call: str = ''):
        """ incoming PN or BL, newest first, PAGE_MAX per page; headers only (no PN text in stage A) """
        return self._section('mail', self._mail, typ, before, subject, to_call)

    def _mail(self, typ, before, subject, to_call) -> dict:
        if typ not in (TYP_PN, TYP_BL):
            return {'items': [], 'next': None}
        # no subject search in PNs: the hits would tell the private subject (SECURITY, review b17756922)
        subject_like = None if typ == TYP_PN else (str(subject or '').strip()[:SUBJECT_FILTER_MAX] or None)
        to_call = display_addr(to_call or '').strip().upper()[:12] or None
        rows = self._db().bbs_web_in_page(typ, to_call=to_call, subject_like=subject_like,
                                          exclude_flags=MAIL_HIDDEN_FLAGS, before_id=_before(before),
                                          limit=PAGE_MAX) or []
        items = []
        for raw in rows[:PAGE_MAX]:
            src = dict(zip(_WEB_IN_FIELDS, raw))
            mid = src.get('mid')
            if isinstance(mid, bool) or not isinstance(mid, int):
                continue
            row = dict(mid=mid, bid=_line(src.get('bid'), 16), typ=typ, from_call=_call(src.get('from_call')),
                       from_bbs=_addr(src.get('from_bbs')), to_call=_call(src.get('to_call')),
                       to_bbs=_addr(src.get('to_bbs')), subject=_subject(typ, src.get('subject')),
                       subject_hidden=_hidden(typ),
                       size=_num(src.get('size')), rx_ts=_ts(src.get('rx_time')), new=bool(src.get('new')))
            items.append(_with_fp(_pick('mail', row)))
        nxt = items[-1]['mid'] if len(rows) >= PAGE_MAX and items else None
        return {'items': items, 'next': nxt}

    def bulletin(self, mid):
        """ one bulletin with its text; never a PN (that is a stage B action: admin, switch, sudo, audit) """
        return self._section('bulletin', self._bulletin, mid)

    def _bulletin(self, mid):
        if isinstance(mid, bool) or not isinstance(mid, int) or mid <= 0:
            return None
        row = self._db().bbs_web_in_get(mid, TYP_BL, to_call=None, exclude_flags=MAIL_HIDDEN_FLAGS)
        if not row:
            return None
        src = dict(zip(_WEB_IN_FIELDS + ('header', 'msg'), row))
        if src.get('mid') != mid:
            return None
        from bbs.bbs_fnc import display_body
        body = display_text(clean_body(display_body(src.get('header'), src.get('msg'), src.get('subject'))))
        if len(body) > BODY_MAX:
            body = body[:BODY_MAX] + '\n…'
        out = dict(mid=mid, bid=_line(src.get('bid'), 16), from_call=_call(src.get('from_call')),
                   from_bbs=_addr(src.get('from_bbs')), to_call=_call(src.get('to_call')),
                   to_bbs=_addr(src.get('to_bbs')), subject=_line(src.get('subject')), size=_num(src.get('size')),
                   rx_ts=_ts(src.get('rx_time')), body=body)
        return _with_fp(_pick('bulletin', out))
