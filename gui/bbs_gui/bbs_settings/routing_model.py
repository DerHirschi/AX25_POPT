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
- time windows (Block A, bbs/bbs_fwd_window.py): WINDOW_FIELDS conn_window / pn_window / bl_window, each
  {'window_from': 'HH:MM', 'window_to': 'HH:MM', 'window_days': [0..6]}, empty from/to and no days = always.
  windows_from_cfg(pms_cfg, call) reads them (not in form_from_cfg: a window without the fields compares equal);
  check_window(win) -> (normalized, error key); collect takes form[key] if the form has it; window_text(win)
  -> '22:00-06:00 MO,FR' or '' (always). The state for display: BBS.get_partner_states()[call]['window']
  ({key: None open / epoch of the next opening}) and ['window_wait'] (epoch since mails wait, or None).
- fwd_bl_group (TEXT_FIELDS)        -> bulletin group name of the partner (PRIO 58d), '' = none, read with
                                       bl_group_from_cfg; collect takes it if the form has it, a bad name is the
                                       error 'bbs_err_bl_group' and keeps the old value
- bl_groups(pms_cfg)                -> overview of the groups for the confirm dialog (bbs_bl_group.overview)
- confirm_bl_groups(pms_cfg, names) -> (new_cfg): fwd_bl_groups_ok set to the names the sysop ticked

Switching between partners with unsaved input (TESTMATRIX 4.4) is the window's part: keep one form per call and
collect each changed call in turn. pn_fwd_alter_path stays in the partner tab (BS3).
"""
import copy

import bbs.bbs_bl_group as bl_group       # pure (IMPORT_PURE, R62)
import bbs.bbs_cfg_check as chk             # pure (IMPORT_PURE, R62)
import bbs.bbs_fwd_window as fwd_window   # pure (IMPORT_PURE, R62)
import bbs.bbs_cfg_compat as compat         # pure (IMPORT_PURE, R79 K1)

PN_LISTS = ('pn_fwd_bbs_out', 'pn_fwd_not_bbs_out', 'pn_fwd_h_out', 'pn_fwd_not_h_out',
            'pn_fwd_call_out', 'pn_fwd_not_call_out')
BL_LISTS = ('bl_dist_out', 'bl_dist_not_out', 'bl_top_out', 'bl_top_not_out')
LIST_FIELDS = PN_LISTS + BL_LISTS
BOOL_FIELDS = ('pn_fwd', 'bl_fwd', 'pn_prio', 'pn_fwd_auto_path', 'fwd_balance_pn')
K1_FIELDS = ('pn_back_route',)     # K1 keys (bbs_forward.md 3.23): not in getNew_BBS_FWD_cfg, read by new_key
TEXT_FIELDS = ('fwd_bl_group',)
WINDOW_FIELDS = fwd_window.KEYS
FIELDS = LIST_FIELDS + BOOL_FIELDS + TEXT_FIELDS + WINDOW_FIELDS
_BOOL_DEFAULT = {'pn_fwd': True, 'bl_fwd': True, 'pn_prio': True, 'pn_fwd_auto_path': False, 'fwd_balance_pn': False}
# KOORDINATION>BBS-267 1: what an empty list does in the lookup (bbs_main._pn_lookup / _bl_lookup): a block list
# blocks nothing; a PN forward list is no rule (an empty H list: no mail by the hierarchy - direct, the back route
# and AutoPath still go); a BL forward list means all only while no partner has a distributor or topic (the
# condition in the tooltip LIST_TIP: the hint stays one line, fit). The window shows one hint per column.
LIST_HINT = dict({f: 'bbs_hint_route_block' for f in LIST_FIELDS if '_not_' in f},
                 pn_fwd_bbs_out='bbs_hint_route_none', pn_fwd_call_out='bbs_hint_route_none',
                 pn_fwd_h_out='bbs_hint_route_none', bl_dist_out='bbs_hint_route_bl_all',
                 bl_top_out='bbs_hint_route_bl_all')
LIST_TIP = {'bbs_hint_route_bl_all': 'bbs_tip_route_bl_all'}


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
    form.update({f: compat.new_key(entry, f) is True for f in K1_FIELDS})       # K1: a kept partner shows off
    return form


def bl_group_from_cfg(pms_cfg: dict, call: str) -> str:
    """ PRIO 58d: the group field of the form. Not in form_from_cfg, so a window without the field keeps comparing
        equal; a window with it adds form['fwd_bl_group'] = bl_group_from_cfg(...) itself. """
    return str((_partners(pms_cfg).get(_key(call)) or {}).get('fwd_bl_group', '') or '')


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
    for field in K1_FIELDS:             # written only when changed: a kept partner saved as it is stays as it is
        if field in (form or {}) and bool(form[field]) != (compat.new_key(entry, field) is True):
            entry[field] = bool(form[field])
    for field in WINDOW_FIELDS:
        if field in (form or {}):
            win, err = fwd_window.norm(form[field])
            if err:
                errors.append((f'{key}.{field}', err, window_text(form[field]) or str(form[field])))
            else:
                entry[field] = win
    if 'fwd_bl_group' in (form or {}):
        raw = str(form['fwd_bl_group'] or '').strip()
        name = bl_group.norm_name(raw)
        if raw and not name:
            errors.append((f'{key}.fwd_bl_group', 'bbs_err_bl_group', raw))
        else:
            entry['fwd_bl_group'] = name
    return new, errors


def bl_groups(pms_cfg: dict) -> list:
    return bl_group.overview(pms_cfg)


def confirm_bl_groups(pms_cfg: dict, names) -> dict:
    new = copy.deepcopy(pms_cfg or {})
    new[bl_group.GROUPS_OK_KEY] = bl_group.confirm(pms_cfg, names)
    return new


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
    states['pn_back_route'] = pn
    states['fwd_bl_group'] = bl
    states['conn_window'] = True
    states['pn_window'] = pn
    states['bl_window'] = bl
    return states


def window_wait_state(state: dict, now: float) -> tuple:
    """ -> (kind, string key, next opening epoch or None) for the state line of the window box, ('', '', None) if no
        mail waits. state: one entry of BBS.get_partner_states(). U10 (Lücken-Audit R42): a wait of more than
        OLD_WARN_H was only an English line in the BBS log; now it shows here as 'bbs_window_old' (kind 'down'). """
    state = state if isinstance(state, dict) else {}
    since = state.get('window_wait')
    if not isinstance(since, (int, float)) or isinstance(since, bool) or not since:
        return '', '', None
    wins = state.get('window') if isinstance(state.get('window'), dict) else {}
    nxt = [t for t in wins.values() if isinstance(t, (int, float)) and not isinstance(t, bool) and t]
    if now - since >= fwd_window.OLD_WARN_H * 3600:
        return 'down', 'bbs_window_old', min(nxt) if nxt else None
    return 'wait', 'bbs_window_wait', min(nxt) if nxt else None


def windows_from_cfg(pms_cfg: dict, call: str) -> dict:
    """ Block A: {conn_window/pn_window/bl_window: normalized window} of one partner, missing = always """
    return fwd_window.partner_windows(_partners(pms_cfg).get(_key(call)) or {})


def check_window(win) -> tuple:
    return fwd_window.norm(win)


def window_text(win) -> str:
    try:
        return fwd_window.text(win)
    except (TypeError, AttributeError):
        return ''
