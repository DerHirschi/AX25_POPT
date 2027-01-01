""" PRIO 86 (N150): the folder tree of the message center, the actions of a folder, filter and sort of its
    list - Tk-free.

One tree instead of the two tab levels of the old MSG center (user F1): 'own mail' (PMS) always, 'BBS
administration' only with forward on (F2). Bulletins and the forward queue unfold into their rubrics and
partners; counts (new/total) come from the data facade. """
import time
from typing import Dict, Iterable, List, Optional, Tuple

PMS_ROOT, BBS_ROOT = 'pms', 'bbs'
# id (= the folder id of bbs_center_facade.BbsCenterRead, DEV-BBS), parent, string key; tree order;
# drafts are SV with flag E (there is no separate 'saved' folder any more)
FOLDERS = (
    (PMS_ROOT, '', 'mc_f_pms'),
    ('pms_in', PMS_ROOT, 'mc_f_inbox'),
    ('important', PMS_ROOT, 'mc_f_important'),
    ('pms_bl', PMS_ROOT, 'mc_f_bulletins'),
    ('drafts', PMS_ROOT, 'mc_f_drafts'),
    ('templates', PMS_ROOT, 'mc_f_templates'),
    ('outbox', PMS_ROOT, 'mc_f_outbox'),
    ('sent', PMS_ROOT, 'mc_f_sent'),
    ('archive', PMS_ROOT, 'mc_f_archive'),
    ('trash', PMS_ROOT, 'mc_f_trash'),
    (BBS_ROOT, '', 'mc_f_bbs'),
    ('bbs_pn', BBS_ROOT, 'mc_f_all_pn'),
    ('bbs_bl', BBS_ROOT, 'mc_f_all_bl'),
    ('fwd_q', BBS_ROOT, 'mc_f_fwd_q'),
    ('hold', BBS_ROOT, 'mc_f_hold'),
)
FOLDER_IDS = tuple(f[0] for f in FOLDERS)
RUBRIC_PREFIX, PARTNER_PREFIX = 'rubric:', 'partner:'
MAX_RUBRICS = 30            # more rubrics with mail: the rest under one 'more' entry (user F7)
MORE_RUBRICS = f'{RUBRIC_PREFIX}*'      # PRIO 130: unfolds into the rest; clicked itself: all of them at once
# B12 (PRIO 163, sketch 7, doc/protokolle/bbs_themes.md 5): with bulletin themes the rubrics hang under their theme
# (bbs.rubrics gives theme/theme_pos/theme_label, the core assigns, the GUI groups). theme:<id> unfolds into its
# rubrics; clicked itself: the bulletins (the list has no filter for several rubrics). theme:<id>:* = its 'more'
THEME_PREFIX = 'theme:'
NEW_COUNTS = ('pms_in', 'pms_bl', 'bbs_pn', 'bbs_bl')     # folders whose bold count is 'new'; else total

# ---- actions (toolbar, keys); N5: row menus never send or delete - these run from the toolbar only. Hold: also
# in the row menu since BBS-295 (b, user decision 31.12.; reversible over Hold > Release)
A_NEW, A_REPLY, A_FORWARD, A_DELETE, A_RESTORE = 'new', 'reply', 'forward', 'delete', 'restore'
A_STAR, A_UNREAD, A_ARCHIVE, A_FROM_TEMPLATE = 'star', 'unread', 'archive', 'from_template'
A_EDIT, A_HOLD, A_RELEASE, A_DEQUEUE, A_SEND_NOW = 'edit', 'hold', 'release', 'dequeue', 'send_now'
A_REROUTE = 'reroute'           # R50 stage B: one waiting entry once to another partner (a dialog)
_READ = (A_REPLY, A_FORWARD, A_STAR, A_UNREAD, A_DELETE)
FOLDER_ACTIONS = {
    'pms_in': _READ + (A_ARCHIVE,),
    'important': _READ,
    'pms_bl': _READ + (A_ARCHIVE,),
    'archive': _READ,
    'drafts': (A_EDIT, A_DELETE),
    'templates': (A_FROM_TEMPLATE, A_EDIT, A_DELETE),
    'outbox': (A_FORWARD, A_DELETE),
    'sent': (A_FORWARD, A_DELETE),
    'trash': (A_RESTORE,),
    'bbs_pn': (A_FORWARD, A_HOLD),
    'bbs_bl': (A_FORWARD, A_HOLD),
    'fwd_q': (A_HOLD, A_REROUTE, A_DEQUEUE, A_SEND_NOW),
    'hold': (A_RELEASE, A_DELETE),
}


class TreeItem:
    __slots__ = ('id', 'parent', 'key', 'text', 'new', 'total')

    def __init__(self, iid: str, parent: str, key: str = '', text: str = '', new: int = 0, total: int = 0):
        self.id, self.parent, self.key, self.text, self.new, self.total = iid, parent, key, text, new, total

    def __repr__(self):
        return f'TreeItem({self.id!r}, {self.new}/{self.total})'

    @property
    def count(self) -> int:
        """ the number shown behind the name: new mail for the incoming folders, else all of the folder """
        return self.new if self.id in NEW_COUNTS or self.id.startswith((RUBRIC_PREFIX, THEME_PREFIX)) \
            else self.total


def _pair(value) -> Tuple[int, int]:
    if isinstance(value, (tuple, list)) and len(value) == 2:
        new, total = value
    else:
        new, total = 0, value
    try:
        return max(0, int(new or 0)), max(0, int(total or 0))
    except (TypeError, ValueError):
        return 0, 0


def _rubric_items(out: list, names: list, rubrics: dict, parent: str, more_id: str):
    """ the rubrics of one branch: the first MAX_RUBRICS, the rest under one 'more' entry (PRIO 130) """
    rest = names[MAX_RUBRICS:]
    for name in names[:MAX_RUBRICS]:
        n, t = _pair(rubrics[name])
        out.append(TreeItem(f'{RUBRIC_PREFIX}{name}', parent, text=str(name), new=n, total=t))
    if rest:
        n = sum(_pair(rubrics[r])[0] for r in rest)
        t = sum(_pair(rubrics[r])[1] for r in rest)
        out.append(TreeItem(more_id, parent, 'mc_f_more_rubrics', new=n, total=t))
        # PRIO 130 (user 28.12.): the rest was reachable only as one list; now each under 'more'
        for name in rest:
            n, t = _pair(rubrics[name])
            out.append(TreeItem(f'{RUBRIC_PREFIX}{name}', more_id, text=str(name), new=n, total=t))


def _theme_items(out: list, shown: list, rubrics: dict, themes) -> list:
    """ B12: the theme branches under the bulletins in the themes' order (only themes with mail); gives the
        rubrics without a known theme (they stay directly under the bulletins) """
    of = {}
    for tid, _key, _text, names in themes:
        for name in names:
            of.setdefault(name, tid)
    loose = [r for r in shown if r not in of]
    for tid, key, text, _names in themes:
        mine = [r for r in shown if of.get(r) == tid]
        if not mine:
            continue
        node = f'{THEME_PREFIX}{tid}'
        out.append(TreeItem(node, 'pms_bl', key, text, new=sum(_pair(rubrics[r])[0] for r in mine),
                            total=sum(_pair(rubrics[r])[1] for r in mine)))
        _rubric_items(out, mine, rubrics, node, f'{node}:*')
    return loose


def build_tree(counts: Dict[str, object] = None, rubrics: Dict[str, object] = None,
               partners: Dict[str, object] = None, bbs_on: bool = True, themes=None) -> List[TreeItem]:
    """ the tree, parents before children. counts {folder: (new, total) or total}; rubrics {name: (new, total)}
        only those with mail; partners {call: queued}. Without bbs_on no BBS branch (F2).
        themes (B12): [(id, text key, text, [rubric, ..])] in their order - the bulletins then group by theme;
        None or [] = no themes (the rubrics directly under the bulletins, as before) """
    counts, rubrics, partners = counts or {}, rubrics or {}, partners or {}
    out = []
    for iid, parent, key in FOLDERS:
        if not bbs_on and (iid == BBS_ROOT or parent == BBS_ROOT):
            continue
        new, total = _pair(counts.get(iid, 0))
        out.append(TreeItem(iid, parent, key, new=new, total=total))
        if iid == 'pms_bl':
            shown = sorted((r for r in rubrics if _pair(rubrics[r])[1]), key=lambda r: str(r).upper())
            if themes:
                shown = _theme_items(out, shown, rubrics, themes)
            _rubric_items(out, shown, rubrics, 'pms_bl', MORE_RUBRICS)
        elif iid == 'fwd_q':
            for call in sorted(partners, key=lambda c: str(c).upper()):
                _n, t = _pair(partners[call])
                out.append(TreeItem(f'{PARTNER_PREFIX}{call}', 'fwd_q', text=str(call), total=t))
    return out


def folder_of(item_id: str) -> str:
    """ the folder that decides the actions: a rubric is a bulletin folder, a partner a queue folder """
    if item_id.startswith((RUBRIC_PREFIX, THEME_PREFIX)):
        return 'pms_bl'
    if item_id.startswith(PARTNER_PREFIX):
        return 'fwd_q'
    return item_id


def actions_for(item_id: str, selected: int = 0) -> frozenset:
    """ the toolbar actions usable now: 'new' always; the others of the folder need a selected mail,
        reply/edit/from_template exactly one """
    acts = {A_NEW}
    if selected:
        for act in FOLDER_ACTIONS.get(folder_of(item_id), ()):
            if act in (A_REPLY, A_EDIT, A_FROM_TEMPLATE, A_SEND_NOW, A_REROUTE) and selected != 1:
                continue
            acts.add(act)
    return frozenset(acts)


def is_bbs_folder(item_id: str) -> bool:
    return folder_of(item_id) in {f[0] for f in FOLDERS if f[1] == BBS_ROOT}


# ------------------------------------------------------------------ list: filter and sort
# no 'with attachment' in stage 1: the DB does not know it (BBS>GUI-63)
QUICK_FILTERS = ('all', 'unread', 'important', 'today')
SEARCH_FIELDS = ('subject', 'from', 'to')


def _today_start(now: float) -> float:
    lt = time.localtime(now)
    return time.mktime((lt.tm_year, lt.tm_mon, lt.tm_mday, 0, 0, 0, 0, 0, -1))


def filter_rows(rows: Iterable[dict], text: str = '', quick: str = 'all', now: Optional[float] = None) -> list:
    """ the rows of the list that match the search text (in subject, from, to; case ignored, all words) and the
        quick filter. Row: {bid, from, to, subject, time (epoch), new, important, ...} """
    words = [w for w in str(text or '').lower().split() if w]
    start = _today_start(now if now is not None else time.time()) if quick == 'today' else None
    out = []
    for row in rows:
        if words:
            hay = ' '.join(str(row.get(f) or '') for f in SEARCH_FIELDS).lower()
            if not all(w in hay for w in words):
                continue
        if quick == 'unread' and not row.get('new'):
            continue
        if quick == 'important' and not row.get('important'):
            continue
        if start is not None:
            try:
                if float(row.get('time') or 0) < start:
                    continue
            except (TypeError, ValueError):
                continue
        out.append(row)
    return out


SORT_KEYS = ('time', 'from', 'to', 'subject', 'size', 'new', 'important')


# list columns: mail folders show the subject; the forward queue shows what the forwarder needs (sketch 2.3):
# BID, from, to / @BBS, type, waiting since, size
MAIL_COLUMNS = ('star', 'new', 'from', 'to', 'subject', 'time', 'size')
QUEUE_COLUMNS = ('new', 'bid', 'from', 'to', 'typ', 'time', 'size')


def list_columns(item_id: str) -> tuple:
    """ the columns the list shows for a tree item (the forward queue and its partners: QUEUE_COLUMNS) """
    return QUEUE_COLUMNS if folder_of(item_id) == 'fwd_q' else MAIL_COLUMNS


def sort_rows(rows: Iterable[dict], key: str = 'time', descending: bool = True) -> list:
    """ sorted by one column; texts without case, numbers as numbers, missing values last either way """
    rows = list(rows)

    def value(row):
        v = row.get(key)
        if v is None or v == '':
            return (1, 0, '')
        if isinstance(v, bool):
            return (0, int(v), '')
        if isinstance(v, (int, float)):
            return (0, v, '')
        return (0, 0, str(v).lower())
    present = [r for r in rows if value(r)[0] == 0]
    missing = [r for r in rows if value(r)[0] == 1]
    return sorted(present, key=value, reverse=descending) + missing
