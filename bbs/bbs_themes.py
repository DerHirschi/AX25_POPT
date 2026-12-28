"""
PRIO 163 (KOORDINATION>BBS-210/212, sketch DEV-BBS/planung/SKIZZE_P163_THEMEN.md): bulletin themes - like the
theme zones of FBB (THEMES.SYS: format and behaviour only, no code), for NNTP (one group per theme), the bulletin
tree of the message center, the CLI 'LT' and the remote GUI. A theme gathers rubrics; the first theme that matches
a rubric takes it; a rubric no theme matches goes to the default theme (factory DIVERS) and is warned about once.

Config (BBS key 'bl_themes', K1: missing = None = no themes, everything as before):
    {'themes': [{'id': 'SAT', 'label': 'Satellit', 'match': ['AMSAT', 'KEPS', 'SAT*']}, ...],
     'default': 'DIVERS'}
    id     [A-Z0-9][A-Z0-9-]{0,11}, unique (NNTP group bbs.<id lower>, CLI 'LT <id>')
    label  0..24 printable characters; '' = the translated factory name (string key bbs_theme_<id>) or the id
    match  0..64 entries: a rubric [A-Z0-9]{1,8}, a prefix 'SAT*' (1..7 characters and one '*' at the end) or
           '@LOCAL' (the rubrics of local_theme); no other wildcards, no regular expressions
    themes 1..50; default = the id of one of them
Themes only order the view: storing, forward, rights and hide_rubrics stay as they are.

Pure (no Tk, no DB); the unassigned list (Unassigned) writes data/bbs/themes_unassigned.json. Python 3.8.
"""
import json
import logging
import os
import re
import tempfile
import time

from cfg.log_helpers import log_throttled, safe_text
from cfg.logger_config import BBS_LOG

KEY = 'bl_themes'
LOCAL = '@LOCAL'
DEFAULT_ID = 'DIVERS'
THEMES_MAX = 50
MATCH_MAX = 64
LABEL_MAX = 24
ID_RE = re.compile(r'[A-Z0-9][A-Z0-9-]{0,11}\Z')
RUBRIC_RE = re.compile(r'[A-Z0-9]{1,8}\Z')
PREFIX_RE = re.compile(r'[A-Z0-9]{1,7}\*\Z')

# Factory proposal (F4: written for a new installation, offered by a button for a kept box). Usual rubric names,
# invented as a starting point - not taken from any live box. Labels '' = string key bbs_theme_<id>.
FACTORY = (
    ('AFU', ('AFU', 'AMATEUR', 'DARC', 'ARRL', 'RSGB', 'RUNDSPR', 'QSL', 'DIPLOM')),
    ('TECHNIK', ('TECHNIK', 'ANTENNE', 'QRP', 'KW', 'UKW', 'SHF', 'BAUANL', 'MESS*')),
    ('SAT', ('AMSAT', 'KEPS', 'KEPLER', 'SAT*')),
    ('DX', ('DX*', 'CONTEST', 'IOTA', 'SOTA', 'POTA')),
    ('DIGI', ('PACKET', 'TCPIP', 'APRS', 'DIGI*', 'NETROM', 'FT8', 'PSK', 'RTTY', 'WINLINK')),
    ('SOFT', ('SOFTWARE', 'LINUX', 'WINDOWS', '7PLUS', 'PROG*')),
    ('WX', ('WX', 'WETTER', 'METEO')),
    ('INFO', ('INFO', 'NEWS', 'ALL', 'TERMINE', 'MARKT', 'KLEINANZ')),
    ('LOKAL', (LOCAL, 'TEST')),
    (DEFAULT_ID, ()),
)
FACTORY_IDS = tuple(i for i, _m in FACTORY)


def factory() -> dict:
    """ the factory themes (a new installation, the button 'load factory themes') """
    return {'themes': [{'id': i, 'label': '', 'match': list(m)} for i, m in FACTORY], 'default': DEFAULT_ID}


def label_key(theme_id: str) -> str:
    return f'bbs_theme_{str(theme_id).lower()}'


def label_of(theme: dict, text_of=None) -> str:
    """ the name to show: the sysop's label, else the translated factory name (text_of(key) -> text or ''), else
        the id """
    label = str((theme or {}).get('label') or '')
    if label:
        return label
    tid = str((theme or {}).get('id') or '')
    if text_of is not None and tid in FACTORY_IDS:
        try:
            text = text_of(label_key(tid))
        except Exception:       # a missing text must not break a list: the id is shown
            text = ''
        if text and text != label_key(tid):
            return str(text)
    return tid


# ---------------------------------------------------------------------------------------------- check / norm
def _err(errors: list, where: str, key: str, value=''):
    """ one error of the field bl_themes (no dotted field: the settings window reads 'a.b' as partner a);
        the value names the theme: '3 SAT: KEPS?' """
    text = f'{where}: {value}' if where and value != '' else (where or str(value))
    errors.append((KEY, key, safe_text(str(text))[:48]))


def _match_entry(raw) -> str:
    if not isinstance(raw, str):
        return ''
    word = raw.strip().upper()
    if word == LOCAL or RUBRIC_RE.match(word) or PREFIX_RE.match(word):
        return word
    return ''


def norm(value):
    """ -> (cfg or None, errors [('bl_themes', text key, where: value)]). None / {} / no themes = no themes (no error). Every
        error leaves the whole value out (the one save path refuses it, bbs_cfg_check) """
    errors = []
    if value is None or value == {} or value == []:
        return None, errors
    if not isinstance(value, dict) or not isinstance(value.get('themes'), (list, tuple)):
        _err(errors, '', 'bbs_err_themes_form')
        return None, errors
    raw_themes = list(value.get('themes'))
    if not raw_themes:
        return None, errors
    if len(raw_themes) > THEMES_MAX:
        _err(errors, '', 'bbs_err_themes_many', f'{len(raw_themes)} > {THEMES_MAX}')
        return None, errors
    themes, seen = [], set()
    for n, raw in enumerate(raw_themes):
        field = str(n + 1)
        if not isinstance(raw, dict):
            _err(errors, field, 'bbs_err_themes_form')
            continue
        tid = str(raw.get('id') or '').strip().upper()
        if not ID_RE.match(tid):
            _err(errors, field, 'bbs_err_themes_id', tid)
            continue
        if tid in seen:
            _err(errors, field, 'bbs_err_themes_id_twice', tid)
            continue
        seen.add(tid)
        label = raw.get('label') or ''
        if not isinstance(label, str) or len(label) > LABEL_MAX or not label.isprintable():
            _err(errors, f'{field} {tid}', 'bbs_err_themes_label', label)
            continue
        match = raw.get('match') or []
        if not isinstance(match, (list, tuple)) or len(match) > MATCH_MAX:
            _err(errors, f'{field} {tid}', 'bbs_err_themes_match_many',
                 f'{len(match)} > {MATCH_MAX}' if isinstance(match, (list, tuple)) else '')
            continue
        words = []
        for entry in match:
            word = _match_entry(entry)
            if not word:
                _err(errors, f'{field} {tid}', 'bbs_err_themes_match', entry)
                break
            if word not in words:
                words.append(word)
        else:
            themes.append({'id': tid, 'label': label.strip(), 'match': words})
    default = str(value.get('default') or '').strip().upper()
    if not errors and default not in seen:
        _err(errors, '', 'bbs_err_themes_default', default)
    if errors:
        return None, errors
    return {'themes': themes, 'default': default}, errors


def of_cfg(pms_cfg) -> dict:
    """ the valid themes of a BBS config or None (missing - K1 old value -, empty or not valid: no themes) """
    raw = (pms_cfg or {}).get(KEY) if isinstance(pms_cfg, dict) else None
    cfg, errors = norm(raw)
    return None if errors else cfg


# ---------------------------------------------------------------------------------------------- assignment
class Assignment:
    """ rubric -> theme id for one config; built once per config and local_theme list (cheap lookups after) """

    def __init__(self, cfg, local=()):
        self.cfg = cfg if isinstance(cfg, dict) and cfg.get('themes') else None
        self.themes = list(self.cfg['themes']) if self.cfg else []
        self.default = self.cfg['default'] if self.cfg else ''
        self._order = {t['id']: n for n, t in enumerate(self.themes)}
        self._exact, prefixes = {}, []
        local = [str(r).upper() for r in (local or ()) if isinstance(r, str)]
        for n, theme in enumerate(self.themes):
            for word in theme['match']:
                if word == LOCAL:
                    for rubric in local:
                        self._exact.setdefault(rubric, n)
                elif word.endswith('*'):
                    prefixes.append((n, word[:-1]))
                else:
                    self._exact.setdefault(word, n)
        self._prefixes = sorted(prefixes)
        self._cache = {}

    @property
    def on(self) -> bool:
        return self.cfg is not None

    def _index(self, rubric: str):
        """ the index of the first theme that matches rubric, None if none (-> default theme) """
        best = self._exact.get(rubric)
        for n, prefix in self._prefixes:
            if best is not None and n >= best:
                break
            if rubric.startswith(prefix):
                best = n
                break
        return best

    def _hit(self, rubric) -> tuple:
        """ (theme id, assigned) of a rubric, cached """
        rubric = str(rubric or '').upper()
        hit = self._cache.get(rubric)
        if hit is None:
            n = self._index(rubric)
            hit = (self.themes[n]['id'], True) if n is not None else (self.default, False)
            if len(self._cache) < 4096:
                self._cache[rubric] = hit
        return hit

    def theme_of(self, rubric) -> str:
        """ the theme id of a rubric ('' without themes); the default theme for a rubric no theme matches """
        return self._hit(rubric)[0] if self.on else ''

    def is_assigned(self, rubric) -> bool:
        """ True if a theme matches rubric (False also without themes) """
        return self._hit(rubric)[1] if self.on else False

    def exact_rubrics(self, theme_id) -> list:
        """ the exact rubrics (also of @LOCAL) that end in this theme, sorted - an earlier theme that takes one by a
            prefix keeps it (the POST rule of bbs_nntp.md 10.2: one exact rubric is the rubric of the theme) """
        n = self._order.get(str(theme_id or '').upper())
        if n is None:
            return []
        return sorted(r for r, k in self._exact.items() if k == n and self._index(r) == n)

    def theme(self, theme_id) -> dict:
        n = self._order.get(str(theme_id or '').upper())
        return self.themes[n] if n is not None else {}

    def group(self, rubric_counts) -> list:
        """ rubric_counts {rubric: count} or [(rubric, count)] -> [{id, label, rubrics [(rubric, count)], count,
            default}] in theme order, only themes with bulletins; rubrics sorted by name. Without themes: [] """
        if not self.on:
            return []
        items = rubric_counts.items() if isinstance(rubric_counts, dict) else (rubric_counts or ())
        per = {}
        for rubric, count in items:
            name = str(rubric or '').upper()
            if not name:
                continue
            per.setdefault(self.theme_of(name), []).append((name, int(count or 0)))
        out = []
        for theme in self.themes:
            rubrics = sorted(per.get(theme['id'], ()))
            if rubrics:
                out.append({'id': theme['id'], 'label': theme.get('label', ''), 'rubrics': rubrics,
                            'count': sum(c for _r, c in rubrics), 'default': theme['id'] == self.default})
        return out

    def unassigned(self, rubrics) -> list:
        """ the rubrics of the list that no theme matches (they go to the default theme), sorted """
        if not self.on:
            return []
        return sorted({str(r).upper() for r in rubrics if r and not self.is_assigned(r)})


# ---------------------------------------------------------------------------------------------- unassigned
FILE_NAME = 'themes_unassigned.json'
UNASSIGNED_MAX = 500
FILE_MAX = 256 * 1024
SAVE_EVERY_S = 60
TEXT_MAX = 12


class Unassigned:
    """ the rubrics of the box that no theme takes (KOORDINATION>BBS-212): {rubric: {'n', 'first', 'last', 'bid',
        'box'}}, n = bulletins of it in the box. sync() compares the rubric list of the box (the BBS cron, once a
        minute: every way a bulletin comes in - forward, local, SMTP, NNTP, import - ends there) and gives each
        rubric ONE warning (log, GUI log, GUI note), with its newest bulletin; later bulletins only count. Kept over
        a restart. The first sync after themes were switched on gives one summary instead of a warning each. A
        rubric that gets a theme (or has no bulletin left) leaves the list; it is warned about again if it comes
        back without a theme. """

    def __init__(self, folder: str = '', clock=time.time, persist: bool = True):
        self._folder = folder
        self._clock = clock
        self._persist = bool(persist and folder)
        self._data = {}
        self._on = False            # themes were on at the last sync (else the next sync is the summary)
        self._dirty = False
        self._saved_at = 0.0
        self.invalid = 0            # rubrics of the last sync not of the form [A-Z0-9]{1,8}: counted, not kept
        self.over = 0               # rubrics of the last sync not kept because the list is full
        self._over_day = 0          # the day (epoch // 86400) of the last summary of a full list
        if self._persist:
            self._load()

    def sync(self, assignment: Assignment, counts, newest=None) -> tuple:
        """ counts {rubric: bulletins} of the box; newest(rubric) -> (bid, box) of its newest bulletin.
            -> (warn [(rubric, bid, box)], summary: number of rubrics noted without a warning each) """
        if not assignment.on:
            if self._data or self._on:
                self._data, self._on, self._dirty = {}, False, True
            return [], 0
        counts = {str(r).upper(): int(c or 0) for r, c in (counts.items() if isinstance(counts, dict) else counts)
                  if r and int(c or 0) > 0}
        free = assignment.unassigned(counts)
        self.invalid = sum(1 for r in free if not RUBRIC_RE.match(r))
        free = [r for r in free if RUBRIC_RE.match(r)]
        self.over = 0
        gone = [r for r in self._data if r not in counts or assignment.is_assigned(r)]
        for rubric in gone:
            del self._data[rubric]
        now = int(self._clock())
        warn, summary = [], 0
        for rubric in free:
            ent = self._data.get(rubric)
            if ent is not None:
                if ent['n'] != counts[rubric]:
                    ent['n'], ent['last'] = counts[rubric], now
                    self._dirty = True
                continue
            if len(self._data) >= UNASSIGNED_MAX:
                self.over += 1          # full (SECURITY>BBS-101 SOLL 1): no single warning, a summary a day
                continue
            bid, box = '', ''
            if self._on and newest is not None:
                try:
                    bid, box = newest(rubric) or ('', '')
                except Exception as ex:     # the warning still goes out, only without the bulletin
                    log_throttled(BBS_LOG, logging.WARNING, 'themes_newest', f'BBS themes: newest of {rubric}: {ex!r}')
            self._data[rubric] = {'n': counts[rubric], 'first': now, 'last': now, 'bid': _short(bid),
                                  'box': _short(str(box or '').split('.')[0])}
            if self._on:
                warn.append((rubric, self._data[rubric]['bid'], self._data[rubric]['box']))
            else:
                summary += 1
        if gone or warn or summary or not self._on:
            self._dirty = True
        self._on = True
        return warn, summary

    def full_notice(self) -> int:
        """ the number of rubrics left out of the full list, once a day (kept over a restart), else 0 """
        day = int(self._clock()) // 86400
        if not self.over or day == self._over_day:
            return 0
        self._over_day, self._dirty = day, True
        return self.over

    def rows(self) -> list:
        """ [{rubric, n, first, last, bid, box}] newest first (the theme dialog, LT DIVERS, remote GUI) """
        return [dict(self._data[r], rubric=r) for r in sorted(self._data, key=lambda r: (-self._data[r]['last'], r))]

    def __contains__(self, rubric) -> bool:
        return str(rubric or '').upper() in self._data

    def _path(self) -> str:
        return os.path.join(self._folder, FILE_NAME)

    def _load(self):
        path = self._path()
        try:
            if not os.path.isfile(path):
                return
            if os.path.getsize(path) > FILE_MAX:
                raise ValueError('file too big')
            with open(path, 'r', encoding='ascii') as f:
                raw = json.load(f)
            if not isinstance(raw, dict):
                raise ValueError('not a dict')
            self._data, self._on = _clean(raw.get('r') or {}), raw.get('on') is True
            day = raw.get('od', 0)
            self._over_day = day if isinstance(day, int) and not isinstance(day, bool) and day >= 0 else 0
        except (OSError, ValueError, TypeError, AttributeError) as ex:
            BBS_LOG.warning(f'BBS themes: {FILE_NAME} not read, set aside as {FILE_NAME}.bad ({ex!r})')
            self._data = {}
            try:
                os.replace(path, path + '.bad')
            except OSError:
                pass            # cannot move it: the next save overwrites it, nothing of it was taken over

    def save(self, force: bool = False) -> bool:
        if not self._persist or not self._dirty:
            return False
        now = self._clock()
        if not force and now - self._saved_at < SAVE_EVERY_S:
            return False
        try:
            os.makedirs(self._folder, mode=0o700, exist_ok=True)
            fd, tmp = tempfile.mkstemp(prefix='.themes_unassigned.', dir=self._folder)
            try:
                if hasattr(os, 'fchmod'):
                    os.fchmod(fd, 0o600)
                with os.fdopen(fd, 'w', encoding='ascii') as f:
                    json.dump({'r': self._data, 'on': self._on, 'od': self._over_day}, f, separators=(',', ':'),
                              sort_keys=True)
                os.replace(tmp, self._path())
            except BaseException:
                try:
                    os.unlink(tmp)
                except OSError:
                    pass            # the temp file is gone already; the error that matters is raised below
                raise
        except OSError as ex:
            log_throttled(BBS_LOG, logging.WARNING, 'themes_save', f'BBS themes: {FILE_NAME} not written: {ex!r}')
            return False
        self._dirty, self._saved_at = False, now
        return True


def _short(text) -> str:
    return ''.join(c for c in str(text or '').upper() if c.isascii() and (c.isalnum() or c in '-_#'))[:TEXT_MAX]


def _clean(raw) -> dict:
    if not isinstance(raw, dict):
        raise ValueError('not a dict')
    out = {}
    for rubric, ent in raw.items():
        if len(out) >= UNASSIGNED_MAX:
            break
        if not isinstance(rubric, str) or not RUBRIC_RE.match(rubric) or not isinstance(ent, dict):
            continue
        try:
            out[rubric] = {'n': max(0, int(ent.get('n', 0))), 'first': int(ent.get('first', 0)),
                           'last': int(ent.get('last', 0)), 'bid': _short(ent.get('bid')),
                           'box': _short(ent.get('box'))}
        except (TypeError, ValueError):
            continue
    return out


# ---------------------------------------------------------------------------------------------- CLI 'LT'
# LT [<no>|<id>|ALL] (user F1, KOORDINATION>BBS-212): 7-bit, at most 79 columns, header in one line, no address
CLI_WIDTH = 79
CLI_LABEL_W = 20
CLI_COL_W = 16              # one rubric cell 'AMSAT       80  '
CLI_HINT = "LT <no|id>: rubrics of a theme   L> <rubric>: its bulletins"


def _ascii(text: str) -> str:
    from cli.cli_help.help_render import transliterate
    text = transliterate(' '.join(str(text or '').split()), 'ascii')
    return ''.join(c if ' ' <= c <= '~' else '?' for c in text)


def _cut(text: str, width: int) -> str:
    return text if len(text) <= width else text[:width - 1] + '~'


def _rubric_cells(rubrics) -> list:
    """ [(rubric, count)] -> lines of 4 cells (rubric 8, count 5) """
    cells = [f'{r:<8} {c:>5}' for r, c in rubrics]
    return [('  '.join(cells[i:i + 4])).rstrip() for i in range(0, len(cells), 4)]


def find_theme(assignment: Assignment, word: str) -> int:
    """ the list index of the theme a CLI argument names (its number 1.. or its id), -1 if none """
    word = str(word or '').strip().upper()
    if word.isdigit():
        n = int(word) - 1
        return n if 0 <= n < len(assignment.themes) else -1
    for n, theme in enumerate(assignment.themes):
        if theme['id'] == word:
            return n
    return -1


def format_lt(assignment: Assignment, counts, box: str = '', arg: str = '', text_of=None,
              unassigned: int = 0) -> list:
    """ the lines of LT [<no>|<id>|ALL]; counts {rubric: bulletins} of the box (only visible bulletins) """
    counts = {str(r).upper(): int(c or 0) for r, c in (counts.items() if isinstance(counts, dict) else counts or ())
              if r and int(c or 0) > 0}
    box = _ascii(str(box or '').upper())[:9]
    arg = str(arg or '').strip().upper()
    if not assignment.on:
        lines = [_cut(f'No bulletin themes set up at {box} - {len(counts)} rubrics, '
                      f'{sum(counts.values())} bulletins', CLI_WIDTH)]
        lines += _rubric_cells(sorted(counts.items())) or ['(no bulletins)']
        lines.append('L> <rubric>: its bulletins')
        return lines
    groups = {g['id']: g for g in assignment.group(counts)}
    if arg and arg != 'ALL':
        n = find_theme(assignment, arg)
        if n < 0:
            return [_cut(f'LT: no theme {_ascii(arg)} - LT shows the list', CLI_WIDTH)]
        theme = assignment.themes[n]
        group = groups.get(theme['id']) or {'rubrics': [], 'count': 0}
        label = _ascii(label_of(theme, text_of))
        head = f"Theme {n + 1} {label} ({theme['id']}) - {len(group['rubrics'])} rubrics, {group['count']} bulletins"
        lines = [_cut(head, CLI_WIDTH)]
        if theme['id'] == assignment.default:
            lines.append('Default theme: takes every rubric no other theme takes')
        lines += _rubric_cells(group['rubrics']) or ['(no bulletins)']
        lines.append('L> <rubric>: its bulletins')
        return lines
    shown = [(n, t) for n, t in enumerate(assignment.themes) if arg == 'ALL' or t['id'] in groups]
    lines = [_cut(f'Bulletin themes of {box} - {len(groups)} themes, {len(counts)} rubrics, '
                  f'{sum(counts.values())} bulletins', CLI_WIDTH),
             f"{'No':>3} {'Theme':<{CLI_LABEL_W}} {'Bull':>5}  Rubrics",
             f"{'-' * 3} {'-' * CLI_LABEL_W} {'-' * 5}  {'-' * (CLI_WIDTH - 32)}"]
    rest_w = CLI_WIDTH - 32
    for n, theme in shown:
        group = groups.get(theme['id']) or {'rubrics': [], 'count': 0}
        names = [r for r, _c in group['rubrics']]
        text = ''
        for k, name in enumerate(names):
            more = f' +{len(names) - k}'
            cand = (text + ' ' + name).strip()
            if len(cand) + (len(more) if k < len(names) - 1 else 0) > rest_w:
                text += more
                break
            text = cand
        mark = '*' if theme['id'] == assignment.default else ' '
        label = _cut(_ascii(label_of(theme, text_of)), CLI_LABEL_W)
        lines.append(f"{n + 1:>2}{mark} {label:<{CLI_LABEL_W}} {group['count']:>5}  {text}".rstrip())
    if not shown:
        lines.append('(no bulletins)')
    lines.append('* default theme' + (f': {unassigned} rubrics have no theme of their own' if unassigned else ''))
    lines.append(CLI_HINT)
    return [line[:CLI_WIDTH] for line in lines]


# ---------------------------------------------------------------------------------------------- the theme dialog
# bbs.themes_preview (PRIO 163, sketch 4.2/4.3): the three lists and the tree of the dialog for an unsaved value,
# computed in the core (local and remote GUI get the same answer). Read only; saving is bbs.cfg_apply.
PREVIEW_HITS = 20               # rubrics shown per pattern entry
PREVIEW_RUBRICS = 1000          # rubrics of the box looked at (bbs_web_rubrics limit)


def preview(value, counts, local=(), unassigned_rows=(), hidden=(), group_of=None) -> dict:
    """ value: the bl_themes value of the dialog; counts {rubric: bulletins} of the box (visible bulletins);
        unassigned_rows: Unassigned.rows() (first/last seen); hidden: NNTP hide_rubrics; group_of(theme id) -> the
        NNTP group name. -> {'ok': False, 'errors': [[field, key, where]]} or {'ok': True, 'themes': [...],
        'free': [...], 'rubrics': n, 'bulletins': n} - see doc/protokolle/bbs_themes.md 5 """
    cfg, errors = norm(value)
    if errors:
        return {'ok': False, 'errors': [list(e) for e in errors]}
    counts = {str(r).upper(): int(c or 0)
              for r, c in (counts.items() if isinstance(counts, dict) else counts or ()) if r and int(c or 0) > 0}
    hidden = {str(h).upper() for h in hidden or ()}
    assign = Assignment(cfg, local)
    out = {'ok': True, 'on': assign.on, 'default': assign.default, 'rubrics': len(counts),
           'bulletins': sum(counts.values()), 'themes': [], 'free': []}
    seen = {r['rubric']: r for r in unassigned_rows or () if isinstance(r, dict) and r.get('rubric')}
    if not assign.on:
        out['free'] = [_free_row(r, n, seen) for r, n in sorted(counts.items())]
        return out
    per = {}
    for rubric in sorted(counts):
        per.setdefault(assign.theme_of(rubric), []).append(rubric)
    local = [str(r).upper() for r in local or () if isinstance(r, str)]
    for n, theme in enumerate(assign.themes):
        rubrics = per.get(theme['id'], [])
        entries = []
        for entry in theme['match']:
            words = local if entry == LOCAL else None
            hits = sorted(r for r in counts if (r in words if words is not None else
                                                (r.startswith(entry[:-1]) if entry.endswith('*') else r == entry)))
            mine = [r for r in hits if assign.theme_of(r) == theme['id']]
            lost = sorted({assign.theme_of(r) for r in hits if assign.theme_of(r) != theme['id']})
            entries.append({'entry': entry, 'hits': mine[:PREVIEW_HITS], 'more': max(0, len(mine) - PREVIEW_HITS),
                            'lost_to': lost[:5]})
        out['themes'].append({
            'id': theme['id'], 'label': theme['label'], 'pos': n + 1, 'default': theme['id'] == assign.default,
            'group': group_of(theme['id']) if group_of is not None else '',
            'count': sum(counts[r] for r in rubrics),
            'rubrics': [{'rubric': r, 'count': counts[r], 'assigned': assign.is_assigned(r), 'hidden': r in hidden}
                        for r in rubrics],
            'entries': entries})
    out['free'] = [_free_row(r, counts[r], seen) for r in sorted(counts) if not assign.is_assigned(r)]
    return out


def _free_row(rubric: str, count: int, seen: dict) -> dict:
    row = seen.get(rubric) or {}
    return {'rubric': rubric, 'count': count, 'first': row.get('first'), 'last': row.get('last'),
            'bid': row.get('bid', ''), 'box': row.get('box', '')}


def center_rows(rows, assignment: Assignment) -> list:
    """ the rubric rows of the message center ([{rubric, count}], bbs.rubrics) with the theme of each (sketch 7):
        theme (id), theme_pos (1..), theme_label (the sysop's label, '' = the factory name: text key
        bbs_theme_<id> in the language of the GUI, else the id), theme_default. Without themes the rows as they are
        (old GUIs ignore the new fields) """
    if not isinstance(assignment, Assignment) or not assignment.on:
        return list(rows)
    out = []
    for row in rows:
        name = row.get('rubric', '')
        name = bytes(name).decode('latin-1') if isinstance(name, (bytes, bytearray)) else str(name or '')
        tid = assignment.theme_of(name)
        theme = assignment.theme(tid)
        out.append(dict(row, theme=tid, theme_pos=assignment.themes.index(theme) + 1 if theme else 0,
                        theme_label=str(theme.get('label', '')), theme_default=tid == assignment.default))
    return out


# ---------------------------------------------------------------------------------------------- import THEMES.SYS
# bbs.themes_parse (PRIO 163 step 2, sketch 5): the text of an FBB THEMES.SYS -> a bl_themes value for the dialog.
# Format and behaviour after the FBB documentation and a run on a test box (DEV-TestBBS WISSEN_FBB.md 11, no
# source code): one line per theme, the first word its name, the other words the rubrics (TO fields) of it;
# '*' in front, at the end or both; a line with the name alone is the catch-all (here the default theme). The
# client reads the file on ITS computer and sends the text; nothing is written (saving is bbs.cfg_apply).
PARSE_BYTES_MAX = 64 * 1024
PARSE_HINTS_MAX = 20
PARSE_HINT_TEXT = 60


def themes_parse(text) -> dict:
    """ -> {'ok': True, 'value': bl_themes value, 'hints': [text], 'lines': n} or {'ok': False, 'error': text key,
        'hints': [...]}. The size is checked in bytes before decoding (SECURITY>BBS-101 SOLL 2); too many themes
        or entries are an error, never cut silently """
    raw = text.encode('utf-8', 'replace') if isinstance(text, str) else bytes(text or b'')
    if len(raw) > PARSE_BYTES_MAX:
        return {'ok': False, 'error': 'bbs_err_themes_many', 'hints': [f'more than {PARSE_BYTES_MAX} bytes']}
    try:
        body = raw.decode('utf-8')
    except UnicodeDecodeError:
        body = raw.decode('latin-1')            # an FBB file of the box: 8 bit
    hints = []

    def hint(line_no: int, what: str):
        if len(hints) < PARSE_HINTS_MAX:
            hints.append(_cut_hint(f'line {line_no}: {what}'))
        elif len(hints) == PARSE_HINTS_MAX:
            hints.append('... more hints left out')
    themes, ids, default, lines = [], set(), '', 0
    for line_no, line in enumerate(body.splitlines(), 1):
        words = line.split()
        if not words:
            continue
        lines += 1
        name, entries = words[0], words[1:]
        if len(themes) >= THEMES_MAX:
            return {'ok': False, 'error': 'bbs_err_themes_many', 'hints': [f'more than {THEMES_MAX} themes']}
        tid = _theme_id(name, len(themes) + 1, ids)
        if tid != name.upper():
            hint(line_no, f'name {_ascii(name)[:20]} -> id {tid}')
        ids.add(tid)
        label = _ascii(name)[:LABEL_MAX] if tid != name.upper() else ''
        match = []
        for word in entries:
            entry = word.upper()
            if RUBRIC_RE.match(entry) or PREFIX_RE.match(entry):
                if entry not in match:
                    match.append(entry)
            elif entry.startswith('*'):
                hint(line_no, f'{_ascii(word)[:12]} left out: only RUBRIC or PREFIX* - assign by hand')
            else:
                hint(line_no, f'{_ascii(word)[:12]} left out: not a rubric')
        if len(match) > MATCH_MAX:
            return {'ok': False, 'error': 'bbs_err_themes_match_many',
                    'hints': [f'line {line_no}: more than {MATCH_MAX} entries']}
        if not entries:
            if default:
                hint(line_no, f'{tid}: a second catch-all, an empty theme')
            else:
                default = tid
        themes.append({'id': tid, 'label': label, 'match': match})
    if not themes:
        return {'ok': False, 'error': 'bbs_err_themes_form', 'hints': ['no theme in the text']}
    if not default:
        if len(themes) >= THEMES_MAX:
            return {'ok': False, 'error': 'bbs_err_themes_many', 'hints': ['no catch-all line and 50 themes']}
        default = _theme_id(DEFAULT_ID, len(themes) + 1, ids)
        themes.append({'id': default, 'label': '', 'match': []})
        hints.insert(0, f'no catch-all line: default theme {default} added')
        if len(hints) > PARSE_HINTS_MAX + 1:
            hints = hints[:PARSE_HINTS_MAX] + ['... more hints left out']
    value = {'themes': themes, 'default': default}
    cfg, errors = norm(value)
    if errors:
        return {'ok': False, 'error': errors[0][1], 'hints': [_cut_hint(e[2]) for e in errors[:PARSE_HINTS_MAX]]}
    return {'ok': True, 'value': cfg, 'hints': hints, 'lines': lines}


def _theme_id(name: str, n: int, ids: set) -> str:
    base = ''.join(c for c in _ascii(name).upper() if c.isalnum() or c == '-').lstrip('-')[:12] or f'T{n}'
    tid, k = base, 2
    while tid in ids:
        tail = f'-{k}'
        tid, k = base[:12 - len(tail)] + tail, k + 1
    return tid


def _cut_hint(text) -> str:
    text = _ascii(text)
    return text if len(text) <= PARSE_HINT_TEXT else text[:PARSE_HINT_TEXT - 3] + '...'
