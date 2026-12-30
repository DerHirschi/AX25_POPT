"""
Rules for the BBS settings (BS1, sketch SKIZZE_BBS_EINSTELLUNGEN_FACH §2): one source for GUI, CLI, Web and
wizard. No Tk; the rules are pure functions, prepare/apply_offline get the config object. Errors are (field, string_tab_key, value); the texts are in
cfg/string_tab_bbs.py (bbs_err_*). Warnings use the same form and never block saving.
"""
import copy

from bbs.bbs_constant import FWD_MODES, SF_PW_TYPES     # R62: constants only, the module stays pure (S2)
from cfg.port_kind import port_kind
from fnc.ax25_fnc import validate_ax25Call

# last part of a hierarchical address: continent (the usual FBB/OpenBCM set, plus WW for world wide)
CONTINENTS = ('EU', 'NA', 'SA', 'AF', 'AS', 'OC', 'AN', 'NOAM', 'SOAM', 'EURO', 'ASIA', 'AUST', 'AFRI', 'ANTA', 'WW')
WORD_MAX = 6
VIA_MAX = 7
MINUTES = (1, 1440)
PORT_RANGES = dict(block_time=(0, 1440), send_limit=(0, 1024), conn_limit=(1, 10))
AXIP_PORT_TYPES = ('AXIP',)


DEAD_CONN_DEFAULT = 5          # min, t_o_dead_conn when the value is 0 / no number (a saved entry keeps its value)
DEAD_CONN_NEW = 30             # min, t_o_dead_conn of a new partner (KOORDINATION>BBS-244, audit C9 / N3/D4)
# C9: the dead-connection timeout per state group of the forward session (t_o_state); a group not set (or 0)
# uses t_o_dead_conn
STATE_TIMEOUT_KEYS = ('login', 'wait', 'rx', 'tx')
STATE_GROUP = {20: 'login', 30: 'login',                                  # until the SID / the W0RLI prompt
               1: 'wait', 3: 'wait', 5: 'wait', 11: 'wait', 31: 'wait', 33: 'wait',   # prompt, proposals, FS, FQ
               4: 'rx', 34: 'rx',                                         # receiving a mail
               2: 'tx'}                                                   # sending proposals and mails
SCRIPT_STEP_DEFAULT = 5        # min, t_o_script: wait of one connect script step (KOORDINATION>BBS-84)
SCRIPT_STEP_RANGE = (1, 60)


def dead_conn_minutes(value) -> int:
    """ t_o_dead_conn in minutes as the session uses it: 0, below 0 or no number -> the default 5 min
        (KOORDINATION: a silent partner holding the link must never block a port for good); at least 1. """
    try:
        minutes = int(value)
    except (TypeError, ValueError):
        return DEAD_CONN_DEFAULT
    return minutes if minutes >= 1 else DEAD_CONN_DEFAULT


def state_timeout_minutes(cfg, state) -> int:
    """ C9: minutes of the dead-connection timeout in this session state: the state group's value of t_o_state
        (1..1440) if set, else t_o_dead_conn as dead_conn_minutes reads it. A bad group value never blocks. """
    cfg = cfg if isinstance(cfg, dict) else {}
    base = dead_conn_minutes(cfg.get('t_o_dead_conn', DEAD_CONN_DEFAULT))
    per_state = cfg.get('t_o_state')
    group = STATE_GROUP.get(state)
    if not group or not isinstance(per_state, dict):
        return base
    try:
        minutes = int(per_state.get(group) or 0)
    except (TypeError, ValueError):
        return base
    return minutes if MINUTES[0] <= minutes <= MINUTES[1] else base


def check_state_timeouts(value) -> list:
    """ C9: t_o_state - a dict of the STATE_TIMEOUT_KEYS, each 0 (= t_o_dead_conn) or 1..1440 minutes """
    if value in (None, ''):
        return []
    if not isinstance(value, dict):
        return [('t_o_state', 'bbs_err_choice', value)]
    errors = []
    for key, minutes in value.items():
        if key not in STATE_TIMEOUT_KEYS:
            errors.append(('t_o_state', 'bbs_err_choice', key))
            continue
        number, err = check_int(minutes, 0, MINUTES[1])
        if err:
            errors.append((f't_o_state.{key}', err, minutes))
    return errors


def script_step_minutes(value) -> int:
    """ t_o_script in minutes as the connect script uses it: missing, 0 or no number -> 5 min, at most 60
        (KOORDINATION>BBS-84: a step no longer waits the t_o_dead_conn minutes, live 28 min) """
    try:
        minutes = int(value)
    except (TypeError, ValueError):
        return SCRIPT_STEP_DEFAULT
    if minutes < SCRIPT_STEP_RANGE[0]:
        return SCRIPT_STEP_DEFAULT
    return min(minutes, SCRIPT_STEP_RANGE[1])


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


LOOPBACK_NAMES = ('localhost', 'ip6-localhost', 'ip6-loopback', 'localhost.localdomain')
# 'any address' (listening on all): sent to, it is this computer too (H48-GUI-3)
UNSPECIFIED = ('0.0.0.0', '::', '0:0:0:0:0:0:0:0')


def is_loopback(host) -> bool:
    """ 127.0.0.0/8, ::1, the unspecified address or a loopback name: this computer """
    host = str(host or '').strip().lower().strip('[]')
    return host.startswith('127.') or host in ('::1', '0:0:0:0:0:0:0:1') or host in LOOPBACK_NAMES \
        or host in UNSPECIFIED


def own_axip_ports(popt_cfg) -> set:
    """ UDP ports of this instance's own AXIP ports (parm_PortParm[1]) """
    ret = set()
    for pcfg in (popt_cfg.get_port_CFGs() or {}).values():
        if str((pcfg or {}).get('parm_PortTyp', '')).upper() not in AXIP_PORT_TYPES:
            continue
        try:
            ret.add(int(tuple((pcfg or {}).get('parm_PortParm') or ('', 0))[1]))
        except (TypeError, ValueError, IndexError):
            continue
    return ret


def self_loop_warnings(cfg: dict, own_calls=(), own_ports=None) -> list:
    """ R48 (KOORDINATION>BBS-74): a partner entry that points at this very instance - a via call that is one of
        our own calls, or an AXIP address on this computer. Left over from the time node and box ran as two
        instances; now the forward runs into our own digi and loops. Warnings, nothing is changed.
        -> [(field, string_tab_key, value)] """
    cfg = cfg or {}
    own_exact = {str(c).strip().upper() for c in own_calls if c}
    own_exact |= {c[:-2] for c in own_exact if c.endswith('-0')}
    own_base = {c.split('-')[0] for c in own_exact}
    out = []
    for via in list(cfg.get('via_calls') or []):
        via = str(via or '').strip().upper()
        if via and (via in own_exact or via.split('-')[0] in own_base):
            out.append(('via_calls', 'bbs_warn_via_own', via))
    addr = tuple(cfg.get('axip_add') or ('', 0)) + ('', 0)
    host = str(addr[0] or '').strip()
    if host and is_loopback(host):
        try:
            a_port = int(addr[1])
        except (TypeError, ValueError):
            a_port = 0
        if own_ports is not None and a_port in own_ports:
            out.append(('axip_add', 'bbs_warn_axip_self', f'{host}:{a_port}'))
        else:
            out.append(('axip_add', 'bbs_warn_axip_loopback', f'{host}:{a_port}'))
    return out


def check_partner(key: str, cfg: dict, ports: dict, own_calls=(), has_bbs_pw=None, own_ports=None) -> tuple:
    """ -> (errors, warnings) of one forward partner. ports: {port_id: port type}; own_calls: base calls of this
        station (BBS call, station calls). The same ways as bbs_fwd_partner.why_not_partner, found while editing.
        has_bbs_pw(call) -> bool (UserDB has a BBS password; the password itself never comes here).
        own_ports: UDP ports of our own AXIP ports (own_axip_ports) for the loop warning (R48). """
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
    elif str(ports[port_id]).upper() in AXIP_PORT_TYPES and not cfg.get('fwd_via_node', False):
        # over the own node (fwd_via_node): the node connects the partner, the box needs no address (R48)
        addr = cfg.get('axip_add') or ('', 0)
        host = str(addr[0] if len(addr) > 0 else '').strip()
        a_port, perr = check_int(addr[1] if len(addr) > 1 else '', 1, 65535)
        # BBS-75 (user): without an outgoing connect (noConnect) the address is optional - often unknown or
        # dynamic. One that is given must still be whole.
        optional = bool(cfg.get('noConnect', False)) and not host
        if not host and not optional:
            errors.append(('axip_add', 'bbs_err_axip_host', host))
        if perr and not optional:
            errors.append(('axip_add', 'bbs_err_axip_port', a_port))
    vias = list(cfg.get('via_calls') or [])
    if len(vias) > VIA_MAX:
        errors.append(('via_calls', 'bbs_err_via_many', len(vias)))
    for via in vias:
        if check_call(via)[1]:
            errors.append(('via_calls', 'bbs_err_call', via))
    if cfg.get('conn_script') and not vias and not cfg.get('fwd_via_node', False):
        # the first connect of a script goes to the first via call (AutoConnTask); without one the task never
        # runs (H48F-BBS-3: script of help case 4 left over after 'over the own node' was turned off)
        errors.append(('via_calls', 'bbs_err_script_no_via', ''))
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
    value, err = check_int(cfg.get('t_o_script', SCRIPT_STEP_DEFAULT), *SCRIPT_STEP_RANGE)
    if err:
        errors.append(('t_o_script', err, cfg.get('t_o_script')))
    errors += check_state_timeouts(cfg.get('t_o_state'))
    warnings += self_loop_warnings(cfg, own_calls, own_ports)
    return errors, warnings


def check_sysop_msg_to(value) -> tuple:
    """ PRIO 54: 'CALL@BBS[.HIER]' of a sysop elsewhere, '' = off -> (normalized, error key) """
    text = str(value or '').strip().upper()
    if not text:
        return '', ''
    call, sep, bbs = text.partition('@')
    if not sep or '@' in bbs or check_call(call, ssid=False)[1] or check_call(bbs.split('.')[0], ssid=False)[1]:
        return text, 'bbs_err_sysop_msg_to'
    return text, ''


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
    copy_to, cerr = check_sysop_msg_to(pms.get('sysop_msg_to', ''))
    if cerr:
        errors.append(('sysop_msg_to', cerr, copy_to))
    elif copy_to and not err and copy_to.split('@')[1].split('.')[0] == user.split('-')[0]:
        warnings.append(('sysop_msg_to', 'bbs_warn_sysop_msg_to_local', copy_to))
    for field, fnc in (('local_dist', check_word_list), ('local_theme', check_word_list),
                       ('web_bl_dist', check_word_list),
                       ('block_bbs', check_call_list), ('block_call', check_call_list)):
        _items, bad = fnc(pms.get(field, []))
        for item in bad:
            errors.append((field, 'bbs_err_list_entry', item))
    days = pms.get('pn_auto_path_days', 90)
    if isinstance(days, bool) or not isinstance(days, int) or not 1 <= days <= 3650:
        errors.append(('pn_auto_path_days', 'bbs_err_number', days))
    if not isinstance(pms.get('pn_auto_path_pn_only', True), bool):
        errors.append(('pn_auto_path_pn_only', 'bbs_err_number', pms.get('pn_auto_path_pn_only')))
    if pms.get('pn_auto_path', 1) not in (0, 1, 2):
        warnings.append(('pn_auto_path', 'bbs_warn_unknown_value', pms.get('pn_auto_path')))
    errors += check_attach(pms)
    errors += check_themes(pms)
    return errors, warnings


def check_themes(pms_cfg: dict) -> list:
    """ PRIO 163: the bulletin themes (bl_themes, bbs/bbs_themes.norm); missing or None = no themes, no error """
    from bbs import bbs_themes
    if (pms_cfg or {}).get(bbs_themes.KEY) is None:
        return []
    return bbs_themes.norm(pms_cfg[bbs_themes.KEY])[1]


ATTACH_BOOLS = ('attach_bl', 'attach_unzip')
# Bulletins with files (R69): pms_cfg key -> (default, lowest, highest), used by bbs.bbs_attach (BL_LIMITS); here so
# that the settings window checks without loading bbs_attach. 512 = bbs_attach.MAX_FILE // 1024 (a test keeps it)
ATTACH_BL_LIMITS = {
    'attach_bl_max_kb': (64, 1, 512),
    'attach_bl_max_parts': (8, 1, 64),
    'attach_bl_day_max': (3, 0, 50),
}
# PN with files (R71, KOORDINATION>BBS-170, SECURITY KANN 1): KB of attachments per sender and local day, all ways
# (SMTP, message center); 0 = no limit; the own station and the sysop do not count
ATTACH_PN_LIMITS = {
    'attach_pn_day_kb': (2048, 0, 65536),
}
ATTACH_LIMITS = dict(ATTACH_BL_LIMITS, **ATTACH_PN_LIMITS)


def check_attach(pms_cfg: dict) -> list:
    """ -> errors of the 7PLUS file settings (R69, bbs_forward.md 3.9): the switches are booleans, the limits
        whole numbers in the ranges of bbs_attach.BL_LIMITS. A key the config does not have is no error (its
        default holds; attach_bl missing = off). """
    pms = pms_cfg or {}
    errors = []
    for key in ATTACH_BOOLS:
        if key in pms and not isinstance(pms[key], bool):
            errors.append((key, 'mailsrv_err_bool', pms[key]))
    for key, (_default, low, high) in ATTACH_LIMITS.items():
        if key not in pms:
            continue
        value = pms[key]
        if isinstance(value, bool) or not isinstance(value, int):
            errors.append((key, 'bbs_err_number', value))
        elif not low <= value <= high:
            errors.append((key, 'bbs_err_range', f'{value} ({low}-{high})'))
    return errors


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


# field -> checker; 'not' lists block, the others allow (empty: see routing_model.LIST_HINT, KOORDINATION>BBS-267)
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
# set by the BBS while it runs: a settings copy never resets them
RUNTIME_PARTNER_FIELDS = ('l4_hint_sent', 'self_loop_hint')
# set by the BBS while it runs, top level: always the live value, a settings copy neither sets nor clears it (3.16)
RUNTIME_FIELDS = ('pn_route_change_noted', 'pn_route_change_day',
                  'udb_get_enabled')       # PRIO 122 S1: set in the user DB sync window (udbsync.get_enabled_set)


def check_all(cfg: dict, ports: dict, own_calls=(), own_ports=None) -> tuple:
    """ -> (errors, warnings) of a whole BBS config. Partner fields as '<call>.<field>',
        port fields as '<port_id>.<field>'. ports: {port_id: port type}. """
    cfg = cfg or {}
    errors, warnings = check_general(cfg)
    own = [cfg.get('user', '')] + list(own_calls or ())
    for call, pcfg in (cfg.get('fwd_bbs_cfg') or {}).items():
        p_err, p_warn = check_partner(call, pcfg, ports, own, own_ports=own_ports)
        errors += [(f'{call}.{f}', k, v) for f, k, v in p_err]
        warnings += [(f'{call}.{f}', k, v) for f, k, v in p_warn]
    for pid, pcfg in (cfg.get('fwd_port_cfg') or {}).items():
        errors += [(f'{pid}.{f}', k, v) for f, k, v in check_port_cfg(pcfg)]
    if cfg.get('swap_tab'):                 # PRIO 185 SWAP: an invalid rule never applies, but is not saved either
        from bbs.bbs_swap import check_swap_tab
        errors += [('swap_tab' if i < 0 else f'swap_tab.{i}', k, '') for i, k in check_swap_tab(cfg['swap_tab'])]
    if 'bbs_hk_cfg' in cfg:                 # A7 housekeeping (bbs_housekeeping.md 3): numbers, switches, rules
        from bbs.bbs_housekeeping import check_cfg as hk_check
        errors += [(f if f == 'bbs_hk_cfg' else f'bbs_hk_cfg.{f}', k, v) for f, k, v in hk_check(cfg['bbs_hk_cfg'])]
    return errors, warnings


def merge_runtime(new_cfg: dict, live_cfg: dict) -> dict:
    """ Copy of new_cfg with the flags the running BBS set meanwhile (l4_hint_sent), and without the old
        'NOCALL' placeholder partner of the settings window. """
    new = copy.deepcopy(new_cfg or {})
    partners = new.get('fwd_bbs_cfg') or {}
    partners.pop('NOCALL', None)
    for field in RUNTIME_FIELDS:
        if field in (live_cfg or {}):
            new[field] = copy.deepcopy(live_cfg[field])
        else:
            new.pop(field, None)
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
    errors, warnings = check_all(new, port_types(popt_cfg), popt_cfg.get_stat_CFG_keys(), own_axip_ports(popt_cfg))
    return not errors, errors, warnings, new


def apply_offline(cfg: dict, popt_cfg=None, way: str = 'bbs.cfg_apply') -> tuple:
    """ No running BBS (DB init failed): check and save only, takes effect after a restart.
        -> (ok, errors, pending=False) like BBS.apply_cfg; the sharing switches audited as there (SECURITY>BBS-137
        SOLL 1, bbs_share_audit) """
    if popt_cfg is None:
        from cfg.popt_config import POPT_CFG as popt_cfg
    ok, errors, _warnings, new = prepare(cfg, popt_cfg)
    if not ok:
        return False, errors, False
    before = popt_cfg.get_BBS_cfg()
    popt_cfg.set_BBS_cfg(new)
    popt_cfg.request_save()
    from bbs import bbs_share_audit         # lazy: bbs_cfg_check stays pure (IMPORT_PURE)
    bbs_share_audit.audit(before, new, way)
    return True, [], False
