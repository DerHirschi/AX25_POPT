"""
Settings tab "Notifications" (Headless S2/S6, decision E5 B-0304): Tk-free model.

Labels, help texts and limits come from the schema cfg/schema/notify.py, values and defaults from
cfg/notify_cfg.py. This module turns the config into a form (strings and bools for the widgets)
and back, with error list (path, string key, args), like gui/settings/web_model.py.

Rules (planung/HEADLESS/SKIZZE_GUI_BENACHRICHTIGUNGEN.md §5, §10):
* The section is local only: this tab and the console are the only writers.
* The bot token is never part of the form or of any display text: only "set" / "not set".
  A new token is handed to collect() apart from the form; KEEP leaves it as it is.
* "Details" is one tick per target; switching it on for a target that leaves the station
  (Telegram) needs a confirmation (needs_confirm).
* The test button works on the saved config only: locked while the form has changes.
* Unknown keys (e.g. api_url of the tests) are kept.
* Monthly report (PRIO 54, core/notify/status_report.py): switch, category and note in the form
  ('report'); the preview is the core's notify.report_preview (core/notify/notify_ui_port.py, CONFIG-95 F4).
"""
import copy
import re

from cfg.log_helpers import safe_text
from cfg.notify_cfg import (CALL_MAX_LEN, CALLS_MAX, CATEGORIES, CHAT_ID_RANGE, REPORT_DIST_MAX, REPORT_INTERVALS, REPORT_NOTE_MAX,  # noqa: F401 (the page)
                            TELEGRAM_MAX_CHATS, WINDOW_RANGE, HELD_EVERY_RANGE,
                            clean_dist, clean_topic, normalize_notify_cfg, split_calls, sysop_of, valid_call,
                            valid_token)
from cfg.schema.notify import CATEGORY_TEXTS, ENTRIES, GROUPS
from cfg.notify_category_tr import CATEGORY_TR, FIELD_TR

KEEP = object()                 # collect(token=KEEP): the stored token stays
DELETE = ''                     # collect(token=DELETE): the stored token is removed

TARGETS = ('log', 'telegram', 'pr_mail', 'popup')   # offered targets, in this order; others of the config follow
EXTERNAL = frozenset(('telegram', 'pr_mail'))   # targets that leave the station (details need a confirmation)
TELEGRAM_DEFAULT = {'enabled': False, 'details': False, 'commands': True}

# problem texts of the targets (English, never with the token) -> string key
PROBLEM_KEYS = {
    'no valid bot token':   'notify_prob_token',
    'no chat id':           'notify_prob_chat',
    'api_url not allowed':  'notify_prob_url',
    'unknown target type':  'notify_prob_type',
    'no receiver call':     'notify_prob_call',
    'receiver call not valid': 'notify_prob_call_bad',
    'BBS not running':      'notify_prob_bbs',
    'BBS cannot take system mail': 'notify_prob_bbs_old',
}

_SPLIT = re.compile(r'[,;\s]+')


def text_of(pair, lang: int) -> str:
    """ (DE, EN) of the schema: DE for language index 0, else EN. """
    return pair[0] if lang == 0 else pair[1]


def entry(path: str) -> dict:
    for item in ENTRIES:
        if item['path'] == path:
            return item
    raise KeyError(path)


def _tr(texts, lang: int):
    """ the text of language index 2..10 from a FIELD_TR tuple, None if there is none """
    i = lang - 2 if isinstance(lang, int) else -1
    return texts[i] if texts and 0 <= i < len(texts) and texts[i] else None


def label(path: str, lang: int) -> str:
    return _tr(FIELD_TR.get(path, {}).get('label'), lang) or text_of(entry(path)['label'], lang)


def help_text(path: str, lang: int) -> str:
    return (_tr(FIELD_TR.get(path, {}).get('help'), lang)
            or text_of(entry(path)['help'] or entry(path)['label'], lang))


def choices(path: str, lang: int) -> list:
    """ [(value, text)] of a choice entry """
    tr = FIELD_TR.get(path, {}).get('choices', {})
    return [(value, _tr(tr.get(value), lang) or text_of(texts, lang)) for value, texts in entry(path)['choices']]


def group_title(group: str, lang: int) -> str:
    return text_of(GROUPS[group], lang)


def categories() -> list:
    """ category keys in the order of CATEGORIES """
    return list(CATEGORIES)


def _category_text(cat: str, part: int, lang) -> str:
    """ part 0 = label, 1 = help. DE/EN from CATEGORY_TEXTS, languages 2..10 from CATEGORY_TR, else EN """
    try:
        idx = int(lang) - 2
    except (TypeError, ValueError):
        idx = -1
    texts = CATEGORY_TR.get(cat, ((), ()))[part]
    if 0 <= idx < len(texts) and texts[idx]:
        return texts[idx]
    return text_of(CATEGORY_TEXTS[cat][part], lang)


def category_label(cat: str, lang: int) -> str:
    return _category_text(cat, 0, lang)


def category_help(cat: str, lang: int) -> str:
    return _category_text(cat, 1, lang)


def target_names(cfg: dict) -> list:
    """ columns of the event table: the offered targets, then other targets of the config """
    cfg = normalize_notify_cfg(cfg)
    return list(TARGETS) + sorted(n for n in cfg['targets'] if n not in TARGETS)


# ---------------------------------------------------------------------- cfg -> form
def _target_form(cfg: dict, name: str) -> dict:
    tcfg = cfg['targets'].get(name)
    if tcfg is None:
        tcfg = TELEGRAM_DEFAULT if name == 'telegram' else {'enabled': False}
    cats = tcfg.get('categories') or cfg['categories']
    return {
        'enabled': bool(tcfg.get('enabled')),
        'details': bool(tcfg.get('details', cfg['details'])),
        'categories': {cat: bool(cats.get(cat, False)) for cat in CATEGORIES},
    }


def form_from_cfg(notify_cfg: dict) -> dict:
    """ The form: no token, chat ids as text. """
    cfg = normalize_notify_cfg(notify_cfg)
    tg = cfg['targets'].get('telegram') or {}
    return {
        'enabled':  bool(cfg['enabled']),
        'window_s': str(cfg['window_s']),
        'held_every_min': str(cfg['held_every_min']),      # B7
        'targets':  {name: _target_form(cfg, name) for name in target_names(cfg)},
        'telegram': {
            'chat_ids': ', '.join(str(c) for c in _chat_list(tg.get('chat_ids'))),
            'commands': bool(tg.get('commands', TELEGRAM_DEFAULT['commands'])),
        },
        'pr_mail': {'call': str((cfg['targets'].get('pr_mail') or {}).get('call', '') or '')},
        'report': dict(cfg['status_report']),
    }


def _chat_list(value) -> list:
    if isinstance(value, (list, tuple)):
        return [c for c in value if isinstance(c, int) and not isinstance(c, bool)]
    return []


def token_set(notify_cfg: dict) -> bool:
    tg = normalize_notify_cfg(notify_cfg)['targets'].get('telegram') or {}
    return bool(str(tg.get('token') or '').strip())


# ---------------------------------------------------------------------- form -> cfg
def parse_chat_ids(text: str):
    """ '123, -100456' -> ([123, -100456], bad parts). Invalid parts are errors, not dropped silently. """
    good, bad = [], []
    lo, hi = CHAT_ID_RANGE
    for part in _SPLIT.split(str(text or '')):
        if not part:
            continue
        try:
            chat = int(part)
        except ValueError:
            bad.append(safe_text(part, 20))
            continue
        if chat == 0 or not lo <= chat <= hi:
            bad.append(safe_text(part, 20))
        elif chat not in good:
            good.append(chat)
    return good, bad


def _valid_token(token: str) -> bool:
    return valid_token(token)


def collect(notify_cfg: dict, form: dict, lang: int = 1, token=KEEP, sysop=None):
    """ (new config, errors). errors: (path, string key, args). token: KEEP, DELETE or a new token.
        sysop: the sysop call of the BBS settings (sysop_call(bbs cfg) of the page's config view) """
    old = normalize_notify_cfg(notify_cfg)
    new = copy.deepcopy(old)
    errors = []
    new['enabled'] = bool(form.get('enabled', old['enabled']))
    window = str(form.get('window_s', old['window_s'])).strip()
    lo, hi = WINDOW_RANGE
    try:
        number = int(window)
    except ValueError:
        number = None
    if number is None or not lo <= number <= hi:
        errors.append(('notify.window_s', 'notify_err_range', (label('notify.window_s', lang), lo, hi)))
    else:
        new['window_s'] = number
    held = str(form.get('held_every_min', old['held_every_min'])).strip()      # B7
    lo, hi = HELD_EVERY_RANGE
    try:
        number = int(held)
    except ValueError:
        number = None
    if number is None or not lo <= number <= hi:
        errors.append(('notify.held_every_min', 'notify_err_range', (label('notify.held_every_min', lang), lo, hi)))
    else:
        new['held_every_min'] = number

    tg_form = form.get('telegram', {})
    pm_form = form.get('pr_mail', {})
    for name, tform in form.get('targets', {}).items():
        if name not in old['targets'] and name not in TARGETS:
            continue
        if name not in old['targets'] and not _touched(old, name, tform, tg_form, token, pm_form):
            continue                    # never set up: no empty entry in the config
        tcfg = new['targets'].setdefault(name, {})
        tcfg['enabled'] = bool(tform.get('enabled'))
        # details/categories: written when the target has its own or the form differs from the global
        # default (so an unchanged form gives the same config: has_changes stays False)
        details = bool(tform.get('details'))
        if 'details' in tcfg or details != old['details']:
            tcfg['details'] = details
        cats = {cat: bool(tform.get('categories', {}).get(cat)) for cat in CATEGORIES}
        if 'categories' in tcfg or cats != old['categories']:
            tcfg['categories'] = cats

    tg = new['targets'].get('telegram')
    if tg is not None:
        chats, bad = parse_chat_ids(tg_form.get('chat_ids', ''))
        if bad:
            errors.append(('notify.targets.telegram.chat_ids', 'notify_err_chats',
                           (label('notify.targets.*.chat_ids', lang), ', '.join(bad))))
        elif len(chats) > TELEGRAM_MAX_CHATS:
            errors.append(('notify.targets.telegram.chat_ids', 'notify_err_chats_many',
                           (label('notify.targets.*.chat_ids', lang), TELEGRAM_MAX_CHATS)))
        elif chats or 'chat_ids' in tg:
            tg['chat_ids'] = chats
        commands = bool(tg_form.get('commands', TELEGRAM_DEFAULT['commands']))
        if 'commands' in tg or commands != TELEGRAM_DEFAULT['commands']:
            tg['commands'] = commands
        if token is not KEEP:
            token = str(token or '').strip()
            if not token:
                tg.pop('token', None)
            elif _valid_token(token):
                tg['token'] = token
            else:
                errors.append(('notify.targets.telegram.token', 'notify_err_token', ()))
        if tg.get('enabled') and not errors:
            if not str(tg.get('token') or ''):
                errors.append(('notify.targets.telegram.token', 'notify_err_token_missing', ()))
            if not tg.get('chat_ids'):
                errors.append(('notify.targets.telegram.chat_ids', 'notify_err_chats_missing', ()))
    pm = new['targets'].get('pr_mail')
    if pm is not None:
        _collect_pr_mail(pm, pm_form, lang, errors, sysop_call() if sysop is None else sysop)
    if 'report' in form:
        _collect_report(new, form['report'], lang, errors)
    return normalize_notify_cfg(new), errors


def _collect_report(new: dict, form: dict, lang: int, errors: list):
    rep = new['status_report']
    rep['enabled'] = bool(form.get('enabled'))
    topic_in = str(form.get('topic', '') or '').strip()
    topic = clean_topic(topic_in)
    if topic_in and not topic:
        errors.append(('notify.status_report.topic', 'notify_err_topic', (label('notify.status_report.topic', lang),)))
    else:
        rep['topic'] = topic or rep['topic']
    if form.get('interval') in REPORT_INTERVALS:          # PRIO 129 e
        rep['interval'] = form['interval']
    dist_in = str(form.get('dist', '') or '').strip()
    dist = clean_dist(dist_in)
    if dist_in and not dist:
        errors.append(('notify.status_report.dist', 'notify_err_dist', (label('notify.status_report.dist', lang),)))
    else:
        rep['dist'] = dist
    note = str(form.get('note', '') or '').strip()
    if len(note) > REPORT_NOTE_MAX:
        errors.append(('notify.status_report.note', 'notify_err_note',
                       (label('notify.status_report.note', lang), REPORT_NOTE_MAX)))
    else:
        rep['note'] = note


def dist_needs_confirm(notify_cfg: dict, form: dict) -> bool:
    """ A new distributor sends the report into the network: ask before saving """
    old = normalize_notify_cfg(notify_cfg)['status_report']['dist']
    new = clean_dist((form.get('report') or {}).get('dist', ''))
    return bool(new) and new != old


def sysop_call(bbs_cfg=None) -> str:
    """ the sysop call of the BBS settings (the page's config view: get_BBS_cfg()), '' without one """
    return sysop_of(bbs_cfg)


def _collect_pr_mail(pm: dict, pm_form: dict, lang: int, errors: list, sysop: str = ''):
    calls = split_calls(pm_form.get('call', ''))
    if any(len(c) > CALL_MAX_LEN or not valid_call(c) for c in calls):
        errors.append(('notify.targets.pr_mail.call', 'notify_err_call', (label('notify.targets.*.call', lang),)))
        return
    if len(calls) > CALLS_MAX:
        errors.append(('notify.targets.pr_mail.call', 'notify_err_calls_many',
                       (label('notify.targets.*.call', lang), CALLS_MAX)))
        return
    call = ', '.join(calls)
    if call or 'call' in pm:
        pm['call'] = call
    if pm.get('enabled') and not call and not sysop:
        errors.append(('notify.targets.pr_mail.call', 'notify_err_call_missing', ()))


def _touched(old: dict, name: str, tform: dict, tg_form: dict, token, pm_form=None) -> bool:
    """ Did the user set anything for a target the config does not have yet? """
    if name == 'telegram' and token is not KEEP and str(token or '').strip():
        return True
    if tform != _target_form(old, name):
        return True
    if name == 'telegram':
        return (str(tg_form.get('chat_ids', '')).strip() != ''
                or bool(tg_form.get('commands', True)) != TELEGRAM_DEFAULT['commands'])
    if name == 'pr_mail':
        return str((pm_form or {}).get('call', '')).strip() != ''
    return False


def has_changes(notify_cfg: dict, form: dict) -> bool:
    new, _errors = collect(notify_cfg, form)
    return new != normalize_notify_cfg(notify_cfg) or form != form_from_cfg(notify_cfg)


def needs_confirm(target: str, was_on: bool, now_on: bool) -> bool:
    """ Details for a target that leaves the station: ask before switching on (§5.2) """
    return target in EXTERNAL and now_on and not was_on


# ---------------------------------------------------------------------- test button / state
def test_button(status, changes: bool):
    """ (enabled, string key of the hint or '') - status: the core's notify.status or None (no hub) """
    if status is None:
        return False, 'notify_test_no_hub'
    if changes:
        return False, 'notify_test_save_first'
    return True, ''


def test_answer(ok: bool, result) -> tuple:
    """ (string key, args) of the hint after notify.test: queued, wait n s, or not running / failed """
    result = result if isinstance(result, dict) else {}
    if ok and result.get('ok'):
        return 'notify_test_sent', ()
    error = result.get('error', '')
    if error == 'wait':
        try:
            wait = max(1, int(result.get('wait_s', 0)))
        except (TypeError, ValueError):
            wait = 1
        return 'notify_test_wait', (wait,)
    if error == 'no_hub':
        return 'notify_test_no_hub', ()
    return 'notify_test_failed', ()


def target_states(status, notify_cfg: dict) -> list:
    """ [(target, state, string key, args)] for the state line; state for show_state (up/down/off/wait).
        status: hub.status() or None. Never contains the token. """
    cfg = normalize_notify_cfg(notify_cfg)
    ret = []
    for name in target_names(cfg):
        tcfg = cfg['targets'].get(name)
        if tcfg is None or not tcfg.get('enabled'):
            ret.append((name, 'off', 'notify_state_off', ()))
            continue
        if status is None:
            ret.append((name, 'wait', 'notify_state_unknown', ()))
            continue
        problem = (status.get('problems') or {}).get(name, '')
        if problem:
            key = PROBLEM_KEYS.get(problem)
            if key:
                ret.append((name, 'down', key, ()))
            else:
                ret.append((name, 'down', 'notify_prob_other', (safe_text(problem, 60),)))
            continue
        if not cfg['enabled']:
            ret.append((name, 'off', 'notify_state_master_off', ()))
            continue
        ret.append((name, 'up', 'notify_state_ready', ()))
    return ret


def counts(status):
    """ (string key, args) of the counter line of the hub (all targets together), None without hub """
    if status is None:
        return None
    return 'notify_state_counts', (int(status.get('sent', 0)), int(status.get('failed', 0)),
                                   int(status.get('queued', 0)))
