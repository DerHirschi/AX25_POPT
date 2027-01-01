"""
Read facade for the message center (PRIO 86, KOORDINATION>BBS-77, user release N150).

One folder tree for the local sysop's window: own mail (PMS) and the BBS management. The window (DEV-GUI) calls
this class from a worker or the hub, NEVER from the Tk thread: every call is a short database query.

Rules (as bbs_web_facade / bbs_web_sysop):
* read only - nothing here writes; marks, drafts, holds and the trash have their own setters;
* keyset pages, newest first: before_id = the id of the last row of the previous page, at most MAX_LIMIT rows;
  'total' only on the first page (a COUNT holds the DB lock);
* deleted mails (DL) never appear; held mails (H) only in the folder 'hold';
* subject, header and text stay bytes (B0.11): the window decodes them as today (display_body / display_text);
* every public call returns a plain dict/list or None ('not available'); an error is logged throttled and never
  reaches the window (fail closed per call).

Folders (id: parent, source):
    pms_in    PMS   PN to the own sysop calls                  pms_in_msg  typ P, to_call in own calls
    pms_bl    PMS   bulletins, with rubric                     pms_in_msg  typ B
    drafts    PMS   written, not given to the queue (SV)       pms_out_msg flag E
    outbox    PMS   own mails waiting for the forward          pms_out_msg flag F
    sent      PMS   own mails forwarded                        pms_out_msg flag S+ / S-
    trash     PMS   the mail trash (bbs_trash)
    templates PMS   templates (To/Subject/Text), never queued  pms_out_msg flag VL (GUI>BBS-53 b)
    important PMS   own PN and bulletins marked important      pms_in_mark 'MC:I'
    archive   PMS   own PN and bulletins archived (no delete)  pms_in_mark 'MC:A'; gone from pms_in / pms_bl
    bbs_pn    BBS   all PN (local sysop only)                  pms_in_msg  typ P
    bbs_bl    BBS   all bulletins                              pms_in_msg  typ B
    fwd_q     BBS   forward queue, with partner                pms_fwd_q   open flags F, S=, SW, $
    hold      BBS   held mails (bbs_hold)
"""
import logging
import time

from cfg.log_helpers import log_throttled

logger = logging.getLogger('PoPT')

TYP_PN = 'P'
TYP_BL = 'B'
MAX_LIMIT = 100
DEFAULT_LIMIT = 50
QUERY_MAX = 40
COUNT_CACHE_S = 5.0
SCAN_MAX = 2000             # queue / hold: whole-table sources, at most this many rows looked at (trash: all, R50)

PMS, BBS = 'pms', 'bbs'
FOLDERS = (
    ('pms_in', PMS), ('pms_bl', PMS), ('drafts', PMS), ('outbox', PMS), ('sent', PMS), ('trash', PMS),
    ('templates', PMS), ('important', PMS), ('archive', PMS),
    ('bbs_pn', BBS), ('bbs_bl', BBS), ('fwd_q', BBS), ('hold', BBS),
)
FOLDER_IDS = tuple(name for name, _p in FOLDERS)
NOT_YET = ()

# message center marks in pms_in_mark (R37 table, KOORDINATION: no schema change); prefix MC: beside PF_HEARD:
MARK_PREFIX = 'MC:'
MARK_IMPORTANT = MARK_PREFIX + 'I'
MARK_ARCHIVED = MARK_PREFIX + 'A'
MARK_FOLDERS = {'important': MARK_IMPORTANT, 'archive': MARK_ARCHIVED}
# B9 (LUECKEN_AUDIT_GESAMT): the BBS repair B0.17 (doc/Scripts/bbs_cleanup_b017.py) marks a mail whose text it could
# not restore in full; read() says so in 'text_incomplete' (the message center shows it)
MARK_TEXT_INCOMPLETE = 'TEXT_INCOMPLETE'
IN_FOLDERS = ('pms_in', 'pms_bl', 'bbs_pn', 'bbs_bl', 'important', 'archive')
SEARCH_FIELDS = ('subject', 'from', 'to', 'text')

IN_HIDDEN = ('DL', 'H')
TEMPLATE_FLAG = 'VL'      # db_main.bbs_insert_*_to_fwd take only E/F: a template never reaches the queue
OUT_FLAGS = {'drafts': ('E',), 'outbox': ('F',), 'sent': ('S+', 'S-'), 'templates': (TEMPLATE_FLAG,)}
QUEUE_OPEN = ('F', 'S=', 'SW', '$')          # = db_main.FWD_Q_GUI_ACTIVE_FLAGS

# Kinds of the stored times (naive, not migrated - KOORDINATION>BBS-112; the S2 facade turns them into epochs,
# bbs_ui_port_center.epoch_of):
#   pms_in_msg.rx_time    local time (datetime.now() when stored)
#   pms_in_msg.time       UTC from the lowest R: line of a received mail; an own local mail (from_bbs = own BBS)
#                         has the local time of its out row
#   pms_out_msg.time      local time (datetime.now()), utctime the same moment in UTC
#   pms_out_msg.tx_time / fwd queue tx_time    local time
_IN_FIELDS = ('mid', 'bid', 'from_call', 'from_bbs', 'to_call', 'to_bbs', 'subject', 'size', 'time', 'rx_time',
              'new')
_OUT_FIELDS = ('mid', 'bid', 'from_call', 'to_call', 'to_bbs', 'subject', 'time', 'flag', 'size',
               'from_bbs')      # size, from_bbs: BBS-295 (bbs_web_out_page wide)
_OUT_SEARCH_FIELDS = ('mid', 'bid', 'from_call', 'from_bbs', 'to_call', 'to_bbs', 'subject', 'size', 'time', 'tx_time',
                      'typ', 'flag')
_Q_FIELDS = ('fwd_id', 'bid', 'from_call', 'from_bbs_call', 'to_call', 'to_bbs_call', 'partner', 'typ', 'subject',
             'size', 'flag', 'tx_time')


def _copy(value):
    if isinstance(value, (bytes, bytearray, memoryview)):
        return bytes(value)
    if value is None or isinstance(value, (str, int, float)):
        return value
    return str(value)


def _text(value) -> str:
    if isinstance(value, (bytes, bytearray, memoryview)):
        return bytes(value).decode('latin-1', 'ignore')
    return '' if value is None else str(value)


def _limit(limit) -> int:
    if isinstance(limit, bool) or not isinstance(limit, int):
        return DEFAULT_LIMIT
    return max(1, min(MAX_LIMIT, limit))


def _before(before_id):
    if isinstance(before_id, bool) or not isinstance(before_id, int) or before_id <= 0:
        return None
    return before_id


def _query(query) -> dict:
    """ {'subject': .., 'from': .., 'to': ..} -> the same, stripped, at most QUERY_MAX characters, upper for calls.
        {'text': words, 'fields': [of SEARCH_FIELDS]} -> the search of DEV-DB (db_bbs_search, every word in one of
        the fields; default fields subject/from/to) """
    out = {}
    if not isinstance(query, dict):
        return out
    for key in ('subject', 'from', 'to'):
        val = str(query.get(key) or '').strip()[:QUERY_MAX]
        if val:
            out[key] = val if key == 'subject' else val.upper()
    text = str(query.get('text') or '').strip()[:QUERY_MAX]
    if text:
        fields = [f for f in list(query.get('fields') or ()) if f in SEARCH_FIELDS]
        out['text'] = text
        out['fields'] = tuple(fields or ('subject', 'from', 'to'))
    return out


def _matches(item: dict, query: dict) -> bool:
    if 'from' in query and not _text(item.get('from_call')).upper().startswith(query['from']):
        return False
    if 'to' in query and not _text(item.get('to_call')).upper().startswith(query['to']):
        return False
    if 'subject' in query and query['subject'].lower() not in _text(item.get('subject')).lower():
        return False
    return True


def _row(fields, row, **extra) -> dict:
    ret = {name: _copy(value) for name, value in zip(fields, row)}
    if 'new' in ret:
        ret['new'] = bool(ret['new'])
    ret.update(extra)
    return ret



def _hold_item(entry) -> dict:
    """ a BBSHold list entry / view() -> the shape of the other folders, the hold fields kept. PRIO 121: the center
        reads the text from 'msg', the head from 'from_call'/'to_call' and a time field; view() names them 'body',
        'frm'/'to' and 'rx_ts' (epoch), so a held mail showed no text, no addresses and no time. """
    item = {k: _copy(v) for k, v in dict(entry).items()}
    item.setdefault('from_call', item.get('frm'))
    item.setdefault('to_call', item.get('to'))
    if item.get('rx_ts') is not None:
        item.setdefault('rx_time', item['rx_ts'])
    if 'body' in item:
        item.setdefault('msg', item['body'])
    item['folder'] = 'hold'
    return item

class BbsCenterRead:
    """ get_bbs: function returning the running BBS or None. own_calls: function returning the local sysop calls
        (default: the station configs with the SYSOP CLI, like the old MSG center). """

    def __init__(self, get_bbs, own_calls=None, clock=time.time):
        self._get_bbs = get_bbs
        self._own_calls = own_calls
        self._clock = clock
        self._counts = None             # (ts, list)

    # ------------------------------------------------------------------ guards
    def _section(self, name: str, fnc, *args):
        try:
            return fnc(*args)
        except Exception as ex:     # noqa: BLE001  fail closed: this call is "not available", logged throttled
            log_throttled(logger, logging.ERROR, ('bbs_center_read', name, type(ex).__name__),
                          f'BBS message center: {name} not available ({type(ex).__name__})')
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

    def _calls(self) -> list:
        if callable(self._own_calls):
            calls = self._own_calls()
        else:
            from cfg.constant import CLI_TYP_SYSOP
            from cfg.popt_config import POPT_CFG
            calls = POPT_CFG.get_stat_CFGs_by_typ(CLI_TYP_SYSOP)
        out = []
        for call in list(calls or []):
            base = str(call or '').strip().upper().split('-')[0]
            if base and base not in out:
                out.append(base)
        return out

    # ------------------------------------------------------------------ folders
    def folders(self):
        return self._section('folders', self._folders)

    def _folders(self) -> list:
        now = self._clock()
        if self._counts is not None and now - self._counts[0] < COUNT_CACHE_S:
            return [dict(entry) for entry in self._counts[1]]
        db = self._db()
        calls = self._calls()
        out = []
        for name, parent in FOLDERS:
            count = new = None
            if name in IN_FOLDERS:
                parts, marked, unmarked = self._in_parts(name, calls, None, {})
                count = sum(int(db.bbs_web_in_count(typ, to_call=t, exclude_flags=IN_HIDDEN, marked=marked,
                                                    unmarked=unmarked) or 0) for typ, t in parts)
                if name in ('pms_in', 'pms_bl', 'important'):
                    new = sum(int(db.bbs_web_in_count(typ, to_call=t, exclude_flags=IN_HIDDEN, new_only=True,
                                                      marked=marked, unmarked=unmarked) or 0) for typ, t in parts)
            elif name == 'fwd_q':
                count = len(self._queue_rows(db))
            elif name == 'hold':
                count = len(self._hold_rows())
            out.append({'id': name, 'parent': parent, 'count': count, 'new': new,
                        'available': name not in NOT_YET})
        self._counts = (now, out)
        return [dict(entry) for entry in out]

    # ------------------------------------------------------------------ list
    def list(self, folder: str, before_id=None, limit=DEFAULT_LIMIT, rubric=None, partner=None, query=None):
        """ {'items': [...], 'next': id of the last row | None, 'total': int | None (first page only)}
            None: folder unknown or not available. """
        if folder not in FOLDER_IDS or folder in NOT_YET:
            return None
        return self._section('list:' + folder, self._list, folder, _before(before_id), _limit(limit), rubric,
                             partner, _query(query))

    def _list(self, folder, before, limit, rubric, partner, query):
        if folder in IN_FOLDERS:
            return self._list_in(folder, before, limit, rubric, query)
        if folder in OUT_FLAGS:
            return self._list_out(folder, before, limit, query)
        if folder == 'fwd_q':
            rows = [r for r in self._queue_rows(self._db())
                    if not partner or _text(r['partner']).upper() == str(partner).strip().upper()]
            return self._page_memory(rows, 'fwd_id', before, limit, query)
        if folder == 'hold':
            return self._page_memory(self._hold_rows(), None, None, MAX_LIMIT, query)     # one page (LIST_MAX)
        if folder == 'trash':
            return self._page_memory(self._trash_rows(), 'seq', before, limit, query)
        return None

    @staticmethod
    def _in_parts(folder, calls, rubric, query):
        """ ([(typ, to_call)], marked, unmarked) of an incoming folder; to_call None = all """
        if folder in ('pms_in', 'important', 'archive'):
            parts = [(TYP_PN, call) for call in calls]
            if folder != 'pms_in':
                parts.append((TYP_BL, None))
        elif folder == 'bbs_pn':
            parts = [(TYP_PN, query['to'] if 'to' in query else None)]
        else:
            parts = [(TYP_BL, str(rubric).strip().upper()[:8] if rubric else None)]
        marked = MARK_FOLDERS.get(folder)
        unmarked = MARK_ARCHIVED if folder in ('pms_in', 'pms_bl') else None
        return parts, marked, unmarked

    def _own_guard(self, folder, item, calls) -> bool:
        """ defence in depth: a PN in an own folder is to an own call """
        if folder not in ('pms_in', 'important', 'archive') or item.get('typ') != TYP_PN:
            return True
        return _text(item.get('to_call')).upper().split('-')[0] in calls

    @staticmethod
    def _text_incomplete(db, bid) -> bool:
        """ B9: the repair B0.17 marked the text of this mail as not complete (pms_in_mark); False on any error """
        if not bid or not callable(getattr(db, 'bbs_get_in_marks', None)):
            return False
        try:
            return MARK_TEXT_INCOMPLETE in (db.bbs_get_in_marks(_text(bid)) or [])
        except Exception as ex:     # noqa: BLE001  the mail is still shown, only without the note
            log_throttled(logger, logging.WARNING, 'center_text_incomplete', f'BBS center: marks: {ex!r}')
            return False

    def _with_marks(self, db, items):
        bids = [_text(i.get('bid')) for i in items if i.get('bid')][:100]
        marks = (db.bbs_mark_get(bids) or {}) if bids else {}
        for item in items:
            have = set(marks.get(_text(item.get('bid')), ()))
            item['important'] = MARK_IMPORTANT in have
            item['archived'] = MARK_ARCHIVED in have
        return items

    def _list_in(self, folder, before, limit, rubric, query):
        db = self._db()
        calls = self._calls()
        parts, marked, unmarked = self._in_parts(folder, calls, rubric, query)
        if not parts:
            return {'items': [], 'next': None, 'total': 0}
        if 'text' in query:
            return self._search_in(db, folder, parts, marked, unmarked, before, limit, query, calls)
        subject_like = query.get('subject')
        rows = []
        for typ, target in parts:
            for raw in db.bbs_web_in_page(typ, to_call=target, subject_like=subject_like, exclude_flags=IN_HIDDEN,
                                          before_id=before, limit=limit, marked=marked, unmarked=unmarked) or []:
                rows.append((raw, typ))
        rows.sort(key=lambda r: int(r[0][0]), reverse=True)
        full = len(rows) >= limit
        items = [_row(_IN_FIELDS, raw, typ=typ, folder=folder) for raw, typ in rows[:limit]]
        last = items[-1]['mid'] if items and full else None
        items = [i for i in items if self._own_guard(folder, i, calls) and _matches(i, query)]
        total = None
        if before is None and not query:
            total = sum(int(db.bbs_web_in_count(typ, to_call=t, exclude_flags=IN_HIDDEN, marked=marked,
                                                unmarked=unmarked) or 0) for typ, t in parts)
        return {'items': self._with_marks(db, items), 'next': last, 'total': total}

    def _search_in(self, db, folder, parts, marked, unmarked, before, limit, query, calls):
        """ the bounded search windows of DEV-DB; several parts: the page ends at the highest next_before, rows
            below it come again with the next call (no duplicates, nothing skipped) """
        rows, nexts, done, scanned = [], [], True, 0
        for typ, target in parts:
            res = db.bbs_search_in(query['text'], typ=typ, to_call=target, fields=query['fields'],
                                   exclude_flags=IN_HIDDEN, before_id=before, limit=limit, marked=marked,
                                   unmarked=unmarked)
            if res is None:
                raise LookupError('search not available')
            rows += [tuple(r) for r in res.get('rows') or []]
            scanned += int(res.get('scanned') or 0)
            if not res.get('done'):
                done = False
                if res.get('next_before') is not None:
                    nexts.append(int(res['next_before']))
        nxt = max(nexts) if nexts else None
        if nxt is not None:
            rows = [r for r in rows if int(r[0]) >= nxt]
        rows.sort(key=lambda r: int(r[0]), reverse=True)
        items = [_row(_IN_FIELDS, r[:11], typ=_text(r[12]) if len(r) > 12 else None, folder=folder) for r in rows]
        items = [i for i in items if self._own_guard(folder, i, calls) and _matches(i, query)]
        return {'items': self._with_marks(db, items[:MAX_LIMIT]), 'next': None if done else nxt, 'total': None,
                'done': done, 'scanned': scanned}

    def _list_out(self, folder, before, limit, query):
        db = self._db()
        flags = OUT_FLAGS[folder]
        if 'text' in query:
            return self._search_out(db, folder, flags, before, limit, query)
        rows = []
        for call in self._calls():
            rows += db.bbs_web_out_page(call, exclude_flags=('DL',), before_id=before, limit=limit, wide=True) or []
        rows.sort(key=lambda r: int(r[0]), reverse=True)
        full = len(rows) >= limit
        page = rows[:limit]
        items = [_row(_OUT_FIELDS, raw, folder=folder) for raw in page]
        last = items[-1]['mid'] if items and full else None
        items = [item for item in items if _text(item.get('flag')) in flags and _matches(item, query)]
        return {'items': items, 'next': last, 'total': None}

    def _search_out(self, db, folder, flags, before, limit, query):
        calls = self._calls()
        res = db.bbs_search_out(query['text'], fields=query['fields'], include_flags=flags, exclude_flags=('DL',),
                                before_id=before, limit=limit)
        if res is None:
            raise LookupError('search not available')
        items = []
        for raw in res.get('rows') or []:
            item = _row(_OUT_SEARCH_FIELDS, tuple(raw), folder=folder)
            if _text(item.get('from_call')).upper().split('-')[0] in calls and _matches(item, query):
                items.append(item)
        done = bool(res.get('done'))
        return {'items': items, 'next': None if done else res.get('next_before'), 'total': None, 'done': done,
                'scanned': int(res.get('scanned') or 0)}

    @staticmethod
    def _page_memory(rows, key, before, limit, query):
        rows = [r for r in rows if _matches(r, query)]
        if key is None:
            return {'items': rows[:limit], 'next': None, 'total': len(rows)}
        if before is not None:
            rows = [r for r in rows if isinstance(r.get(key), int) and r[key] < before]
        items = rows[:limit]
        last = items[-1].get(key) if len(rows) > limit and items else None
        return {'items': items, 'next': last if isinstance(last, int) else None,
                'total': len(rows) if before is None else None}

    def _queue_rows(self, db) -> list:
        """ the open entries (F, S=, SW, $), the newest SCAN_MAX: filtered BEFORE the limit - pms_fwd_q keeps its
            done rows (S+, S-, DL), a long history must not push the open ones out (Testwache R49-MC-2). The DB
            filters already (pms_get_fwd_q_for_GUI, R46); the flag check here stays as defence. """
        fetch = getattr(db, 'pms_get_fwd_q_for_GUI', None)
        rows = fetch(active_only=True) if callable(fetch) else db.pms_get_active_fwd_q_for_GUI()
        out = []
        for raw in list(rows or []):
            item = _row(_Q_FIELDS, tuple(raw)[:12], folder='fwd_q')
            if _text(item.get('flag')) not in QUEUE_OPEN:
                continue
            out.append(item)
        out.sort(key=lambda r: (r['fwd_id'] if isinstance(r.get('fwd_id'), int) else 0), reverse=True)
        return out[:SCAN_MAX]

    def _hold_rows(self) -> list:
        out = []
        for entry in list(self._bbs().get_hold().list(SCAN_MAX) or []):
            out.append(_hold_item(entry))
        return out

    def _trash_rows(self) -> list:
        """ both trash tables, newest first. R50 (MC-2): the whole tables - the DB gives them in ascending id order,
            the cut to SCAN_MAX before sorting kept the OLDEST 2000 and hid the newest without a hint. 'seq' is the
            paging key: in and out mails count their ids apart, mid * 2 (+1 for IN) is unique and keeps the order
            (a page ending on a shared mid lost the other mail with 'mid < before') """
        tab_in, tab_out = self._bbs().get_trash_tab_bbs() or ((), ())
        out = []
        for tag, tab in (('IN', tab_in), ('OUT', tab_out)):
            for raw in list(tab or []):
                raw = tuple(raw)
                if not raw or isinstance(raw[0], bool) or not isinstance(raw[0], int):
                    continue
                out.append({'mid': raw[0], 'bid': _copy(raw[1]) if len(raw) > 1 else None,
                            'from_call': _copy(raw[2]) if len(raw) > 2 else None,
                            'to_call': _copy(raw[4]) if len(raw) > 4 else None,
                            'flag': _copy(raw[9]) if tag == 'IN' and len(raw) > 9 else None,   # A7: 'X' expired
                            'tag': tag, 'raw': [_copy(v) for v in raw], 'folder': 'trash',
                            'seq': raw[0] * 2 + (1 if tag == 'IN' else 0)})
        out.sort(key=lambda r: r['seq'], reverse=True)
        return out

    # ------------------------------------------------------------------ read
    def read(self, folder: str, key):
        """ one mail with 'header' and 'msg' (bytes) or None. key: mid (in, out, trash: (mid, tag)), bid (fwd_q,
            hold). An own-inbox PN is only given for an own call. """
        if folder not in FOLDER_IDS or folder in NOT_YET:
            return None
        return self._section('read:' + folder, self._read, folder, key)

    def _read(self, folder, key):
        bbs = self._bbs()
        if folder in IN_FOLDERS:
            if isinstance(key, bool) or not isinstance(key, int) or key <= 0:
                return None
            db = self._db()
            if folder in ('pms_in', 'bbs_pn'):
                typs = (TYP_PN,)
            elif folder in ('pms_bl', 'bbs_bl'):
                typs = (TYP_BL,)
            else:
                typs = (TYP_PN, TYP_BL)
            for typ in typs:
                row = db.bbs_web_in_get(key, typ, to_call=None, exclude_flags=IN_HIDDEN)
                if row:
                    break
            else:
                return None
            item = _row(_IN_FIELDS + ('header', 'msg'), row, typ=typ, folder=folder)
            if item.get('mid') != key or not self._own_guard(folder, item, self._calls()):
                return None
            item['text_incomplete'] = self._text_incomplete(db, item.get('bid'))
            return self._with_marks(db, [item])[0]
        if folder in OUT_FLAGS:
            if isinstance(key, bool) or not isinstance(key, int) or key <= 0:
                return None
            data = bbs.get_sv_msg_fm_BID(key) or {}       # pms_out_msg by MID (all flags)
            if not data or data.get('mid') != key:
                return None
            if _text(data.get('from_call')).upper().split('-')[0] not in self._calls():
                return None
            return dict({k: _copy(v) for k, v in data.items()}, folder=folder)
        if folder in ('fwd_q', 'hold'):
            bid = _text(key).strip()
            if not bid:
                return None
            if folder == 'hold':
                data = bbs.get_hold().view(bid)
                return _hold_item(data) if data else None
            data = bbs.get_pn_msg_fm_BID(bid) or bbs.get_out_msg_fm_BID(bid) or {}
            return dict({k: _copy(v) for k, v in data.items()}, folder=folder) if data else None
        if folder == 'trash':
            if not isinstance(key, tuple) or len(key) != 2 or key[1] not in ('IN', 'OUT'):
                return None
            data = bbs.get_trash_msg_fm_BID(key[0], tag=key[1]) or {}
            return dict({k: _copy(v) for k, v in data.items()}, folder=folder) if data else None
        return None

    # ------------------------------------------------------------------ small lists / status
    def rubrics(self):
        return self._section('rubrics', self._rubrics)

    def _rubrics(self) -> list:
        rows = self._db().bbs_web_rubrics(TYP_BL, exclude_flags=IN_HIDDEN, limit=500) or []
        rows = [{'rubric': _copy(name), 'count': int(count)} for name, count in rows]
        get_themes = getattr(self._bbs(), 'get_themes', None)
        if not callable(get_themes):
            return rows
        from bbs.bbs_themes import center_rows
        return center_rows(rows, get_themes())      # PRIO 163: the theme of each rubric (sketch 7)

    def queue_partners(self):
        return self._section('queue_partners', self._queue_partners)

    def _queue_partners(self) -> list:
        counts = {}
        for row in self._queue_rows(self._db()):
            name = _text(row.get('partner')).upper()
            counts[name] = counts.get(name, 0) + 1
        return [{'partner': name, 'count': counts[name]} for name in sorted(counts)]

    def route_why(self, bid, partner=''):
        """ PRIO 86 stage B (KOORDINATION>BBS-86/87): why this mail goes to this partner - BBS.route_why, see
            bbs/bbs_route_why.py. {} if the mail is unknown, None if not available. Text keys: 'bbs_rw_' + rule /
            + candidate reason. """
        return self._section('route_why', self._route_why, _text(bid).strip(), _text(partner).strip().upper())

    def _route_why(self, bid, partner) -> dict:
        if not bid:
            return {}
        return self._bbs().route_why(bid, partner) or {}

    def attachments(self):
        """ PRIO 88 stage 2: received 7plus files, newest last: name (in data/bbs/files/), bytes, sender, receiver,
            bids, time, repaired, unpacked (names in the unpack folder), unzip ('' / 'ok' / 'refused: reason') """
        return self._section('attachments', lambda: self._bbs().sevenplus_inbox().files())

    def attachments_pending(self):
        """ files being collected: sender, receiver, name83, size, total, parts (found), first (time) """
        return self._section('attachments_pending', lambda: self._bbs().sevenplus_inbox().pending())

    def status(self):
        return self._section('status', self._status)

    def _status(self) -> dict:
        snap = self._bbs().get_status_snapshot() or {}
        return {'new': snap.get('new'), 'queue': snap.get('queue'), 'active': snap.get('active'),
                'hold': snap.get('hold'), 'fwd_on': bool(snap.get('fwd_on'))}


# the write side for the same window (own module: this one stays read only)
from bbs.bbs_center_write import BbsCenterWrite  # noqa: E402,F401
