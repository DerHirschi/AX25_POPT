"""
Rules for the BBS settings (BS1, sketch SKIZZE_BBS_EINSTELLUNGEN_FACH §2): one source for GUI, CLI, Web and
wizard. No Tk; the rules are pure functions, prepare/apply_offline get the config object. Errors are (field, string_tab_key, value); the texts are in
cfg/string_tab_bbs.py (bbs_err_*). Warnings use the same form and never block saving.
"""
import copy

from bbs.bbs_fwd_pw import SF_PW_TYPES
from bbs.bbs_fwd_w0rli import FWD_MODES
from cfg.port_kind import port_kind
from fnc.ax25_fnc import validate_ax25Call

# last part of a hierarchical address: continent (the usual FBB/OpenBCM set, plus WW for world wide)
CONTINENTS = ('EU', 'NA', 'SA', 'AF', 'AS', 'OC', 'AN', 'NOAM', 'SOAM', 'EURO', 'ASIA', 'AUST', 'AFRI', 'ANTA', 'WW')
WORD_MAX = 6
VIA_MAX = 7
MINUTES = (1, 1440)
PORT_RANGES = dict(block_time=(0, 1440), send_limit=(0, 1024), conn_limit=(1, 10))
AXIP_PORT_TYPES = ('AXIP',)


DEAD_CONN_DEFAULT = 5          # min, t_o_dead_conn


def dead_conn_minutes(value) -> int:
    """ t_o_dead_conn in minutes as the session uses it: 0, below 0 or no number -> the default 5 min
        (KOORDINATION: a silent partner holding the link must never block a port for good); at least 1. """
    try:
        minutes = int(value)
    except (TypeError, ValueError):
        return DEAD_CONN_DEFAULT
    return minutes if minutes >= 1 else DEAD_CONN_DEFAULT


def _part_ok(part: str) -> bool:
    return 1 <= len(part) <= WORD_MAX and part.isascii() and part.isalnum()


def check_regio(text) -> tuple:
    """ -> (normalized, key): hierarchical address like '#HH.DEU.EU' (the own one, without the call).
        Empty is allowed (no regio). key '' = ok. """
    regio = str(text or '').strip().upper()
    if not regio:
        return '', ''
    parts = regio.split('.')
    if len(parts) < 2:
        return regio, 'bbs_err_regio_short'
    first = parts[0][1:] if parts[0].startswith('#') else parts[0]
    if not all(_part_ok(p) for p in [first] + parts[1:]):
        return regio, 'bbs_err_regio_part'
    if parts[-1] not in CONTINENTS:
        return regio, 'bbs_err_regio_continent'
    return regio, ''


def check_call(text, ssid=True) -> tuple:
    """ -> (normalized, key) with fnc.ax25_fnc.validate_ax25Call (no second checker). NOCALL is an error. """
    call = str(text or '').strip().upper()
    if not call or call == 'NOCALL':
        return call, 'bbs_err_call_missing'
    if not ssid and '-' in call:
        return call, 'bbs_err_call_ssid'
    if call.count('-') > 1:
        return call, 'bbs_err_call'
    try:
        ok = validate_ax25Call(call)
    except (ValueError, TypeError):
        ok = False
    return call, '' if ok else 'bbs_err_call'


def _split(text) -> list:
    if isinstance(text, (list, tuple)):
        text = ' '.join(str(x) for x in text)
    return [x for x in str(text or '').replace(',', ' ').replace(';', ' ').upper().split() if x]


def check_call_list(text) -> tuple:
    """ -> (calls, bad): base calls (SSID cut like before), order kept, doubles out; bad = entries that are no call """
    ret, bad = [], []
    for item in _split(text):
        call = item.split('-')[0]
        if check_call(call, ssid=False)[1]:
            bad.append(item)
        elif call not in ret:
            ret.append(call)
    return ret, bad


def check_word_list(text) -> tuple:
    """ -> (words, bad): distributors / topics, 1-6 of A-Z0-9, order kept, doubles out """
    ret, bad = [], []
    for item in _split(text):
        if not _part_ok(item):
            bad.append(item)
        elif item not in ret:
            ret.append(item)
    return ret, bad


def check_int(text, low: int, high: int) -> tuple:
    """ -> (value or None, key) """
    try:
        value = int(str(text).strip())
    except (TypeError, ValueError):
        return None, 'bbs_err_number'
    if not low <= value <= high:
        return value, 'bbs_err_range'
    return value, ''


def check_port_cfg(port_cfg: dict) -> list:
    """ errors of one forward port entry (block_time, send_limit, conn_limit) """
    errors = []
    for key, (low, high) in PORT_RANGES.items():
        value, err = check_int((port_cfg or {}).get(key, ''), low, high)
        if err:
            errors.append((key, err, (port_cfg or {}).get(key, '')))
    return errors


def check_partner(key: str, cfg: dict, ports: dict, own_calls=(), has_bbs_pw=None) -> tuple:
    """ -> (errors, warnings) of one forward partner. ports: {port_id: port type}; own_calls: base calls of this
        station (BBS call, station calls). The same ways as bbs_fwd_partner.why_not_partner, found while editing.
        has_bbs_pw(call) -> bool (UserDB has a BBS password; the password itself never comes here). """
    cfg = cfg or {}
    errors, warnings = [], []
    dest, err = check_call(cfg.get('dest_call', ''))
    if err:
        errors.append(('dest_call', err, dest))
    elif dest.split('-')[0] != str(key or '').upper():
        errors.append(('dest_call', 'bbs_err_partner_key', dest))
    if dest.split('-')[0] in {str(c).split('-')[0].upper() for c in own_calls if c}:
        errors.append(('dest_call', 'bbs_err_partner_own', dest))
    port_id = cfg.get('port_id')
    if port_id not in (ports or {}):
        errors.append(('port_id', 'bbs_err_port_unknown', port_id))
    elif str(ports[port_id]).upper() in AXIP_PORT_TYPES:
        addr = cfg.get('axip_add') or ('', 0)
        host = str(addr[0] if len(addr) > 0 else '').strip()
        a_port, perr = check_int(addr[1] if len(addr) > 1 else '', 1, 65535)
        if not host:
            errors.append(('axip_add', 'bbs_err_axip_host', host))
        if perr:
            errors.append(('axip_add', 'bbs_err_axip_port', a_port))
    vias = list(cfg.get('via_calls') or [])
    if len(vias) > VIA_MAX:
        errors.append(('via_calls', 'bbs_err_via_many', len(vias)))
    for via in vias:
        if check_call(via)[1]:
            errors.append(('via_calls', 'bbs_err_call', via))
    if str(cfg.get('fwd_mode', 'AUTO')).upper() not in FWD_MODES:
        errors.append(('fwd_mode', 'bbs_err_choice', cfg.get('fwd_mode')))
    if str(cfg.get('sf_pw_type', 'OFF')).upper() not in SF_PW_TYPES:
        errors.append(('sf_pw_type', 'bbs_err_choice', cfg.get('sf_pw_type')))
    elif str(cfg.get('sf_pw_type', 'OFF')).upper() != 'OFF' and has_bbs_pw is not None and not err \
            and not has_bbs_pw(dest.split('-')[0]):
        warnings.append(('sf_pw_type', 'bbs_warn_sf_pw_missing', dest.split('-')[0]))
    for field in ('t_o_dead_conn', 't_o_next_conn'):
        value, err = check_int(cfg.get(field, 5), *MINUTES)
        if err:
            errors.append((field, err, cfg.get(field)))
    return errors, warnings


def check_general(pms_cfg: dict) -> tuple:
    """ -> (errors, warnings) of the general BBS fields (BBS call, sysop, regio, lists) """
    pms = pms_cfg or {}
    errors, warnings = [], []
    user, err = check_call(pms.get('user', ''))
    if err:
        errors.append(('user', err, user))
    sysop = str(pms.get('sysop', '') or '').strip().upper()
    if sysop:
        if check_call(sysop)[1]:
            errors.append(('sysop', 'bbs_err_call', sysop))
        elif not err and sysop.split('-')[0] == user.split('-')[0]:
            warnings.append(('sysop', 'bbs_warn_sysop_is_box', sysop))
    regio, rerr = check_regio(pms.get('regio', ''))
    if rerr:
        errors.append(('regio', rerr, regio))
    for field, fnc in (('local_dist', check_word_list), ('local_theme', check_word_list),
                       ('web_bl_dist', check_word_list),
                       ('block_bbs', check_call_list), ('block_call', check_call_list)):
        _items, bad = fnc(pms.get(field, []))
        for item in bad:
            errors.append((field, 'bbs_err_list_entry', item))
    if pms.get('pn_auto_path', 1) not in (0, 1, 2):
        warnings.append(('pn_auto_path', 'bbs_warn_unknown_value', pms.get('pn_auto_path')))
    return errors, warnings


# ---------------------------------------------------------------------- routing of a partner (BS4)
def check_h_list(text) -> tuple:
    """ -> (entries, bad): H-routing parts like '#HH', 'BAY', '#SAW.SAA', 'DEU'; the regio rules for each part,
        without the continent at the end (TESTMATRIX 4.2). Order kept, doubles out. """
    ret, bad = [], []
    for item in _split(text):
        parts = item.split('.')
        first = parts[0][1:] if parts[0].startswith('#') else parts[0]
        if not all(_part_ok(p) for p in [first] + parts[1:]):
            bad.append(item)
        elif item not in ret:
            ret.append(item)
    return ret, bad


# field -> checker; 'not' lists block, the others allow ('empty = all')
ROUTING_LISTS = {
    'pn_fwd_bbs_out': check_call_list, 'pn_fwd_not_bbs_out': check_call_list,
    'pn_fwd_h_out': check_h_list, 'pn_fwd_not_h_out': check_h_list,
    'pn_fwd_call_out': check_call_list, 'pn_fwd_not_call_out': check_call_list,
    'bl_dist_out': check_word_list, 'bl_dist_not_out': check_word_list,
    'bl_top_out': check_word_list, 'bl_top_not_out': check_word_list,
}
ROUTING_PAIRS = (('pn_fwd_bbs_out', 'pn_fwd_not_bbs_out'), ('pn_fwd_h_out', 'pn_fwd_not_h_out'),
                 ('pn_fwd_call_out', 'pn_fwd_not_call_out'), ('bl_dist_out', 'bl_dist_not_out'),
                 ('bl_top_out', 'bl_top_not_out'))


def check_routing(entry: dict) -> tuple:
    """ -> (errors, warnings) [(field, key, value)] of one partner's routing lists. Warning: an entry both allowed
        and blocked (the forward lets 'blocked' win, TESTMATRIX 4.3). """
    errors, warnings = [], []
    for field, fnc in ROUTING_LISTS.items():
        for item in fnc((entry or {}).get(field, []))[1]:
            errors.append((field, 'bbs_err_list_entry', item))
    for allow, block in ROUTING_PAIRS:
        blocked = set(ROUTING_LISTS[block]((entry or {}).get(block, []))[0])
        for item in ROUTING_LISTS[allow]((entry or {}).get(allow, []))[0]:
            if item in blocked:
                warnings.append((allow, 'bbs_warn_route_both', item))
    return errors, warnings


# ---------------------------------------------------------------------- whole config (BS1b)
RUNTIME_PARTNER_FIELDS = ('l4_hint_sent',)     # set by the BBS while it runs: a settings copy never resets them


def check_all(cfg: dict, ports: dict, own_calls=()) -> tuple:
    """ -> (errors, warnings) of a whole BBS config. Partner fields as '<call>.<field>',
        port fields as '<port_id>.<field>'. ports: {port_id: port type}. """
    cfg = cfg or {}
    errors, warnings = check_general(cfg)
    own = [cfg.get('user', '')] + list(own_calls or ())
    for call, pcfg in (cfg.get('fwd_bbs_cfg') or {}).items():
        p_err, p_warn = check_partner(call, pcfg, ports, own)
        errors += [(f'{call}.{f}', k, v) for f, k, v in p_err]
        warnings += [(f'{call}.{f}', k, v) for f, k, v in p_warn]
    for pid, pcfg in (cfg.get('fwd_port_cfg') or {}).items():
        errors += [(f'{pid}.{f}', k, v) for f, k, v in check_port_cfg(pcfg)]
    return errors, warnings


def merge_runtime(new_cfg: dict, live_cfg: dict) -> dict:
    """ Copy of new_cfg with the flags the running BBS set meanwhile (l4_hint_sent), and without the old
        'NOCALL' placeholder partner of the settings window. """
    new = copy.deepcopy(new_cfg or {})
    partners = new.get('fwd_bbs_cfg') or {}
    partners.pop('NOCALL', None)
    live = (live_cfg or {}).get('fwd_bbs_cfg') or {}
    for call, pcfg in partners.items():
        if not isinstance(pcfg, dict):
            continue
        for field in RUNTIME_PARTNER_FIELDS:
            if (live.get(call) or {}).get(field):
                pcfg[field] = live[call][field]
    return new


def port_types(popt_cfg) -> dict:
    return {pid: str((pcfg or {}).get('parm_PortTyp', '')) for pid, pcfg in popt_cfg.get_port_CFGs().items()}


def port_kinds(popt_cfg) -> dict:
    """ {port_id: 'radio'|'ip'} (cfg.port_kind, incl. the 'is radio' switch) for the factory values of a port """
    return {pid: port_kind(pcfg) for pid, pcfg in popt_cfg.get_port_CFGs().items()}


def prepare(cfg: dict, popt_cfg) -> tuple:
    """ -> (ok, errors, warnings, new_cfg): check against the ports and calls of popt_cfg, merge runtime flags """
    new = merge_runtime(cfg, popt_cfg.get_BBS_cfg())
    errors, warnings = check_all(new, port_types(popt_cfg), popt_cfg.get_stat_CFG_keys())
    return not errors, errors, warnings, new


def apply_offline(cfg: dict, popt_cfg=None) -> tuple:
    """ No running BBS (DB init failed): check and save only, takes effect after a restart.
        -> (ok, errors, pending=False) like BBS.apply_cfg """
    if popt_cfg is None:
        from cfg.popt_config import POPT_CFG as popt_cfg
    ok, errors, _warnings, new = prepare(cfg, popt_cfg)
    if not ok:
        return False, errors, False
    popt_cfg.set_BBS_cfg(new)
    popt_cfg.request_save()
    return True, [], False
