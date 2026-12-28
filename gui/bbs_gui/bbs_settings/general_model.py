"""
BBS settings, tab "General" (BS1): Tk-free model like gui/settings/web_model.py.

form_from_cfg(pms_cfg) -> form (str/bool only); collect(pms_cfg, form) -> (new_cfg, errors). The rules are in
bbs/bbs_cfg_check.py; here only the display (pn_auto_path 0/1/2 <-> choice). collect copies the config and
changes only the fields of this tab: unknown keys and fields of other tabs stay as they are, and a wrong value
is reported instead of dropping the whole tab (bug F7 of the old tab).
"""
import copy

import bbs.bbs_cfg_check as chk             # pure (IMPORT_PURE, R62)

PN_AUTO_PATH = (0, 1, 2)                    # off / most current / best (fewest hops)
LIST_FIELDS = ('local_dist', 'local_theme', 'block_bbs', 'block_call', 'web_bl_dist', 'fwdneg_block')
# Lücken-Audit R42 B1/A12, A16, A18: FWDNEG switches and the guest SP had no setter (import only)
BOOL_FIELDS = ('enable_fwd', 'auto_conn', 'single_auto_conn', 'bin_mode',
               'fwdneg_accept', 'fwdneg_send_path', 'guest_sp_sysop')
# udb_get_enabled: PRIO 122 S1, set in the user DB sync window; a runtime field of bbs_cfg_check (kept on save)
BOOL_DEFAULTS = dict(fwdneg_send_path=True)         # default of a key an old config does not have (default_config)
TEXT_FIELDS = ('user', 'sysop', 'regio', 'sysop_msg_to')      # PRIO 54: copy of the sysop notes
BALANCE_HOURS = (1, 168)                    # fwd_balance_fail_h (58d stage 2), default 6
FIELDS = TEXT_FIELDS + BOOL_FIELDS + LIST_FIELDS + ('pn_auto_path', 'fwd_balance_fail_h')
_LIST_CHECK = dict(local_dist=chk.check_word_list, local_theme=chk.check_word_list, web_bl_dist=chk.check_word_list,
                   block_bbs=chk.check_call_list, block_call=chk.check_call_list, fwdneg_block=chk.check_call_list)


def form_from_cfg(pms_cfg: dict) -> dict:
    pms = pms_cfg or {}
    form = {k: str(pms.get(k, '') or '') for k in TEXT_FIELDS}
    form.update({k: bool(pms.get(k, BOOL_DEFAULTS.get(k, False))) for k in BOOL_FIELDS})
    form.update({k: ' '.join(str(x) for x in (pms.get(k) or [])) for k in LIST_FIELDS})
    form['pn_auto_path'] = str(pms.get('pn_auto_path', 1))
    form['fwd_balance_fail_h'] = str(pms.get('fwd_balance_fail_h', 6))
    return form


def collect(pms_cfg: dict, form: dict) -> tuple:
    """ -> (new_cfg, errors); errors [(field, string_tab_key, value)]. new_cfg is a deep copy. """
    new = copy.deepcopy(pms_cfg or {})
    errors = []
    user, err = chk.check_call(form.get('user', ''))
    new['user'] = user
    if err:
        errors.append(('user', err, user))
    sysop = str(form.get('sysop', '') or '').strip().upper()
    new['sysop'] = sysop
    if sysop and chk.check_call(sysop)[1]:
        errors.append(('sysop', 'bbs_err_call', sysop))
    regio, err = chk.check_regio(form.get('regio', ''))
    new['regio'] = regio
    if err:
        errors.append(('regio', err, regio))
    if 'sysop_msg_to' in form:
        copy_to, err = chk.check_sysop_msg_to(form['sysop_msg_to'])
        if copy_to or 'sysop_msg_to' in new:      # an old config without the key stays without it while empty
            new['sysop_msg_to'] = copy_to
        if err:
            errors.append(('sysop_msg_to', err, copy_to))
    for key in BOOL_FIELDS:
        if key in form:
            new[key] = bool(form[key])
    for key in LIST_FIELDS:
        if key not in form:
            continue
        items, bad = _LIST_CHECK[key](form[key])
        if key not in new and not items and not bad:
            continue                # a list the config does not have yet (web_bl_dist before its default) stays out
        new[key] = items
        errors.extend((key, 'bbs_err_list_entry', item) for item in bad)
    raw = str(form.get('pn_auto_path', new.get('pn_auto_path', 1))).strip()
    try:
        value = int(raw)
    except ValueError:
        value = None
    if value in PN_AUTO_PATH:
        new['pn_auto_path'] = value
    elif value is None:
        errors.append(('pn_auto_path', 'bbs_err_number', raw))
    # an unknown number (from a newer version) stays until the sysop changes it: only a warning (see warnings)
    if 'fwd_balance_fail_h' in form:
        hours, err = chk.check_int(form['fwd_balance_fail_h'], *BALANCE_HOURS)
        if err:
            errors.append(('fwd_balance_fail_h', err, str(form['fwd_balance_fail_h']).strip()))
        else:
            new['fwd_balance_fail_h'] = hours
    return new, errors


def warnings(pms_cfg: dict) -> list:
    """ Hints that do not block saving (sysop = box call, unknown pn_auto_path). """
    return chk.check_general(pms_cfg)[1]
