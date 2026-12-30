""" PRIO 86 (N150): the message center's view of the read facade of DEV-BBS (bbs/bbs_center_facade.BbsCenterRead,
    BBS>GUI-61, confirmed GUI>BBS-53) - Tk-free.

The facade is only called from a helper thread (HoldRunner), never from the Tk thread; a part that fails gives
None there. This module turns its answers into the tree counts and list rows of folder_model and keeps the paging
of one list (newest first, 'next' = the before_id of the next page). """
import calendar
import time
from typing import Dict, List, Optional

from bbs.bbs_charset import display_text
from gui.msgcenter import folder_model as fm

PAGE = 50


def _text(value) -> str:
    if isinstance(value, (bytes, bytearray)):
        return display_text(bytes(value))
    return '' if value is None else str(value)


def _addr(call, bbs) -> str:
    call, bbs = _text(call).strip(), _text(bbs).strip()
    return f'{call}@{bbs}' if call and bbs else call


# the old facade gives the DB's time texts. The BBS DB is mixed (KOORDINATION>GUI-169/172, BBS-112): 'time' of a
# received mail comes from the R: line (UTC); rx_time, tx_time, 'time' of the out table (out folders, trash 'OUT') and
# 'time' of an own local mail in the in table (from_bbs = own BBS, copied from its out row) are local time. These
# formats are tried, else the text is shown as it is. The S2 facade gives epoch numbers, converted per field by DEV-BBS: a number is passed through
TIME_FORMATS = ('%Y-%m-%d %H:%M:%S', '%y-%m-%d %H:%M:%S', '%d.%m.%y %H:%M:%S', '%d.%m.%y %H:%M', '%d.%m.%Y %H:%M:%S')


LOCAL_TIME_FIELDS = ('rx_time', 'tx_time')     # naive local time in the DB, always
OUT_FOLDERS = ('drafts', 'outbox', 'sent', 'templates')     # the out table: 'time' is local too


def own_base(call) -> str:
    """ the own BBS call as the facade compares it: upper case, no SSID """
    return _text(call).strip().upper().split('-')[0]


def time_is_local(key: str, item: dict, folder: str = '', own: str = '') -> bool:
    """ which kind of time a DB text holds - the rule of the S2 facade (DEV-BBS, BBS-112, bbs_ui_port_center.
    _time_is_utc), so the old path shows the same: rx_time/tx_time local; 'time' local in the out folders, in the
    trash 'OUT' and for an own local mail (from_bbs = own BBS without region/SSID); else 'time' (R: line) UTC """
    if key in LOCAL_TIME_FIELDS:
        return True
    if key != 'time':
        return False
    if fm.folder_of(folder) in OUT_FOLDERS or _text(item.get('tag')) == 'OUT':
        return True
    own = own_base(own)
    return bool(own) and _text(item.get('from_bbs')).upper().split('.')[0].split('-')[0] == own


def epoch_of(value, local: bool = False) -> Optional[float]:
    """ a facade time -> epoch; None if unknown. A number is passed through; a DB time text is read as UTC, with
    local=True as local time (rx_time, tx_time) """
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    text = _text(value).strip()
    for candidate in dict.fromkeys((text, text.rsplit('.', 1)[0])):     # also without '.123456' microseconds
        for fmt in TIME_FORMATS:
            try:
                parsed = time.strptime(candidate, fmt)
            except ValueError:
                continue
            try:
                return float(time.mktime(parsed) if local else calendar.timegm(parsed))
            except (OverflowError, ValueError):
                return None
    return None


def row_of(item: dict, folder: str = '', own: str = '') -> dict:
    """ one facade row -> a list row: {key, mid, bid, typ, from, to, subject, size, time, new, important,
        rubric, partner, flag}. key: the id the facade reads it by (BID in fwd_q/hold, else mid). folder and own
        (own BBS call) decide whether a time text is local or UTC (time_is_local) """
    item = item or {}
    key = next((k for k in ('ts', 'time', 'tx_time', 'rx_time') if item.get(k) not in (None, '')), None)
    raw_time = item.get(key) if key else None
    ts = epoch_of(raw_time, local=time_is_local(key, item, folder, own))
    try:
        size = int(item.get('size')) if item.get('size') is not None else None
    except (TypeError, ValueError):
        size = None
    return {
        'mid': item.get('mid'), 'bid': _text(item.get('bid')), 'typ': _text(item.get('typ')),
        'from': _addr(item.get('from_call'), item.get('from_bbs') or item.get('from_bbs_call')),
        'to': _addr(item.get('to_call'), item.get('to_bbs') or item.get('to_bbs_call')),
        'time_text': '' if ts is not None else _text(raw_time),
        'subject': _text(item.get('subject')), 'size': size, 'time': ts,
        'new': bool(item.get('new')), 'important': bool(item.get('important')),
        'flag': _text(item.get('flag')),
        'rubric': _text(item.get('rubric')), 'partner': _text(item.get('partner')),
        'tag': _text(item.get('tag')), 'fwd_id': item.get('fwd_id'),
    }


def key_of(folder: str, row: dict):
    """ the key read()/the setters take: the BID in the forward queue and hold, (mid, tag) in the trash,
        else the message id """
    folder = fm.folder_of(folder)
    if folder in ('fwd_q', 'hold'):
        return row.get('bid')
    if folder == 'trash':                   # in and out mails share the trash: (mid, 'IN'|'OUT')
        return row.get('mid'), row.get('tag')
    return row.get('mid')


def tree_counts(folders: Optional[List[dict]]) -> Dict[str, tuple]:
    """ facade folders() -> {folder: (new, total)}; None (no data) -> {} """
    out = {}
    for f in folders or []:
        fid = str(f.get('id') or '')
        if fid:
            out[fid] = (f.get('new') or 0, f.get('count') or 0)
    return out


def rubric_counts(rubrics: Optional[List[dict]]) -> Dict[str, tuple]:
    return {_text(r.get('rubric')): (r.get('new') or 0, r.get('count') or 0)
            for r in rubrics or [] if _text(r.get('rubric'))}


def partner_counts(partners: Optional[List[dict]]) -> Dict[str, int]:
    return {_text(p.get('partner')): p.get('count') or 0 for p in partners or [] if _text(p.get('partner'))}


THEME_KEY = 'bbs_theme_{}'          # the factory name of a theme without the sysop's label (DEV-BBS texts)


def _known_key(key: str) -> bool:
    from cfg.string_tab import STR_TABLE
    return key in STR_TABLE


def rubric_themes(rubrics: Optional[List[dict]], known=_known_key) -> list:
    """ B12 (PRIO 163, doc/protokolle/bbs_themes.md 5): the rows of bbs.rubrics with theme/theme_pos/theme_label ->
        [(id, text key, text, [rubric, ..])] in theme_pos order. The text: the sysop's label, else the factory name
        (text key bbs_theme_<id>, when the table has it), else the id. Rows without a theme (no themes on the box,
        an older core): [] - the tree stays as before """
    themes = {}
    for r in rubrics or []:
        name, tid = _text(r.get('rubric')), _text(r.get('theme'))
        if not name or not tid:
            continue
        if tid not in themes:
            try:
                pos = int(r.get('theme_pos') or 0)
            except (TypeError, ValueError):
                pos = 0
            label = _text(r.get('theme_label'))
            key = '' if label else THEME_KEY.format(tid.lower())
            if key and not known(key):
                key, label = '', tid
            themes[tid] = [pos, key, label, []]
        themes[tid][3].append(name)
    order = sorted(themes, key=lambda t: (themes[t][0] <= 0, themes[t][0], t))
    return [(tid, themes[tid][1], themes[tid][2], themes[tid][3]) for tid in order]


def tree_from(answers: dict, bbs_on: bool) -> List[fm.TreeItem]:
    """ answers: {'folders': .., 'rubrics': .., 'partners': ..} as the facade gave them (None: no data) """
    rubrics = answers.get('rubrics')
    return fm.build_tree(tree_counts(answers.get('folders')), rubric_counts(rubrics),
                         partner_counts(answers.get('partners')), bbs_on=bbs_on, themes=rubric_themes(rubrics))


def list_args(item_id: str, query: dict = None, before_id=None, limit: int = PAGE) -> dict:
    """ the arguments of facade.list() for a tree item: a rubric or partner is its folder plus that filter """
    args = {'folder': fm.folder_of(item_id), 'before_id': before_id, 'limit': limit}
    if item_id.startswith(fm.RUBRIC_PREFIX) and item_id != f'{fm.RUBRIC_PREFIX}*':
        args['rubric'] = item_id[len(fm.RUBRIC_PREFIX):]
    elif item_id.startswith(fm.PARTNER_PREFIX):
        args['partner'] = item_id[len(fm.PARTNER_PREFIX):]
    query = {k: v for k, v in (query or {}).items()
             if k in QUERY_KEYS and v not in (None, [], ()) and not (isinstance(v, str) and not v.strip())}
    if query:
        args['query'] = query
    return args


QUERY_KEYS = ('subject', 'from', 'to', 'text', 'fields')
BODY_FIELDS = ('subject', 'from', 'to', 'text')
# folders read from the DB: only there the search of DEV-DB looks into the mail text (BBS>GUI-64); the forward
# queue, hold and trash are filtered in memory by subject/from/to
DB_FOLDERS = frozenset(('pms_in', 'important', 'archive', 'pms_bl', 'bbs_pn', 'bbs_bl',
                        'outbox', 'sent', 'drafts', 'templates'))


def search_query(text: str, body: bool = False, item_id: str = '') -> dict:
    """ the search field -> facade query. 'from:MD2ABC to:MD1HST rest' sets the fields; the rest is the subject.
        body (checkbox 'in text') in a DB folder: the rest goes to DEV-DB's word search over subject, from, to and
        the mail text ({'text', 'fields'}); every word must be found """
    query, rest = {}, []
    for word in str(text or '').split():
        low = word.lower()
        for key, prefixes in (('from', ('from:', 'von:')), ('to', ('to:', 'an:'))):
            hit = next((p for p in prefixes if low.startswith(p)), None)
            if hit and len(word) > len(hit):
                query[key] = word[len(hit):].upper()
                break
        else:
            rest.append(word)
    if rest:
        if body and fm.folder_of(item_id) in DB_FOLDERS:
            query['text'] = ' '.join(rest)
            query['fields'] = list(BODY_FIELDS)
        else:
            query['subject'] = ' '.join(rest)
    return query


class ListPage:
    """ the rows of one list, page by page: first() for a new folder/search, more() appends the next page """

    def __init__(self):
        self.item_id, self.query = '', {}
        self.rows: List[dict] = []
        self.next = None
        self.total: Optional[int] = None
        self.failed = False
        self.searching = False
        self.own = ''               # own BBS call (old path): an own local mail has local time (time_is_local)

    def first_args(self, item_id: str, query: dict = None) -> dict:
        self.item_id, self.query = item_id, dict(query or {})
        self.rows, self.next, self.total, self.failed, self.searching = [], None, None, False, False
        return list_args(item_id, self.query)

    def more_args(self) -> Optional[dict]:
        """ the arguments for the next page; None when there is none """
        if self.next is None:
            return None
        return list_args(self.item_id, self.query, before_id=self.next)

    def take(self, answer: Optional[dict], item_id: str, query: dict = None) -> bool:
        """ a facade answer for (item_id, query); False if it belongs to a folder no longer shown (late answer
            of a slow page) - then nothing changes """
        if item_id != self.item_id or dict(query or {}) != self.query:
            return False
        if answer is None:
            self.failed = True
            return True
        self.rows += [row_of(x, item_id, self.own) for x in answer.get('items') or []]
        self.next = answer.get('next')
        self.searching = answer.get('done') is False       # a word search window: more to look through
        if answer.get('total') is not None:
            self.total = answer.get('total')
        return True
