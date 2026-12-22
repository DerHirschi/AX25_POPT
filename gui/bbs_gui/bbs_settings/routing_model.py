"""
BBS settings, tab "Routing" (BS4): Tk-free model of the routing lists and switches of one forward partner
(pms_cfg['fwd_bbs_cfg'][CALL]). The rules are in bbs/bbs_cfg_check.py (check_routing); here only the form.

- routing_calls(pms_cfg)            -> partners to choose from (same list as partner_model.partner_calls)
- form_from_cfg(pms_cfg, call)      -> form: lists as text (one entry per line), switches as bool
- collect(pms_cfg, call, form)      -> (new_cfg, errors): normalized (upper case, doubles out, order kept), only the
                                       fields of the form change; errors [(f'{CALL}.{field}', string_tab_key, value)]
- warnings(pms_cfg, call)           -> warnings that don't block saving ('bbs_warn_route_both')
- field_states(form)                -> {field: bool enabled}: PN lists greyed while pn_fwd is off, BL lists while
                                       bl_fwd is off
- LIST_HINT                         -> {field: string_tab_key} of the line under each list ('empty = ...')

Switching between partners with unsaved input (TESTMATRIX 4.4) is the window's part: keep one form per call and
collect each changed call in turn. pn_fwd_alter_path stays in the partner tab (BS3).
"""
import copy

from bbs import bbs_cfg_check as chk

PN_LISTS = ('pn_fwd_bbs_out', 'pn_fwd_not_bbs_out', 'pn_fwd_h_out', 'pn_fwd_not_h_out',
            'pn_fwd_call_out', 'pn_fwd_not_call_out')
BL_LISTS = ('bl_dist_out', 'bl_dist_not_out', 'bl_top_out', 'bl_top_not_out')
LIST_FIELDS = PN_LISTS + BL_LISTS
BOOL_FIELDS = ('pn_fwd', 'bl_fwd', 'pn_prio', 'pn_fwd_auto_path', 'fwd_balance_pn')
FIELDS = LIST_FIELDS + BOOL_FIELDS
_BOOL_DEFAULT = {'pn_fwd': True, 'bl_fwd': True, 'pn_prio': True, 'pn_fwd_auto_path': False, 'fwd_balance_pn': False}
LIST_HINT = {f: ('bbs_hint_route_block' if '_not_' in f else 'bbs_hint_route_all') for f in LIST_FIELDS}


PLACEHOLDER = 'NOCALL'           # as partner_model (no import: the models stay loadable without the gui package)


def _partners(pms_cfg: dict) -> dict:
    return (pms_cfg or {}).get('fwd_bbs_cfg') or {}


def routing_calls(pms_cfg: dict) -> list:
    return sorted(c for c, p in _partners(pms_cfg).items() if c != PLACEHOLDER and isinstance(p, dict))


def _key(call) -> str:
    return str(call or '').strip().upper().split('-')[0]


def form_from_cfg(pms_cfg: dict, call: str) -> dict:
    entry = (_partners(pms_cfg).get(_key(call)) or {})
    form = {f: '\n'.join(str(x) for x in (entry.get(f) or [])) for f in LIST_FIELDS}
    form.update({f: bool(entry.get(f, _BOOL_DEFAULT[f])) for f in BOOL_FIELDS})
    return form


def collect(pms_cfg: dict, call: str, form: dict) -> tuple:
    """ -> (new_cfg, errors). A list with a bad entry keeps its old value; the other fields are taken. """
    key = _key(call)
    new = copy.deepcopy(pms_cfg or {})
    partners = new.setdefault('fwd_bbs_cfg', {})
    if key not in partners or not isinstance(partners[key], dict):
        return new, [(f'{key}.dest_call', 'bbs_err_partner_unknown', key)]
    entry = partners[key]
    errors = []
    for field in LIST_FIELDS:
        if field not in (form or {}):
            continue
        items, bad = chk.ROUTING_LISTS[field](form[field])
        if bad:
            errors += [(f'{key}.{field}', 'bbs_err_list_entry', item) for item in bad]
        else:
            entry[field] = items
    for field in BOOL_FIELDS:
        if field in (form or {}):
            entry[field] = bool(form[field])
    return new, errors


def warnings(pms_cfg: dict, call: str) -> list:
    key = _key(call)
    entry = _partners(pms_cfg).get(key) or {}
    return [(f'{key}.{field}', err, value) for field, err, value in chk.check_routing(entry)[1]]


def field_states(form: dict) -> dict:
    form = form or {}
    pn, bl = bool(form.get('pn_fwd', True)), bool(form.get('bl_fwd', True))
    states = {f: True for f in FIELDS}
    states.update({f: pn for f in PN_LISTS})
    states.update({f: bl for f in BL_LISTS})
    states['pn_prio'] = pn
    states['pn_fwd_auto_path'] = pn
    states['fwd_balance_pn'] = pn
    return states
