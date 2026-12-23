""" PRIO 86 (N150): the message center's view of the read facade of DEV-BBS (bbs/bbs_center_facade.BbsCenterRead,
    BBS>GUI-61, confirmed GUI>BBS-53) - Tk-free.

The facade is only called from a helper thread (HoldRunner), never from the Tk thread; a part that fails gives
None there. This module turns its answers into the tree counts and list rows of folder_model and keeps the paging
of one list (newest first, 'next' = the before_id of the next page). """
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


def row_of(item: dict) -> dict:
    """ one facade row -> a list row: {key, mid, bid, typ, from, to, subject, size, time, new, important,
        attachment, rubric, partner, flag}. key: the id the facade reads it by (BID in fwd_q/hold, else mid). """
    item = item or {}
    try:
        ts = float(item.get('ts')) if item.get('ts') is not None else None
    except (TypeError, ValueError):
        ts = None
    try:
        size = int(item.get('size')) if item.get('size') is not None else None
    except (TypeError, ValueError):
        size = None
    return {
        'mid': item.get('mid'), 'bid': _text(item.get('bid')), 'typ': _text(item.get('typ')),
        'from': _addr(item.get('from_call'), item.get('from_bbs')),
        'to': _addr(item.get('to_call'), item.get('to_bbs')),
        'subject': _text(item.get('subject')), 'size': size, 'time': ts,
        'new': bool(item.get('new')), 'important': bool(item.get('important')),
        'attachment': bool(item.get('binary')), 'flag': _text(item.get('flag')),
        'rubric': _text(item.get('rubric')), 'partner': _text(item.get('partner')),
    }


def key_of(folder: str, row: dict):
    """ the id read()/the setters take: the BID in the forward queue and hold, else the message id """
    return row.get('bid') if fm.folder_of(folder) in ('fwd_q', 'hold') else row.get('mid')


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


def tree_from(answers: dict, bbs_on: bool) -> List[fm.TreeItem]:
    """ answers: {'folders': .., 'rubrics': .., 'partners': ..} as the facade gave them (None: no data) """
    return fm.build_tree(tree_counts(answers.get('folders')), rubric_counts(answers.get('rubrics')),
                         partner_counts(answers.get('partners')), bbs_on=bbs_on)


def list_args(item_id: str, query: dict = None, before_id=None, limit: int = PAGE) -> dict:
    """ the arguments of facade.list() for a tree item: a rubric or partner is its folder plus that filter """
    args = {'folder': fm.folder_of(item_id), 'before_id': before_id, 'limit': limit}
    if item_id.startswith(fm.RUBRIC_PREFIX) and item_id != f'{fm.RUBRIC_PREFIX}*':
        args['rubric'] = item_id[len(fm.RUBRIC_PREFIX):]
    elif item_id.startswith(fm.PARTNER_PREFIX):
        args['partner'] = item_id[len(fm.PARTNER_PREFIX):]
    query = {k: v for k, v in (query or {}).items() if k in ('subject', 'from', 'to') and str(v or '').strip()}
    if query:
        args['query'] = query
    return args


def search_query(text: str) -> dict:
    """ the search field -> facade query. 'from:MD2ABC to:MD1HST rest' sets the fields; the rest is the subject
        (stage 1 without full text, DEV-BBS) """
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

    def first_args(self, item_id: str, query: dict = None) -> dict:
        self.item_id, self.query = item_id, dict(query or {})
        self.rows, self.next, self.total, self.failed = [], None, None, False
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
        self.rows += [row_of(x) for x in answer.get('items') or []]
        self.next = answer.get('next')
        if answer.get('total') is not None:
            self.total = answer.get('total')
        return True
