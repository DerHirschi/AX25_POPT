"""
BBS read facade for BBS-Web (draft by DEV-Web for DEV-BBS, BBS>WEB-1; PLAN_WEB §3.3).

Rules (DEV-Plan-Headless conditions a-e, DEV-BBS BBS>WEB-1):
* read only, database level only: no import of bbs_main, core, ports or connections;
* short queries, keyset pages (before_id = MSGID of the last row, newest first), at most
  MAX_LIMIT rows - long queries hold the DB lock and slow down the forward;
* a PN is only ever selected with to_call = the logged-in base call in the WHERE clause;
* deleted (DL) and held (H) mails never appear;
* subject and text stay bytes (B0.11); the web decodes them per user (PLAN_WEB B2);
* the shape of the later core/iface commands (C2): names bbs.list/bbs.read/bbs.outbox/
  bbs.rubrics/bbs.new_count, minimum role per command, JSON-ready copies as result.

The database object provides the page queries of DEV-DB (WEB>DB-2):
    bbs_web_in_page(typ, to_call, subject_like, exclude_flags, before_id, limit)
    bbs_web_in_count(typ, to_call, subject_like, exclude_flags, new_only)
    bbs_web_in_get(msg_id, typ, to_call, exclude_flags)
    bbs_web_out_page(from_call, exclude_flags, before_id, limit)
    bbs_web_rubrics(typ, exclude_flags, limit)
"""
import re

TYP_PN = 'P'
TYP_BL = 'B'
HIDDEN_FLAGS = ('DL', 'H')
MAX_LIMIT = 100
DEFAULT_LIMIT = 50
MAX_SUBJECT_FILTER = 40
MAX_RUBRICS = 500

_BASE_CALL_RE = re.compile(r'^(?=.*[A-Z])(?=.*[0-9])[A-Z0-9]{3,6}\Z')
_RUBRIC_RE = re.compile(r'^[A-Z0-9]{1,8}\Z')

# minimum role per command (core/iface command register after C2)
COMMANDS = {
    'bbs.list': 'bbs_user',
    'bbs.read': 'bbs_user',
    'bbs.outbox': 'bbs_user',
    'bbs.rubrics': 'bbs_user',
    'bbs.new_count': 'bbs_user',
}

# pms_out_msg.flag -> state shown to the author (BBS>WEB-3); several partners: one summary value, S+ wins
OUT_HIDDEN_FLAGS = ('DL', 'VL')        # VL: a message center template (PRIO 86), never a sent mail
OUT_STATES = {
    'E': 'waiting', 'F': 'waiting',
    'S+': 'forwarded', 'S-': 'forwarded',
    'H': 'problem', 'R': 'problem', 'EE': 'problem', 'EO': 'problem', 'EL': 'problem',
}

_IN_FIELDS = ('mid', 'bid', 'from_call', 'from_bbs', 'to_call', 'to_bbs', 'subject', 'size', 'time', 'rx_time',
              'new')
_OUT_FIELDS = ('mid', 'bid', 'from_call', 'to_call', 'to_bbs', 'subject', 'time', 'flag')


def _base_call(call) -> str:
    if not isinstance(call, str):
        return ''
    call = call.strip().upper().split('-')[0]
    return call if _BASE_CALL_RE.match(call) else ''


def _limit(limit) -> int:
    if isinstance(limit, bool) or not isinstance(limit, int):
        return DEFAULT_LIMIT
    return max(1, min(MAX_LIMIT, limit))


def _before(before_id):
    if isinstance(before_id, bool) or not isinstance(before_id, int) or before_id <= 0:
        return None
    return before_id


def _copy(value):
    if isinstance(value, (bytes, bytearray, memoryview)):
        return bytes(value)
    if value is None or isinstance(value, (str, int, float)):
        return value
    return str(value)


def _row(fields, row) -> dict:
    ret = {name: _copy(value) for name, value in zip(fields, row)}
    if 'new' in ret:
        ret['new'] = bool(ret['new'])
    return ret


class BbsWebFacade:
    def __init__(self, db):
        self._db = db

    # ------------------------------------------------------------------ bbs.list
    def list(self, call, typ: str, before_id=None, limit=DEFAULT_LIMIT, rubric=None, subject=None) -> dict:
        """ {'items': [...], 'next': before_id of the next page | None, 'total': int | None}
            total only on the first page (before_id None): a COUNT is a scan over all matching rows and
            holds the DB lock; the next pages keep the number of the first (R28, finding DEV-Web). """
        empty = {'items': [], 'next': None, 'total': 0}
        call = _base_call(call)
        if not call or typ not in (TYP_PN, TYP_BL):
            return empty
        if typ == TYP_PN:
            to_call = call
        else:
            to_call = None
            if rubric:
                rubric = str(rubric).strip().upper()
                if not _RUBRIC_RE.match(rubric):
                    return empty
                to_call = rubric
        subject_like = None
        if subject:
            subject_like = str(subject).strip()[:MAX_SUBJECT_FILTER] or None
        limit = _limit(limit)
        rows = self._db.bbs_web_in_page(typ, to_call=to_call, subject_like=subject_like,
                                        exclude_flags=HIDDEN_FLAGS, before_id=_before(before_id),
                                        limit=limit) or []
        items = [_row(_IN_FIELDS, row) for row in rows[:limit]]
        if typ == TYP_PN:      # defence in depth: never a PN of another call, whatever the DB returned
            items = [item for item in items if str(item.get('to_call', '')).upper() == call]
        total = None
        if _before(before_id) is None:
            total = int(self._db.bbs_web_in_count(typ, to_call=to_call, subject_like=subject_like,
                                                  exclude_flags=HIDDEN_FLAGS) or 0)
        nxt = items[-1]['mid'] if len(rows) >= limit and items else None
        return {'items': items, 'next': nxt, 'total': total}

    # ------------------------------------------------------------------ bbs.read
    def read(self, call, typ: str, mid) -> dict:
        """ One mail with 'header' and 'msg' (bytes), None if not there or not readable for call. """
        call = _base_call(call)
        if not call or typ not in (TYP_PN, TYP_BL) or isinstance(mid, bool) or not isinstance(mid, int) or mid <= 0:
            return None
        to_call = call if typ == TYP_PN else None
        row = self._db.bbs_web_in_get(mid, typ, to_call=to_call, exclude_flags=HIDDEN_FLAGS)
        if not row:
            return None
        item = _row(_IN_FIELDS + ('header', 'msg'), row)
        if typ == TYP_PN and str(item.get('to_call', '')).upper() != call:
            return None
        return item

    # ------------------------------------------------------------------ bbs.outbox
    def outbox(self, call, before_id=None, limit=DEFAULT_LIMIT) -> dict:
        call = _base_call(call)
        if not call:
            return {'items': [], 'next': None}
        limit = _limit(limit)
        rows = self._db.bbs_web_out_page(call, exclude_flags=OUT_HIDDEN_FLAGS, before_id=_before(before_id),
                                         limit=limit) or []
        items = [_row(_OUT_FIELDS, row) for row in rows[:limit]]
        items = [item for item in items if str(item.get('from_call', '')).upper().split('-')[0] == call
                 and item.get('flag') not in OUT_HIDDEN_FLAGS]
        for item in items:
            item['state'] = OUT_STATES.get(item.get('flag'), 'problem')
        return {'items': items, 'next': items[-1]['mid'] if len(rows) >= limit and items else None}

    # ------------------------------------------------------------------ bbs.rubrics / bbs.new_count
    def rubrics(self) -> list:
        rows = self._db.bbs_web_rubrics(TYP_BL, exclude_flags=HIDDEN_FLAGS, limit=MAX_RUBRICS) or []
        return [{'rubric': _copy(name), 'count': int(count)} for name, count in rows[:MAX_RUBRICS]]

    def new_count(self, call) -> int:
        call = _base_call(call)
        if not call:
            return 0
        return int(self._db.bbs_web_in_count(TYP_PN, to_call=call, exclude_flags=HIDDEN_FLAGS, new_only=True) or 0)
