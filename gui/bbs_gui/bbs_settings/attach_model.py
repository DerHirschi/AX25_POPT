"""
BBS settings, tab "Files (7PLUS)" (R69, KOORDINATION>BBS-168): Tk-free model like general_model.

The sysop's switches and limits of 7PLUS files (bbs/bbs_attach.py, doc/protokolle/bbs_forward.md 3.9): bulletins
with files (attach_bl, off from the factory) with their size, parts and day limit, the KB of PN files per sender
and day (attach_pn_day_kb, R71 BBS-170), and unpacking received ZIP
files (attach_unzip, off). form_from_cfg(pms_cfg) -> form (str/bool); collect(pms_cfg, form) -> (new_cfg, errors).
The rules are bbs_cfg_check.check_attach - the same check as bbs.cfg_apply; a wrong value is reported, never
dropped or cut to its range silently.
"""
import copy

import bbs.bbs_cfg_check as chk             # pure (IMPORT_PURE, R62)

BOOL_FIELDS = chk.ATTACH_BOOLS              # attach_bl, attach_unzip: missing = off
BL_FIELDS = tuple(chk.ATTACH_BL_LIMITS)     # attach_bl_max_kb, attach_bl_max_parts, attach_bl_day_max
PN_FIELDS = tuple(chk.ATTACH_PN_LIMITS)     # attach_pn_day_kb (R71, KOORDINATION>BBS-170)
NUM_FIELDS = BL_FIELDS + PN_FIELDS
FIELDS = BOOL_FIELDS + NUM_FIELDS


def form_from_cfg(pms_cfg: dict) -> dict:
    pms = pms_cfg or {}
    form = {key: pms.get(key) is True for key in BOOL_FIELDS}
    for key, (default, _low, _high) in chk.ATTACH_LIMITS.items():
        value = pms.get(key, default)
        form[key] = str(default if isinstance(value, bool) else value)
    return form


def _number(raw):
    text = str(raw if raw is not None else '').strip()
    try:
        return int(text)
    except ValueError:
        return text


def collect(pms_cfg: dict, form: dict) -> tuple:
    """ -> (new_cfg, errors); errors [(field, string_tab_key, value)]. new_cfg is a deep copy; only the fields
        of this tab change """
    new = copy.deepcopy(pms_cfg or {})
    for key in BOOL_FIELDS:
        if key in form:
            new[key] = bool(form[key])
    for key in NUM_FIELDS:
        if key in form:
            new[key] = _number(form[key])
    errors = chk.check_attach({key: new[key] for key in FIELDS if key in new})
    return new, errors


def part(cfg: dict) -> dict:
    """ the fields of this tab ('no change' compares them) """
    return {key: (cfg or {}).get(key) for key in FIELDS}
