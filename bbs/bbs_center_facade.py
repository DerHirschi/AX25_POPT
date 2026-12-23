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
    important PMS   (not available until the storage is agreed with DEV-GUI)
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
SCAN_MAX = 2000             # trash / queue / hold: whole-table sources, at most this many rows looked at

PMS, BBS = 'pms', 'bbs'
FOLDERS = (
    ('pms_in', PMS), ('pms_bl', PMS), ('drafts', PMS), ('outbox', PMS), ('sent', PMS), ('trash', PMS),
    ('templates', PMS), ('important', PMS),
    ('bbs_pn', BBS), ('bbs_bl', BBS), ('fwd_q', BBS), ('hold', BBS),
)
FOLDER_IDS = tuple(name for name, _p in FOLDERS)
NOT_YET = ('important',)                     # needs the mark table (DEV-DB): None until then

IN_HIDDEN = ('DL', 'H')
TEMPLATE_FLAG = 'VL'      # db_main.bbs_insert_*_to_fwd take only E/F: a template never reaches the queue
OUT_FLAGS = {'drafts': ('E',), 'outbox': ('F',), 'sent': ('S+', 'S-'), 'templates': (TEMPLATE_FLAG,)}
QUEUE_OPEN = ('F', 'S=', 'SW', '$')          # = db_main.FWD_Q_GUI_ACTIVE_FLAGS

_IN_FIELDS = ('mid', 'bid', 'from_call', 'from_bbs', 'to_call', 'to_bbs', 'subject', 'size', 'time', 'rx_time',
              'new')
_OUT_FIELDS = ('mid', 'bid', 'from_call', 'to_call', 'to_bbs', 'subject', 'time', 'flag')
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
    """ {'subject': .., 'from': .., 'to': ..} -> the same, stripped, at most QUERY_MAX characters, upper for calls """
    out = {}
    if not isinstance(query, dict):
        return out
    for key in ('subject', 'from', 'to'):
        val = str(query.get(key) or '').strip()[:QUERY_MAX]
        if val:
            out[key] = val if key == 'subject' else val.upper()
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
            if name == 'pms_in':
                count = sum(int(db.bbs_web_in_count(TYP_PN, to_call=c, exclude_flags=IN_HIDDEN) or 0) for c in calls)
                new = sum(int(db.bbs_web_in_count(TYP_PN, to_call=c, exclude_flags=IN_HIDDEN, new_only=True) or 0)
                          for c in calls)
            elif name in ('pms_bl', 'bbs_bl'):
                count = int(db.bbs_web_in_count(TYP_BL, exclude_flags=IN_HIDDEN) or 0)
                if name == 'pms_bl':
                    new = int(db.bbs_web_in_count(TYP_BL, exclude_flags=IN_HIDDEN, new_only=True) or 0)
            elif name == 'bbs_pn':
                count = int(db.bbs_web_in_count(TYP_PN, exclude_flags=IN_HIDDEN) or 0)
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
        if folder in ('pms_in', 'pms_bl', 'bbs_pn', 'bbs_bl'):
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
            return self._page_memory(self._trash_rows(), 'mid', before, limit, query)
        return None

    def _list_in(self, folder, before, limit, rubric, query):
        db = self._db()
        typ = TYP_PN if folder in ('pms_in', 'bbs_pn') else TYP_BL
        targets = [None]
        if folder == 'pms_in':
            targets = self._calls()
            if not targets:
                return {'items': [], 'next': None, 'total': 0}
        elif typ == TYP_BL and rubric:
            targets = [str(rubric).strip().upper()[:8]]
        if 'to' in query and typ == TYP_PN and folder == 'bbs_pn':
            targets = [query['to']]
        subject_like = query.get('subject')
        rows = []
        for target in targets:
            rows += db.bbs_web_in_page(typ, to_call=target, subject_like=subject_like, exclude_flags=IN_HIDDEN,
                                       before_id=before, limit=limit) or []
        rows.sort(key=lambda r: int(r[0]), reverse=True)
        full = len(rows) >= limit
        items = []
        for raw in rows[:limit]:
            item = _row(_IN_FIELDS, raw, typ=typ, folder=folder)
            if folder == 'pms_in' and _text(item.get('to_call')).upper().split('-')[0] not in targets:
                continue            # defence in depth: never a foreign PN in the own inbox
            items.append(item)
        last = items[-1]['mid'] if items and full else None
        items = [item for item in items if _matches(item, query)]
        total = None
        if before is None and not query:
            total = sum(int(db.bbs_web_in_count(typ, to_call=t, exclude_flags=IN_HIDDEN) or 0) for t in targets)
        return {'items': items, 'next': last, 'total': total}

    def _list_out(self, folder, before, limit, query):
        db = self._db()
        flags = OUT_FLAGS[folder]
        rows = []
        for call in self._calls():
            rows += db.bbs_web_out_page(call, exclude_flags=('DL',), before_id=before, limit=limit) or []
        rows.sort(key=lambda r: int(r[0]), reverse=True)
        full = len(rows) >= limit
        page = rows[:limit]
        items = [_row(_OUT_FIELDS, raw, folder=folder) for raw in page]
        last = items[-1]['mid'] if items and full else None
        items = [item for item in items if _text(item.get('flag')) in flags and _matches(item, query)]
        return {'items': items, 'next': last, 'total': None}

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
        out = []
        for raw in list(db.pms_get_active_fwd_q_for_GUI() or [])[:SCAN_MAX]:
            item = _row(_Q_FIELDS, tuple(raw)[:12], folder='fwd_q')
            if _text(item.get('flag')) not in QUEUE_OPEN:
                continue
            out.append(item)
        out.sort(key=lambda r: (r['fwd_id'] if isinstance(r.get('fwd_id'), int) else 0), reverse=True)
        return out

    def _hold_rows(self) -> list:
        out = []
        for entry in list(self._bbs().get_hold().list(SCAN_MAX) or []):
            item = {k: _copy(v) for k, v in dict(entry).items()}
            item.setdefault('from_call', item.get('frm'))
            item.setdefault('to_call', item.get('to'))
            item['folder'] = 'hold'
            out.append(item)
        return out

    def _trash_rows(self) -> list:
        tab_in, tab_out = self._bbs().get_trash_tab_bbs() or ((), ())
        out = []
        for tag, tab in (('IN', tab_in), ('OUT', tab_out)):
            for raw in list(tab or [])[:SCAN_MAX]:
                raw = tuple(raw)
                if not raw or isinstance(raw[0], bool) or not isinstance(raw[0], int):
                    continue
                out.append({'mid': raw[0], 'bid': _copy(raw[1]) if len(raw) > 1 else None,
                            'from_call': _copy(raw[2]) if len(raw) > 2 else None,
                            'to_call': _copy(raw[4]) if len(raw) > 4 else None,
                            'tag': tag, 'raw': [_copy(v) for v in raw], 'folder': 'trash'})
        out.sort(key=lambda r: r['mid'], reverse=True)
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
        if folder in ('pms_in', 'pms_bl', 'bbs_pn', 'bbs_bl'):
            if isinstance(key, bool) or not isinstance(key, int) or key <= 0:
                return None
            typ = TYP_PN if folder in ('pms_in', 'bbs_pn') else TYP_BL
            row = self._db().bbs_web_in_get(key, typ, to_call=None, exclude_flags=IN_HIDDEN)
            if not row:
                return None
            item = _row(_IN_FIELDS + ('header', 'msg'), row, typ=typ, folder=folder)
            if item.get('mid') != key:
                return None
            if folder == 'pms_in' and _text(item.get('to_call')).upper().split('-')[0] not in self._calls():
                return None
            return item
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
                data = bbs.get_hold().view(bid) or {}
            else:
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
        return [{'rubric': _copy(name), 'count': int(count)} for name, count in rows]

    def queue_partners(self):
        return self._section('queue_partners', self._queue_partners)

    def _queue_partners(self) -> list:
        counts = {}
        for row in self._queue_rows(self._db()):
            name = _text(row.get('partner')).upper()
            counts[name] = counts.get(name, 0) + 1
        return [{'partner': name, 'count': counts[name]} for name in sorted(counts)]

    def status(self):
        return self._section('status', self._status)

    def _status(self) -> dict:
        snap = self._bbs().get_status_snapshot() or {}
        return {'new': snap.get('new'), 'queue': snap.get('queue'), 'active': snap.get('active'),
                'hold': snap.get('hold'), 'fwd_on': bool(snap.get('fwd_on'))}
