"""
PRIO 163 (user F5/F6, sketch DEV-BBS/planung/SKIZZE_P163_THEMEN.md 4): the editing of the dialog "Bulletin themes",
Tk-free. The value is the BBS key bl_themes = {'themes': [{id, label, match}], 'default': id} (bbs/bbs_themes.py,
spec doc/protokolle/bbs_themes.md); the checks are those of bbs_themes.norm (the one save path bbs.cfg_apply checks
again). What the dialog shows of the box (counts, hits, rubrics without a theme) comes from bbs.themes_preview of
the core; with the BBS off from bbs_themes.preview(value, {}) here (no counts).

Rules of the sketch: a rubric goes to the FIRST theme that matches it; the default theme cannot be deleted; the
rubrics of a deleted theme fall into the default theme; the id of a saved theme is its NNTP group name (changing it
asks first, id_saved()).
"""
import copy

from bbs.bbs_themes import (ID_RE, LABEL_MAX, LOCAL, MATCH_MAX, PREFIX_RE, RUBRIC_RE,  # pure (IMPORT_PURE)
                             THEMES_MAX, factory, label_of, norm, preview)

NO_ERROR = ''


def match_entry_of(raw) -> str:
    """ one entry as bbs_themes.norm takes it (rubric, SAT*, @LOCAL; upper case), '' if it would refuse it """
    if not isinstance(raw, str):
        return ''
    word = raw.strip().upper()
    return word if word == LOCAL or RUBRIC_RE.match(word) or PREFIX_RE.match(word) else ''


def _theme(raw) -> dict:
    return {'id': str(raw.get('id') or '').strip().upper(), 'label': str(raw.get('label') or ''),
            'match': [str(m).strip().upper() for m in raw.get('match') or () if str(m).strip()]}


class ThemesEdit:
    """ the themes of the dialog; every change returns '' or the text key of why not """

    def __init__(self, value=None):
        self.themes, self.default = [], ''
        self.load(value)
        self._initial = self.value()
        self.saved_ids = {t['id'] for t in self.themes}

    # ------------------------------------------------------------------ value
    def load(self, value):
        """ a bl_themes value (stored, factory, imported); None / {} = no themes """
        raw = value if isinstance(value, dict) else {}
        self.themes = [_theme(t) for t in raw.get('themes') or () if isinstance(t, dict)]
        self.default = str(raw.get('default') or '').strip().upper()
        if self.themes and self.default not in self.ids():
            self.default = self.themes[-1]['id']

    def value(self) -> dict:
        if not self.themes:
            return {}
        return {'themes': copy.deepcopy(self.themes), 'default': self.default}

    def changed(self) -> bool:
        return self.value() != self._initial

    def mark_saved(self):
        """ after bbs.cfg_apply took the value: it is the new 'unchanged', its ids are saved ones """
        self._initial = self.value()
        self.saved_ids = set(self.ids())

    def errors(self) -> list:
        """ [(field, text key, where)] of bbs_themes.norm - empty when the value can be saved """
        return list(norm(self.value())[1]) if self.themes else []

    def ids(self) -> list:
        return [t['id'] for t in self.themes]

    def index_of(self, tid: str) -> int:
        tid = str(tid or '').upper()
        for n, theme in enumerate(self.themes):
            if theme['id'] == tid:
                return n
        return -1

    def label(self, n: int, text_of=None) -> str:
        return label_of(self.themes[n], text_of) if 0 <= n < len(self.themes) else ''

    # ------------------------------------------------------------------ themes
    def add(self, tid: str, label: str = '') -> str:
        """ a new theme, before the default theme when that is the last one (it takes the rest) """
        tid = str(tid or '').strip().upper()
        if len(self.themes) >= THEMES_MAX:
            return 'bbs_err_themes_many'
        err = self._id_error(tid)
        if err:
            return err
        err = self._label_error(label)
        if err:
            return err
        at = len(self.themes)
        if self.themes and self.themes[-1]['id'] == self.default:
            at -= 1
        self.themes.insert(at, {'id': tid, 'label': str(label or '').strip(), 'match': []})
        if not self.default:
            self.default = tid
        return NO_ERROR

    def rename(self, n: int, label: str) -> str:
        err = self._label_error(label)
        if err:
            return err
        self.themes[n]['label'] = str(label or '').strip()
        return NO_ERROR

    def id_saved(self, n: int) -> bool:
        """ the theme is saved already: its id is the name of its NNTP group (a change asks first) """
        return 0 <= n < len(self.themes) and self.themes[n]['id'] in self.saved_ids

    def set_id(self, n: int, tid: str) -> str:
        tid = str(tid or '').strip().upper()
        old = self.themes[n]['id']
        if tid == old:
            return NO_ERROR
        err = self._id_error(tid)
        if err:
            return err
        self.themes[n]['id'] = tid
        if self.default == old:
            self.default = tid
        return NO_ERROR

    def delete(self, n: int) -> str:
        """ the default theme stays; the rubrics of the deleted one go to the default theme (no entry kept) """
        if not 0 <= n < len(self.themes):
            return 'bbs_th_err_none'
        if self.themes[n]['id'] == self.default and len(self.themes) > 1:
            return 'bbs_th_err_del_default'
        del self.themes[n]
        if not self.themes:
            self.default = ''
        return NO_ERROR

    def move(self, n: int, step: int) -> int:
        """ up (-1) / down (+1); the new place (the same at an end) """
        to = n + step
        if not (0 <= n < len(self.themes) and 0 <= to < len(self.themes)):
            return n
        self.themes[n], self.themes[to] = self.themes[to], self.themes[n]
        return to

    def set_default(self, tid: str) -> str:
        if self.index_of(tid) < 0:
            return 'bbs_err_themes_default'
        self.default = str(tid).upper()
        return NO_ERROR

    # ------------------------------------------------------------------ entries (rubrics and patterns)
    def add_entry(self, n: int, entry: str) -> str:
        word = match_entry_of(entry)     
        if not word:
            return 'bbs_err_themes_match'
        match = self.themes[n]['match']
        if word in match:
            return NO_ERROR
        if len(match) >= MATCH_MAX:
            return 'bbs_err_themes_match_many'
        match.append(word)
        return NO_ERROR

    def remove_entries(self, n: int, entries) -> int:
        """ the entries out of the theme (its rubrics go to a later theme or the default one); how many """
        drop = {str(e).upper() for e in entries or ()}
        before = len(self.themes[n]['match'])
        self.themes[n]['match'] = [m for m in self.themes[n]['match'] if m not in drop]
        return before - len(self.themes[n]['match'])

    def assign(self, n: int, rubrics) -> str:
        """ rubrics to theme n (the arrow, a drag or a double click): the rubric itself as an entry there, out of
            the other themes where it stands by name (a pattern elsewhere stays - the first matching theme wins,
            the preview shows it) """
        words = []
        for rubric in rubrics or ():
            word = str(rubric or '').strip().upper()
            if not RUBRIC_RE.match(word):
                return 'bbs_err_themes_match'
            words.append(word)
        if len(set(self.themes[n]['match']) | set(words)) > MATCH_MAX:
            return 'bbs_err_themes_match_many'
        for m, theme in enumerate(self.themes):
            if m != n:
                theme['match'] = [e for e in theme['match'] if e not in words]
        for word in words:
            if word not in self.themes[n]['match']:
                self.themes[n]['match'].append(word)
        return NO_ERROR

    # ------------------------------------------------------------------ checks
    def _id_error(self, tid: str) -> str:
        if not ID_RE.match(tid):
            return 'bbs_err_themes_id'
        if tid in self.ids():
            return 'bbs_err_themes_id_twice'
        return NO_ERROR

    @staticmethod
    def _label_error(label) -> str:
        label = str(label or '')
        if len(label.strip()) > LABEL_MAX or not label.isprintable():
            return 'bbs_err_themes_label'
        return NO_ERROR


def new_id(edit: ThemesEdit, base: str = 'NEU') -> str:
    """ a free id for 'New' (the sysop changes it before saving): NEU, NEU2, ... """
    tid, n = base, 1
    while tid in edit.ids():
        n += 1
        tid = f'{base}{n}'
    return tid


def offline_preview(value) -> dict:
    """ the BBS is off (bbs.themes_preview answers 'BBS is off'): the assignment without counts """
    return preview(value or {}, {})


def theme_rows(preview: dict, edit: ThemesEdit, text_of=None) -> list:
    """ the rows of the left list: (pos, id, name, count or '', is default) in the order of the dialog's themes;
        the counts come from the preview when it is of the same themes """
    counts = {}
    if isinstance(preview, dict) and preview.get('ok'):
        counts = {t.get('id'): t.get('count') for t in preview.get('themes') or () if isinstance(t, dict)}
    rows = []
    for n, theme in enumerate(edit.themes):
        count = counts.get(theme['id'])
        rows.append((n + 1, theme['id'], edit.label(n, text_of), '' if count is None else int(count or 0),
                     theme['id'] == edit.default))
    return rows


def entry_rows(preview: dict, edit: ThemesEdit, n: int) -> list:
    """ the middle list for theme n: (entry, count, hits text, lost_to) - an entry that hits nothing of its own
        but rubrics of earlier themes is 'in <theme>' (grey) """
    if not 0 <= n < len(edit.themes):
        return []
    theme = edit.themes[n]
    pv = {}
    rubric_count = {}
    if isinstance(preview, dict) and preview.get('ok'):
        for t in preview.get('themes') or ():
            if isinstance(t, dict) and t.get('id') == theme['id']:
                pv = {e.get('entry'): e for e in t.get('entries') or () if isinstance(e, dict)}
                rubric_count = {r.get('rubric'): int(r.get('count') or 0) for r in t.get('rubrics') or ()
                                if isinstance(r, dict)}
    rows = []
    for entry in theme['match']:
        info = pv.get(entry) or {}
        hits = [h for h in info.get('hits') or () if isinstance(h, str)]
        count = sum(rubric_count.get(h, 0) for h in hits) if hits else (rubric_count.get(entry) if rubric_count
                                                                          else None)
        more = int(info.get('more') or 0)
        text = ''
        if entry.endswith('*') or entry == LOCAL:
            text = ' '.join(hits) + (f' +{more}' if more else '')
        rows.append((entry, '' if count is None else count, text, list(info.get('lost_to') or ())))
    return rows


def free_rows(preview: dict, filter_text: str = '') -> list:
    """ the right list: (rubric, count) of the rubrics no theme takes, filtered by a part of the name """
    if not isinstance(preview, dict) or not preview.get('ok'):
        return []
    part = str(filter_text or '').strip().upper()
    return [(r.get('rubric'), int(r.get('count') or 0)) for r in preview.get('free') or ()
            if isinstance(r, dict) and r.get('rubric') and part in str(r.get('rubric'))]


def tree_rows(preview: dict, edit: ThemesEdit, text_of=None) -> list:
    """ the preview 'tree' as the message center / NNTP / LT will show it: [(theme line, group, [rubric line])] """
    if not isinstance(preview, dict) or not preview.get('ok'):
        return []
    out = []
    for t in preview.get('themes') or ():
        if not isinstance(t, dict):
            continue
        n = edit.index_of(t.get('id'))
        name = edit.label(n, text_of) if n >= 0 else str(t.get('id'))
        mark = ' (D)' if t.get('default') else ''
        rubrics = [f"{r.get('rubric')}  {int(r.get('count') or 0)}" for r in t.get('rubrics') or ()
                   if isinstance(r, dict)]
        out.append((f"{t.get('pos')} {t.get('id')}  {name}{mark}  {int(t.get('count') or 0)}",
                     str(t.get('group') or ''), rubrics))
    return out
