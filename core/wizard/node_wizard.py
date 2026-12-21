"""
Wizard W10 'set up the node' (DEV-Wizard, plan §5 W10, agreed with DEV-NetRom: NETROM>PLAN-WIZARD-1). Tk-free.

Steps: node call (an existing NODE station or a new one, e.g. MD1ABC-5) -> alias (how other nodes list you)
-> ports (radio/AXIP ports where the node listens; Telnet and INTERN are never offered) -> broadcasts (only the
profile 'standard' = DEFAULT_PARAMS for now; own values are kept) -> preview. The done page offers W6
'add a NET/ROM link'.

Radio rule: running routing sends NODES broadcasts on the node ports. Routing that is off stays off unless the
user ticks 'switch routing on' in the preview (a sends-field, never on by default). Routing that already runs
is never switched off here.

Save in two steps (NETROM>PLAN-WIZARD-1), one 'finish' for the user: first the station (CLI type NODE) and the
port assignment (parm_StationCalls, read live by the ports), then the routing config through
RoutingAdmin.apply_config(draft, base=..., node_stations=get_node_stations(POPT_CFG)) - same checks as the
routing window, one save, one reload. Without a running engine: validate + set_routing_cfg + request_save.
A profile sets broadcast, infocast and min_quality together, never l3_max_lt. No autorouting here.
"""
from __future__ import annotations

from core.wizard import checks
from core.wizard.model import (ApplyResult, Change, Choice, Field, Note, Step, Wizard,
                               KIND_BOOL, KIND_CHOICE, KIND_INFO, KIND_LIST, KIND_TEXT)
from core.wizard.netrom_wizard import (SAVE_TIMEOUT, _save_poll, check_alias, node_call, node_stations,
                                       problem_text, routing_ports)

WIZARD_ID = 'node'
NEW = 'new'
PROFILE_STD, PROFILE_KEEP = 'std', 'keep'
PROFILE_KEYS = ('broadcast', 'infocast', 'min_quality')      # never l3_max_lt (NETROM>PLAN-WIZARD-1)
NODE_SSID = 5


def default_params() -> dict:
    from core.routing.constants import DEFAULT_PARAMS
    return {k: DEFAULT_PARAMS[k] for k in PROFILE_KEYS}


def profile_key(routing: dict) -> str:
    params = (routing or {}).get('params') or {}
    std = default_params()
    if all(params.get(k, std[k]) == std[k] for k in PROFILE_KEYS):
        return PROFILE_STD
    return PROFILE_KEEP


def suggest_call(stations: dict, ssid: int = NODE_SSID) -> str:
    """ Own call with SSID ssid (or the next free SSID), from the first user (sysop) station.
    Also used for the CONV station of W15. """
    from cfg.constant import CLI_TYP_SYSOP
    taken = {checks.clean_call(c) for c in (stations or {})}
    users = sorted(checks.clean_call(c) for c, cfg in (stations or {}).items()
                   if str((cfg or {}).get('stat_parm_cli', '')).upper() == CLI_TYP_SYSOP)
    base = (users or sorted(taken) or [''])[0].split('-')[0]
    if not base:
        return ''
    for nr in list(range(ssid, 16)) + list(range(1, ssid)):
        call = f'{base}-{nr}'
        if call not in taken:
            return call
    return ''


def chosen_call(state: dict) -> str:
    if state.get('node') == NEW:
        return checks.clean_call(state.get('new_call'))
    return checks.clean_call(state.get('node'))


def station_ports(port_cfgs: dict, call: str) -> list:
    return sorted(int(pid) for pid, cfg in (port_cfgs or {}).items()
                  if call and call in [checks.clean_call(c) for c in ((cfg or {}).get('parm_StationCalls') or [])])


def _ports(state) -> list:
    return sorted(checks.to_int(p) for p in (state.get('ports') or []) if checks.to_int(p) is not None)


def build(routing: dict = None, port_cfgs: dict = None, stations: dict = None, settings_open=None) -> Wizard:
    """
    routing: POPT_CFG.get_routing_cfg(); port_cfgs: POPT_CFG.get_port_CFGs(); stations: POPT_CFG.get_stat_CFGs();
    settings_open: fnc() -> True while a settings window is open.
    """
    routing = dict(routing or {})
    port_cfgs = dict(port_cfgs or {})
    stations = dict(stations or {})
    ports = routing_ports(port_cfgs)
    nodes = node_stations(stations)
    current = node_call(routing, nodes)
    routing_on = bool(routing.get('enabled'))
    cur_profile = profile_key(routing)
    others = {checks.clean_call(c) for c in stations} - set(nodes)

    def node_choices(_state):
        return ([Choice(c, c, 'wz_rn_node_existing', icon='network') for c in nodes] +
                [Choice(NEW, 'wz_rn_node_new', 'wz_rn_node_new_help', icon='station')])

    def node_check(state):
        if state.get('node') != NEW:
            return [] if chosen_call(state) in nodes else [('node', 'wz_err_required', ())]
        call = chosen_call(state)
        if call in nodes:
            return [('new_call', 'wz_err_rn_is_node', (call,))]
        if call in others:
            return [('new_call', 'wz_err_rn_taken', (call,))]
        return []

    def port_choices(_state):
        return [Choice(pid, f'{pid}: {name} ({typ})') for pid, (name, typ) in sorted(ports.items())]

    def default_ports(state):
        have = [p for p in station_ports(port_cfgs, chosen_call(state)) if p in ports]
        return have or sorted(ports)

    def ports_check(state):
        if not ports:
            return [('', 'wz_err_rn_no_port', ())]
        if not [p for p in _ports(state) if p in ports]:
            return [('ports', 'wz_err_rn_ports', ())]
        return []

    def profile_choices(_state):
        out = [Choice(PROFILE_STD, 'wz_rn_profile_std', 'wz_rn_profile_std_help', icon='network')]
        if cur_profile == PROFILE_KEEP:
            out.insert(0, Choice(PROFILE_KEEP, 'wz_rn_profile_keep', 'wz_rn_profile_keep_help', icon='later'))
        return out

    steps = [
        Step('node', 'wz_rn_node_title', help_key='wz_rn_node_help', image='network', icon='network',
             check=node_check, fields=[
                 Field('node', KIND_CHOICE, 'wz_rn_node', choices=node_choices, default=current or NEW),
                 Field('new_call', KIND_TEXT, 'wz_rn_new_call', help_key='wz_rn_new_call_hint', required=True,
                       check=checks.check_call, default=suggest_call(stations), width=12,
                       visible=lambda s: s.get('node') == NEW),
             ]),
        Step('alias', 'wz_rn_alias_title', help_key='wz_rn_alias_help', icon='network', fields=[
            Field('alias', KIND_TEXT, 'wz_rn_alias', help_key='wz_rn_alias_hint', check=check_alias, width=8,
                  default=str(routing.get('alias') or '')),
        ]),
        Step('ports', 'wz_rn_ports_title', help_key='wz_rn_ports_help', icon='port', check=ports_check, fields=[
            Field('ports', KIND_LIST, 'wz_rn_ports', choices=port_choices, default=default_ports),
            Field('ports_info', KIND_INFO, 'wz_rn_ports_info'),
        ]),
        Step('params', 'wz_rn_params_title', help_key='wz_rn_params_help', icon='network', fields=[
            Field('profile', KIND_CHOICE, 'wz_rn_profile', choices=profile_choices, default=cur_profile),
            Field('params_info', KIND_INFO, 'wz_rn_params_info'),
            # radio rule: only in the preview block, never on by default; not offered when routing runs
            Field('routing_on', KIND_BOOL, 'wz_rn_routing_on', sends=True, visible=lambda s: not routing_on),
        ]),
    ]

    def _plan(state):
        return plan(state, routing, port_cfgs, nodes)

    def _notes(state):
        return notes(state, routing, settings_open)

    wizard = Wizard(WIZARD_ID, 'wz_rn_title', steps, _plan, apply, icon='network', needs_core=True,
                    notes=_notes)
    wizard.routing = routing
    return wizard


def plan(state: dict, routing: dict = None, port_cfgs: dict = None, nodes=()) -> list:
    from core.routing.config import norm_alias
    routing = routing or {}
    call = chosen_call(state)
    alias = norm_alias(state.get('alias', ''))
    old_alias = str(routing.get('alias') or '')
    before = station_ports(port_cfgs, call)
    after = _ports(state)
    out = []
    if call not in nodes:
        out.append(Change('station', 'wz_ch_rn_station_new', new=call))
    out.append(Change('node', 'wz_ch_rn_node', new=call, old=routing.get('node_call', '') or ''))
    out.append(Change('node', 'wz_ch_rn_alias', new=alias or '–', old=old_alias if old_alias != alias else ''))
    out.append(Change('node', 'wz_ch_rn_ports', new=', '.join(str(p) for p in after),
                      old=', '.join(str(p) for p in before) if before != after else ''))
    if state.get('profile') == PROFILE_STD and profile_key(routing) != PROFILE_STD:
        std = default_params()
        out.append(Change('node', 'wz_ch_rn_params', new=f"{std['broadcast']} / {std['infocast']} / "
                                                           f"{std['min_quality']}"))
    if not routing.get('enabled'):
        out.append(Change('node', 'wz_ch_rn_routing_on', new='✔' if state.get('routing_on') else '✖'))
    return out


def notes(state: dict, routing: dict = None, settings_open=None) -> list:
    routing = routing or {}
    ret = []
    if routing.get('enabled'):
        ret.append(Note('wz_note_rn_running', icon='info', radio=True))
    else:
        ret.append(Note('wz_note_rn_radio', icon='warn', radio=True))
    if not routing.get('links'):
        ret.append(Note('wz_note_rn_no_links', icon='info'))
    if callable(settings_open) and settings_open():
        ret.append(Note('wz_note_rn_settings_open', icon='warn'))
    return ret


def new_station(call: str, cli: str = '') -> dict:
    """ A new station with CLI type cli (default NODE); W15 uses it for the CONV station. """
    from cfg.constant import CLI_TYP_NODE
    from cfg.default_config import getNew_station_cfg
    cfg = getNew_station_cfg()
    cfg['stat_parm_Call'] = call
    cfg['stat_parm_cli'] = cli or CLI_TYP_NODE
    return cfg


def new_port_cfgs(port_cfgs: dict, call: str, wanted: list) -> dict:
    """ {port_id: cfg} of the ports whose station list changes (node call added or taken away). """
    out = {}
    for pid, cfg in sorted((port_cfgs or {}).items()):
        calls = list((cfg or {}).get('parm_StationCalls') or [])
        has = call in [checks.clean_call(c) for c in calls]
        if int(pid) in wanted and not has:
            out[pid] = dict(cfg, parm_StationCalls=calls + [call])
        elif int(pid) not in wanted and has:
            out[pid] = dict(cfg, parm_StationCalls=[c for c in calls if checks.clean_call(c) != call])
    return out


def new_routing(routing: dict, state: dict) -> dict:
    from core.routing.config import norm_alias, normalize_routing_cfg
    new = normalize_routing_cfg(dict(routing or {}))
    new.pop('migrated_from', None)
    new['node_call'] = chosen_call(state)
    new['alias'] = norm_alias(state.get('alias', ''))
    if state.get('profile') == PROFILE_STD:
        new['params'].update(default_params())
    if state.get('routing_on'):
        new['enabled'] = True                   # never switched off here
    return new


def _backup() -> str:
    from cfg.cfg_backup import make_backup
    return make_backup(tag='wizard-node')


def apply(state: dict, ctx=None) -> list:
    """
    ctx: dict with cfg (POPT_CFG), admin (RoutingAdmin of the running engine or None), backup (fnc or None),
    save_timeout, lang (language of error texts).
    """
    from core.routing.config import get_node_stations
    ctx = ctx or {}
    cfg = ctx.get('cfg')
    if cfg is None:
        from cfg.popt_config import POPT_CFG as cfg
    results = []
    call = chosen_call(state)
    if not checks.is_valid_call(call):
        return [ApplyResult(False, 'wz_err_call', (call,))]
    stations = cfg.get_stat_CFGs()
    nodes = node_stations(stations)
    if call not in nodes and call in {checks.clean_call(c) for c in stations}:
        return [ApplyResult(False, 'wz_err_rn_taken', (call,))]
    backup = ctx.get('backup', _backup)
    if backup is not None:
        where = backup()
        if where:
            results.append(ApplyResult(True, 'wz_res_backup', (where,)))
    # step 1: station (NODE) and port assignment
    if call not in nodes:
        if not cfg.set_stat_CFG_fm_conf(new_station(call)):
            return results + [ApplyResult(False, 'wz_res_rn_station_fail', (call,))]
        results.append(ApplyResult(True, 'wz_res_rn_station', (call,)))
    changed = new_port_cfgs(cfg.get_port_CFGs(), call, _ports(state))
    for pid, port_cfg in changed.items():
        if not cfg.set_port_CFG_fm_id(pid, port_cfg):
            return results + [ApplyResult(False, 'wz_res_port_fail', (pid,))]
    if changed:
        cfg.save_PORT_CFG_to_file()
    results.append(ApplyResult(True, 'wz_res_rn_ports', (', '.join(str(p) for p in _ports(state)),)))
    # step 2: routing config, checked with the NODE stations as they are now
    routing = cfg.get_routing_cfg()
    new = new_routing(routing, state)
    node_list = get_node_stations(cfg)
    admin = ctx.get('admin')
    if admin is None:
        from core.routing.config_check import validate, has_errors
        problems = validate(new, node_stations=node_list)
        if has_errors(problems):
            return results + [ApplyResult(False, 'wz_res_nl_fail', (problem_text(problems, ctx.get('lang', 0)),))]
        cfg.set_routing_cfg(new)
        # in the background (R28 S1): the GUI does not wait for the disk; fakes without request_save: synchronous
        saver = getattr(cfg, 'request_save', None)
        saver() if callable(saver) else cfg.save_MAIN_CFG_to_file()
        results.append(ApplyResult(True, 'wz_res_rn_saved', (call,)))
        results.append(ApplyResult(True, 'wz_res_nl_next_start'))
        return results
    res = ApplyResult(True, 'wz_res_rn_saved', (call,))
    res.poll = _save_poll(lambda: admin.apply_config(new, base=routing, node_stations=node_list),
                          ctx.get('save_timeout', SAVE_TIMEOUT), ctx.get('lang', 0))
    results.append(res)
    results.append(ApplyResult(True, 'wz_res_rn_on' if new.get('enabled') else 'wz_res_rn_off'))
    return results
