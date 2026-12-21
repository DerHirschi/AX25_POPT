"""
Wizard W15 'set up converse' (DEV-Wizard, plan §5 W15, agreed with DEV-Converse: CONVERSE>PLAN-WIZARD-1). Tk-free.

Steps: local (what converse is, flood protection) -> host name ('' = node call) -> own converse call
(optional: a station with CLI type CONV, whoever connects it lands in the converse; plus its ports) -> host links yes/no
(only with partners you agreed with) -> one partner (call, way L2/NET-ROM/accept, port + digipeaters for L2,
converse name '' = learned at the first link). Run the wizard again for more partners.

Converse itself has no on/off switch (CONV command and CONV stations, DEV-Converse); the wizard explains it
and offers nothing there. The own converse call is made like the NODE station of W10 (node_wizard.new_station,
new_port_cfgs: one way to add stations); it only answers calls and never dials out. Radio rule: host links dial out. The master switch host_enabled and the 'enabled'
of the new partner only go on with the preview tick 'switch the host links on' (a sends-field, never on by
default). Without it the partner is saved switched off.

The rules are the ones of the converse settings tab: cfg/converse_cfg (normalize_host_link,
normalize_hostname, LIMITS, MAX_HOST_LINKS). gui/settings/converse_model.parse_partner uses the same
functions; the core does not import gui (B-0049).

Apply: first the CONV station and its ports (set_stat_CFG_fm_conf, parm_StationCalls, read live by the ports),
then like gui/settings/guiConverseSettings.save_config: read-modify-write of get_converse_cfg (unknown keys
and other partners stay), set_converse_cfg, request_save, then the running converse reloads
(popt_handler.get_loConverse().reload_cfg()).
"""
from __future__ import annotations

from core.wizard import checks
from core.wizard.model import (ApplyResult, Change, Choice, Field, Note, Step, Wizard,
                               KIND_BOOL, KIND_CHOICE, KIND_INFO, KIND_LIST, KIND_TEXT)
from core.wizard.netrom_wizard import routing_ports
from core.wizard.node_wizard import new_port_cfgs, new_station, station_ports, suggest_call

WIZARD_ID = 'converse'

# flood protection: (rate_lines, rate_window) – values from DEV-Converse (CONVERSE>PLAN-WIZARD-1)
FLOOD = {'std': (20, 10), 'strict': (10, 20), 'off': (0, 10)}
FLOOD_KEEP = 'keep'
LINKS_NO, LINKS_YES = 'no', 'yes'
MODE_L2, MODE_L4, MODE_ACCEPT = 'l2', 'l4', 'accept'
MAX_DIGIS = 7                       # cfg/converse_cfg.normalize_host_link
VIRTUAL_PORT_TYPES = ('TELNET', 'INTERN')
CONV_NONE, CONV_NEW = 'none', 'new'
CONV_SSID = 6                       # suggestion only: own call with SSID 6 (or the next free one)


def flood_key(cfg: dict) -> str:
    """ Which choice the current settings are; 'keep' for own values. """
    lines, window = cfg.get('rate_lines', 20), cfg.get('rate_window', 10)
    if lines == 0:
        return 'off'
    for key, value in FLOOD.items():
        if value == (lines, window):
            return key
    return FLOOD_KEEP


def radio_ports(port_cfgs: dict) -> list:
    return [pid for pid, cfg in sorted((port_cfgs or {}).items())
            if str((cfg or {}).get('parm_PortTyp', '')).upper() not in VIRTUAL_PORT_TYPES]


def digis(value) -> list:
    return [checks.clean_call(c) for c in str(value or '').replace(',', ' ').split() if c.strip()]


def check_hostname(value, _state=None):
    from cfg.converse_cfg import normalize_hostname
    text = str(value or '').strip()
    if text and not normalize_hostname(text):
        return 'wz_err_cw_hostname', (text,)
    return None


def check_partner_host(value, _state=None):
    from cfg.converse_cfg import normalize_host_link
    text = str(value or '').strip().lower()
    if text and normalize_host_link({'call': 'MD1AAA', 'mode': 'accept', 'host': text}) is None:
        return 'wz_err_cw_partner_host', (text,)
    return None


def check_digis(value, _state=None):
    calls = digis(value)
    if len(calls) > MAX_DIGIS:
        return 'wz_err_nl_digis', (MAX_DIGIS,)
    for call in calls:
        if not checks.is_valid_call(call):
            return 'wz_err_call', (call,)
    return None


def partner_entry(state: dict, enabled: bool):
    """ The new host_links entry, None when it is not valid (same rules as the settings tab). """
    from cfg.converse_cfg import normalize_host_link
    mode = state.get('mode', MODE_L2)
    return normalize_host_link({
        'call': checks.clean_call(state.get('partner_call')),
        'mode': mode,
        'port_id': checks.to_int(state.get('port_id')) if mode == MODE_L2 else -1,
        'via': digis(state.get('via')) if mode == MODE_L2 else [],
        'enabled': bool(enabled),
        'host': str(state.get('partner_host') or '').strip().lower(),
    })


def _wants_link(state) -> bool:
    return state.get('links') == LINKS_YES


def conv_stations(stations: dict) -> list:
    from cfg.constant import CLI_TYP_CONVERSE
    return sorted(checks.clean_call(c) for c, cfg in (stations or {}).items()
                  if str((cfg or {}).get('stat_parm_cli', '')).upper() == CLI_TYP_CONVERSE)


def conv_call(state: dict) -> str:
    """ The own converse call, '' for none. """
    choice = state.get('conv', CONV_NONE)
    if choice in (None, '', CONV_NONE):
        return ''
    if choice == CONV_NEW:
        return checks.clean_call(state.get('conv_new_call'))
    return checks.clean_call(choice)


def _wants_conv(state) -> bool:
    return state.get('conv', CONV_NONE) not in (None, '', CONV_NONE)


def _conv_ports(state) -> list:
    return sorted(checks.to_int(p) for p in (state.get('conv_ports') or []) if checks.to_int(p) is not None)


def build(conv_cfg: dict = None, port_cfgs: dict = None, node_call: str = '', l4_available=None,
          settings_open=None, stations: dict = None) -> Wizard:
    """
    conv_cfg: POPT_CFG.get_converse_cfg(); port_cfgs: POPT_CFG.get_port_CFGs();
    node_call: the node call (automatic host name); l4_available: fnc() -> bool (LocalConverse.l4_available);
    settings_open: fnc() -> True while a settings window is open (its 'save' would drop the changes);
    stations: POPT_CFG.get_stat_CFGs() (own converse call).
    """
    from cfg.converse_cfg import MAX_HOST_LINKS, base_call
    conv_cfg = dict(conv_cfg or {})
    port_cfgs = dict(port_cfgs or {})
    links = list(conv_cfg.get('host_links') or [])
    names = {str(link.get('name', '')).lower() for link in links}
    ports = radio_ports(port_cfgs)
    cur_flood = flood_key(conv_cfg)
    has_l4 = (lambda: bool(l4_available())) if callable(l4_available) else (lambda: False)
    stations = dict(stations or {})
    convs = conv_stations(stations)
    others = {checks.clean_call(c) for c in stations} - set(convs)
    st_ports = routing_ports(port_cfgs)

    def conv_choices(_state):
        return ([Choice(CONV_NONE, 'wz_cw_conv_none', 'wz_cw_conv_none_help', icon='later')] +
                [Choice(c, c, 'wz_cw_conv_existing', icon='converse') for c in convs] +
                [Choice(CONV_NEW, 'wz_cw_conv_new', 'wz_cw_conv_new_help', icon='station')])

    def conv_check(state):
        if not _wants_conv(state) or state.get('conv') != CONV_NEW:
            return []
        call = conv_call(state)
        if call in convs:
            return [('conv_new_call', 'wz_err_cw_is_conv', (call,))]
        if call in others:
            return [('conv_new_call', 'wz_err_cw_taken', (call,))]
        return []

    def conv_port_choices(_state):
        return [Choice(pid, f'{pid}: {name} ({typ})') for pid, (name, typ) in sorted(st_ports.items())]

    def conv_default_ports(state):
        have = [p for p in station_ports(port_cfgs, conv_call(state)) if p in st_ports]
        return have or sorted(st_ports)

    def conv_ports_check(state):
        if not st_ports:
            return [('', 'wz_err_cw_no_port', ())]
        if not [p for p in _conv_ports(state) if p in st_ports]:
            return [('conv_ports', 'wz_err_cw_conv_ports', ())]
        return []

    def flood_choices(_state):
        out = [Choice(k, 'wz_cw_flood_' + k) for k in ('std', 'strict', 'off')]
        if cur_flood == FLOOD_KEEP:
            out.insert(0, Choice(FLOOD_KEEP, 'wz_cw_flood_keep'))
        return out

    def port_choices(_state):
        return [Choice(pid, f"{pid}: {(port_cfgs.get(pid) or {}).get('parm_PortName', '')}") for pid in ports]

    def mode_choices(_state):
        return [Choice(MODE_L2, 'wz_cw_mode_l2', 'wz_cw_mode_l2_help', icon='tnc'),
                Choice(MODE_L4, 'wz_cw_mode_l4' if has_l4() else 'wz_cw_mode_l4_na', 'wz_cw_mode_l4_help',
                       icon='network'),
                Choice(MODE_ACCEPT, 'wz_cw_mode_accept', 'wz_cw_mode_accept_help', icon='station')]

    def partner_check(state):
        from cfg.converse_cfg import normalize_host_link
        if len(links) >= MAX_HOST_LINKS:
            return [('', 'wz_err_cw_full', (MAX_HOST_LINKS,))]
        call = checks.clean_call(state.get('partner_call'))
        if call and base_call(call).lower() in names:
            return [('partner_call', 'wz_err_cw_exists', (base_call(call),))]
        # the call alone, like converse_model.parse_partner (port and digis come in the next step)
        if normalize_host_link({'call': call, 'mode': MODE_ACCEPT}) is None:
            return [('partner_call', 'wz_err_call', (call,))]
        return []

    def way_check(state):
        if not ports:
            return [('', 'wz_err_cw_no_port', ())]
        if checks.to_int(state.get('port_id')) not in ports:
            return [('port_id', 'wz_err_cw_port', ())]
        return []

    steps = [
        Step('local', 'wz_cw_local_title', help_key='wz_cw_local_help', image='converse', icon='converse', fields=[
            Field('local_info', KIND_INFO, 'wz_cw_local_info'),
            Field('flood', KIND_CHOICE, 'wz_cw_flood', default=cur_flood, choices=flood_choices, width=34,
                  help_key='wz_cw_flood_hint'),
        ]),
        Step('host', 'wz_cw_host_title', help_key='wz_cw_host_help', icon='converse', fields=[
            Field('hostname', KIND_TEXT, 'wz_cw_hostname', help_key='wz_cw_hostname_hint',
                  check=check_hostname, default=str(conv_cfg.get('hostname') or ''), width=12),
            Field('host_auto', KIND_INFO, 'wz_cw_host_auto',
                  info_args=lambda s: (base_call(node_call).lower() or '?',)),
        ]),
        Step('conv', 'wz_cw_conv_title', help_key='wz_cw_conv_help', image='converse', icon='converse',
             check=conv_check, fields=[
                 Field('conv', KIND_CHOICE, 'wz_cw_conv', choices=conv_choices,
                       default=convs[0] if convs else CONV_NONE),
                 Field('conv_new_call', KIND_TEXT, 'wz_cw_conv_new_call', help_key='wz_cw_conv_new_call_hint',
                       required=True, check=checks.check_call, default=suggest_call(stations, CONV_SSID), width=12,
                       visible=lambda s: s.get('conv') == CONV_NEW),
             ]),
        Step('conv_ports', 'wz_cw_conv_ports_title', help_key='wz_cw_conv_ports_help', icon='port',
             visible=_wants_conv, check=conv_ports_check, fields=[
                 Field('conv_ports', KIND_LIST, 'wz_cw_conv_ports', choices=conv_port_choices,
                       default=conv_default_ports),
             ]),
        Step('links', 'wz_cw_links_title', help_key='wz_cw_links_help', image='network', icon='network', fields=[
            Field('links', KIND_CHOICE, 'wz_cw_links', default=LINKS_NO,
                  choices=[Choice(LINKS_NO, 'wz_cw_links_no', 'wz_cw_links_no_help', icon='station'),
                           Choice(LINKS_YES, 'wz_cw_links_yes', 'wz_cw_links_yes_help', icon='network')]),
            Field('links_agree', KIND_INFO, 'wz_cw_links_agree'),
        ]),
        Step('partner', 'wz_cw_partner_title', help_key='wz_cw_partner_help', icon='network',
             visible=_wants_link, check=partner_check, fields=[
                 Field('partner_call', KIND_TEXT, 'wz_cw_partner_call', required=True, check=checks.check_call,
                       width=12),
                 Field('mode', KIND_CHOICE, 'wz_cw_mode', default=MODE_L2, choices=mode_choices),
             ]),
        Step('way', 'wz_cw_way_title', help_key='wz_cw_way_help', icon='port',
             visible=lambda s: _wants_link(s) and s.get('mode') == MODE_L2, check=way_check, fields=[
                 Field('port_id', KIND_CHOICE, 'wz_cw_port', choices=port_choices,
                       default=lambda s: ports[0] if ports else None),
                 Field('via', KIND_TEXT, 'wz_cw_via', help_key='wz_cw_via_hint', check=check_digis, width=30),
             ]),
        Step('name', 'wz_cw_name_title', help_key='wz_cw_name_help', icon='converse', visible=_wants_link,
             fields=[
                 Field('partner_host', KIND_TEXT, 'wz_cw_partner_host', help_key='wz_cw_partner_host_hint',
                       check=check_partner_host, width=12),
                 # radio rule: host links dial out only with the preview tick
                 Field('enable_links', KIND_BOOL, 'wz_cw_enable_links', sends=True),
             ]),
    ]

    def _plan(state):
        return plan(state, conv_cfg, node_call, port_cfgs, convs)

    def _notes(state):
        return notes(state, conv_cfg, has_l4(), settings_open)

    wizard = Wizard(WIZARD_ID, 'wz_cw_title', steps, _plan, apply, icon='converse', needs_core=True,
                    notes=_notes)
    wizard.port_cfgs = port_cfgs
    return wizard


def _flood_values(state, conv_cfg) -> tuple:
    key = state.get('flood', FLOOD_KEEP)
    if key in FLOOD:
        return FLOOD[key]
    return conv_cfg.get('rate_lines', 20), conv_cfg.get('rate_window', 10)


def plan(state: dict, conv_cfg: dict = None, node_call: str = '', port_cfgs: dict = None, convs=()) -> list:
    from cfg.converse_cfg import base_call
    conv_cfg = conv_cfg or {}
    lines, window = _flood_values(state, conv_cfg)
    host = str(state.get('hostname') or '').strip().lower()
    out = [
        Change('converse', 'wz_ch_cw_flood', new=f'{lines} / {window} s' if lines else '✖',
               old=_old_flood(conv_cfg, lines, window)),
        Change('converse', 'wz_ch_cw_hostname', new=host or f'{base_call(node_call).lower() or "?"} (auto)'),
    ]
    if _wants_conv(state):
        call = conv_call(state)
        before, after = station_ports(port_cfgs, call), _conv_ports(state)
        if call not in convs:               # first, so the converse lines stay together in the preview
            out.insert(0, Change('station', 'wz_ch_cw_station_new', new=call))
        out.append(Change('converse', 'wz_ch_cw_conv_ports', new=f"{call}: {', '.join(str(p) for p in after)}",
                          old=', '.join(str(p) for p in before) if before != after else ''))
    if _wants_link(state):
        entry = partner_entry(state, bool(state.get('enable_links'))) or {}
        mode = state.get('mode', MODE_L2)
        if mode == MODE_L2:
            via = ' '.join(digis(state.get('via')))
            way = Change('converse_link', 'wz_ch_cw_way', new=f"AX.25, Port {state.get('port_id')}" + (f' via {via}' if via else ''))
        elif mode == MODE_L4:
            way = Change('converse_link', 'wz_ch_cw_way', new='NET/ROM')
        else:                               # values are shown untranslated: the label says it
            way = Change('converse_link', 'wz_ch_cw_way_accept', new='✔')
        out += [
            Change('converse_link', 'wz_ch_cw_partner', new=entry.get('call', checks.clean_call(state.get('partner_call')))),
            way,
            Change('converse_link', 'wz_ch_cw_partner_host', new=entry.get('host') or 'auto'),
            Change('converse_link', 'wz_ch_cw_links_on', new='✔' if state.get('enable_links') else '✖'),
        ]
    return out


def _old_flood(conv_cfg, lines, window) -> str:
    old = (conv_cfg.get('rate_lines', 20), conv_cfg.get('rate_window', 10))
    if old == (lines, window):
        return ''
    return f'{old[0]} / {old[1]} s' if old[0] else '✖'


def notes(state: dict, conv_cfg: dict = None, l4_ok: bool = False, settings_open=None) -> list:
    conv_cfg = conv_cfg or {}
    ret = []
    if _wants_conv(state):
        ret.append(Note('wz_note_cw_conv_call', (conv_call(state),), icon='info'))
    if _wants_link(state):
        ret.append(Note('wz_note_cw_radio', icon='warn', radio=True))
        ret.append(Note('wz_note_cw_agree', icon='info'))
        if state.get('mode') == MODE_L4 and not l4_ok:
            ret.append(Note('wz_note_cw_no_l4', icon='warn'))
    active = sum(1 for link in conv_cfg.get('host_links') or [] if link.get('enabled'))
    if active and not conv_cfg.get('host_enabled') and not state.get('enable_links'):
        ret.append(Note('wz_note_cw_master_off', (active,), icon='info'))
    if callable(settings_open) and settings_open():
        ret.append(Note('wz_note_cw_settings_open', icon='warn'))
    return ret


def new_converse_cfg(state: dict, conv_cfg: dict) -> dict:
    """ read-modify-write: only the wizard's keys change, other partners and unknown keys stay. """
    cfg = dict(conv_cfg)
    cfg['rate_lines'], cfg['rate_window'] = _flood_values(state, conv_cfg)
    cfg['hostname'] = str(state.get('hostname') or '').strip().lower()
    if _wants_link(state):
        on = bool(state.get('enable_links'))
        entry = partner_entry(state, on)
        if entry is not None:
            cfg['host_links'] = list(conv_cfg.get('host_links') or []) + [entry]
        if on:
            cfg['host_enabled'] = True
    return cfg


def apply(state: dict, ctx=None) -> list:
    """
    ctx: dict with cfg (POPT_CFG), converse (running LocalConverse, may be None: the settings take effect at
    the next start), backup (fnc or None).
    """
    ctx = ctx or {}
    cfg = ctx.get('cfg')
    if cfg is None:
        from cfg.popt_config import POPT_CFG as cfg
    results = []
    backup = ctx.get('backup', _backup)
    if backup is not None:
        where = backup()
        if where:
            results.append(ApplyResult(True, 'wz_res_backup', (where,)))
    if _wants_conv(state):
        fail = apply_conv_station(state, cfg, results)
        if fail:
            return results
    new = new_converse_cfg(state, cfg.get_converse_cfg())
    cfg.set_converse_cfg(new)
    saver = getattr(cfg, 'request_save', None)
    if callable(saver):
        saver()
    else:
        cfg.save_MAIN_CFG_to_file()
    results.append(ApplyResult(True, 'wz_res_cw_saved'))
    conv = ctx.get('converse')
    if conv is not None:
        try:
            conv.reload_cfg()
        except Exception as ex:
            results.append(ApplyResult(False, 'wz_apply_error', (repr(ex),)))
            return results
    else:
        results.append(ApplyResult(True, 'wz_res_cw_next_start'))
    if _wants_link(state):
        call = checks.clean_call(state.get('partner_call'))
        results.append(ApplyResult(True, 'wz_res_cw_link_on' if state.get('enable_links') else 'wz_res_cw_link_off',
                                   (call,)))
    return results


def apply_conv_station(state: dict, cfg, results: list) -> bool:
    """ The CONV station and its ports; appends to results, True when it failed. """
    from cfg.constant import CLI_TYP_CONVERSE
    call = conv_call(state)
    if not checks.is_valid_call(call):
        results.append(ApplyResult(False, 'wz_err_call', (call,)))
        return True
    stations = cfg.get_stat_CFGs()
    convs = conv_stations(stations)
    if call not in convs:
        if call in {checks.clean_call(c) for c in stations}:
            results.append(ApplyResult(False, 'wz_err_cw_taken', (call,)))
            return True
        if not cfg.set_stat_CFG_fm_conf(new_station(call, CLI_TYP_CONVERSE)):
            results.append(ApplyResult(False, 'wz_res_cw_station_fail', (call,)))
            return True
        results.append(ApplyResult(True, 'wz_res_cw_station', (call,)))
    changed = new_port_cfgs(cfg.get_port_CFGs(), call, _conv_ports(state))
    for pid, port_cfg in changed.items():
        if not cfg.set_port_CFG_fm_id(pid, port_cfg):
            results.append(ApplyResult(False, 'wz_res_port_fail', (pid,)))
            return True
    if changed:
        cfg.save_PORT_CFG_to_file()
    results.append(ApplyResult(True, 'wz_res_cw_conv_ports', (call, ', '.join(str(p) for p in _conv_ports(state)))))
    return False


def _backup() -> str:
    from cfg.cfg_backup import make_backup
    return make_backup(tag='wizard-converse')
