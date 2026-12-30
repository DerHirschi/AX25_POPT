"""
BBS settings, part "Housekeeping" (audit A7, doc/protokolle/bbs_housekeeping.md 3 and 7): Tk-free model like
attach_model.

The settings of bbs_hk_cfg the sysop sets: the main switch, the dry run, the lifetimes, LT: of the sender, the
archive, HOLDTIME, the return of a PN without a way and the special lifetimes (rules, one per line "<to|from|at|subject> <value> <days>").
form_from_cfg(pms_cfg) -> form (str/bool); collect(pms_cfg, form) -> (new_cfg, errors). The rules are
bbs_housekeeping.check_cfg - the same check as bbs.cfg_apply (bbs_cfg_check.check_all); a wrong value is reported,
never dropped or cut to its range. Since R83 (Luecken-Audit N1) the return limits and the portions are shown too.
"""
import copy

import bbs.bbs_housekeeping as hk           # pure (IMPORT_PURE)

AREA = 'bbs_hk_cfg'
BOOL_FIELDS = ('hk_on', 'hk_dry_run', 'hk_lifetime', 'hk_archive')
DAY_FIELDS = ('hk_pn_read_days', 'hk_pn_unread_days', 'hk_pn_fwd_days', 'hk_bl_days', 'hk_trash_days')
LT_FIELDS = ('hk_lifetime_max', 'hk_lifetime_min_pn')
RETURN_FIELDS = ('hk_return_lines', 'hk_return_per_day')        # Luecken-Audit N1: the return of a PN without a way
PORTION_FIELDS = ('hk_portion', 'hk_max_portions')             # N1: the portions of the nightly run
NUM_FIELDS = DAY_FIELDS + LT_FIELDS + ('hk_archive_keep', 'hk_hold_hours', 'hk_noroute_return_days') + \
    RETURN_FIELDS + PORTION_FIELDS
RULES = 'hk_rules'
FIELDS = BOOL_FIELDS + NUM_FIELDS + (RULES,)


def rules_text(rules) -> str:
    return '\n'.join(f"{r['match']} {r['value']} {r['days']}" for r in rules or ())


def rules_of(text: str) -> tuple:
    """ the lines of the rules box -> (rules, errors). A line: match, value (may hold blanks: a subject), days """
    rules, errors = [], []
    for line in str(text or '').splitlines():
        parts = line.split()
        if not parts:
            continue
        if len(parts) < 3:
            errors.append((f'{AREA}.{RULES}', 'bbs_err_choice', line.strip()[:60]))
            continue
        days = _number(parts[-1])
        rules.append({'match': parts[0].lower(), 'value': ' '.join(parts[1:-1]), 'days': days})
    return rules, errors


def form_from_cfg(pms_cfg: dict) -> dict:
    cfg = hk.merged((pms_cfg or {}).get(AREA))
    form = {key: bool(cfg[key]) for key in BOOL_FIELDS}
    form.update({key: str(cfg[key]) for key in NUM_FIELDS})
    form[RULES] = rules_text(cfg[RULES])
    return form


def _number(raw):
    text = str(raw if raw is not None else '').strip()
    try:
        return int(text)
    except ValueError:
        return text


def collect(pms_cfg: dict, form: dict) -> tuple:
    """ -> (new_cfg, errors); errors [(field, string_tab_key, value)], fields 'bbs_hk_cfg.<key>'. new_cfg is a deep
        copy; only bbs_hk_cfg changes """
    new = copy.deepcopy(pms_cfg or {})
    area = dict(new.get(AREA) or {}) if isinstance(new.get(AREA), dict) else {}
    for key in BOOL_FIELDS:
        if key in form:
            area[key] = bool(form[key])
    for key in NUM_FIELDS:
        if key in form:
            area[key] = _number(form[key])
    errors = []
    if RULES in form:
        area[RULES], errors = rules_of(form[RULES])
    new[AREA] = area
    seen = set()
    for field, key, value in hk.check_cfg(area):
        name = field.split('.')[0]
        if (name, key) in seen:             # one line per field: a box of ten bad rules is one error
            continue
        seen.add((name, key))
        errors.append((f'{AREA}.{field}', key, value))
    return new, errors


def part(cfg: dict) -> dict:
    """ the shown fields as stored, missing ones with their defaults ('no change' compares them; a wrong value
        counts as a change, so the window saves and shows its error) """
    area = (cfg or {}).get(AREA)
    area = area if isinstance(area, dict) else {}
    return {key: area.get(key, hk.HK_DEFAULTS[key]) for key in FIELDS}
