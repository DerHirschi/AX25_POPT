"""
Wizard W6 'add a NET/ROM link' (DEV-Wizard, plan §5 W6). Tk-free.

Steps: partner (call, alias, info) -> kind of neighbour (NET/ROM N recommended: it detects N+ and INP
itself; TheNet N-, INP I, FlexNet F, explained in plain words) -> port (routing ports, no Telnet) with the
AXIP address on AXIP ports and up to two digipeaters.

The link is stored like the link dialog of the routing window does it: normalize_link() into the routing
config, then RoutingAdmin.apply_config() (same checks as the GUI, one save, one reload of the running
routing engine). Without a running engine the config is written directly (backup first).

Radio rule: a link makes PoPT talk to the neighbour (NODES broadcasts, link connects) once routing runs.
So the link is saved switched off unless the user ticks 'switch the link on' in the preview, and routing
that is off stays off unless the user ticks 'switch routing on'. Both are sends-fields, never on by default.
"""
from __future__ import annotations
import threading
import time

from core.wizard import checks
from core.wizard.model import (ApplyResult, Change, Choice, Field, Note, Step, Wizard,
                               KIND_BOOL, KIND_CHOICE, KIND_INFO, KIND_TEXT)

WIZARD_ID = 'netrom'
TYPES = ('N', 'N-', 'I', 'F')        # link dialog offers N-, N, N+, I, F; N+ is detected by N
DEFAULT_TYPE = 'N'
MAX_DIGIS = 2
VIRTUAL_PORT_TYPES = ('TELNET', 'INTERN')    # no radio: never offered as routing port
SAVE_TIMEOUT = 15.0


def routing_ports(port_cfgs: dict) -> dict:
    """ {port_id: (name, type)} of the ports that can carry a link (no Telnet), like gui/routing/port_model. """
    out = {}
    for port_id, cfg in sorted((port_cfgs or {}).items()):
        cfg = cfg or {}
        typ = str(cfg.get('parm_PortTyp', '')).upper()
        if typ in VIRTUAL_PORT_TYPES:
            continue
        out[int(port_id)] = (str(cfg.get('parm_PortName', '') or ''), typ)
    return out


def node_stations(stations: dict) -> list:
    return sorted(checks.clean_call(c) for c, cfg in (stations or {}).items()
                  if str((cfg or {}).get('stat_parm_cli', '')).upper() == 'NODE')


def node_call(routing: dict, nodes: list) -> str:
    """ Like core.routing.config.resolve_node_call: the configured node call if it is a NODE station,
    else the only NODE station, else ''. """
    wanted = checks.clean_call((routing or {}).get('node_call', ''))
    if wanted in nodes:
        return wanted
    if not wanted and len(nodes) == 1:
        return nodes[0]
    return ''


def _alias(value) -> str:
    from core.routing.config import norm_alias
    return norm_alias(value)


def check_alias(value, _state=None):
    raw = str(value or '').strip().upper()      # like config_check.validate: inner blanks are an error
    if raw and _alias(raw) != raw.lstrip('#'):
        return 'wz_err_nl_alias', (raw,)
    return None


def digis(value) -> list:
    return [checks.clean_call(c) for c in str(value or '').replace(',', ' ').split() if c.strip()]


def check_digis(value, _state=None):
    calls = digis(value)
    if len(calls) > MAX_DIGIS:
        return 'wz_err_nl_digis', (MAX_DIGIS,)
    for call in calls:
        if not checks.is_valid_call(call):
            return 'wz_err_call', (call,)
    return None


def _port_id(state):
    return checks.to_int(state.get('port_id'))


def build(routing: dict = None, port_cfgs: dict = None, stations: dict = None) -> Wizard:
    """
    routing: POPT_CFG.get_routing_cfg(); port_cfgs: POPT_CFG.get_port_CFGs(); stations: POPT_CFG.get_stat_CFGs().
    """
    routing = dict(routing or {})
    ports = routing_ports(port_cfgs)
    nodes = node_stations(stations)
    own_node = node_call(routing, nodes)
    links = [(checks.clean_call(lk.get('call')), checks.to_int(lk.get('port_id')))
             for lk in (routing.get('links') or []) if isinstance(lk, dict)]
    routing_on = bool(routing.get('enabled'))

    def is_axip(state):
        return ports.get(_port_id(state), ('', ''))[1] == 'AXIP'

    def start_check(_state):
        if not nodes:
            return [('', 'wz_err_nl_no_node', ())]
        if not own_node:
            return [('', 'wz_err_nl_node_unclear', (', '.join(nodes),))]
        return []

    def partner_check(state):
        call = checks.clean_call(state.get('call'))
        if call in nodes or call == own_node:
            return [('call', 'wz_err_nl_own', (call,))]
        return []

    def port_check(state):
        if not ports:
            return [('', 'wz_err_nl_no_port', ())]
        port_id = _port_id(state)
        if port_id not in ports:
            return [('port_id', 'wz_err_required', ())]
        if (checks.clean_call(state.get('call')), port_id) in links:
            return [('port_id', 'wz_err_nl_exists', (checks.clean_call(state.get('call')), port_id))]
        return []

    def port_choices(_state):
        return [Choice(pid, f'{pid}: {name} ({typ})') for pid, (name, typ) in sorted(ports.items())]

    steps = [
        Step('start', 'wz_nl_start_title', help_key='wz_nl_start_help', image='network', icon='network',
             check=start_check, fields=[
                 Field('node_info', KIND_INFO, 'wz_nl_node_info', visible=lambda s: bool(own_node),
                       info_args=lambda s: (own_node,)),
                 Field('no_node', KIND_INFO, 'wz_nl_no_node_info', visible=lambda s: not own_node),
                 Field('routing_off', KIND_INFO, 'wz_nl_routing_off_info', visible=lambda s: not routing_on),
                 Field('more', KIND_INFO, 'wz_note_nl_more'),
             ]),
        Step('partner', 'wz_nl_partner_title', help_key='wz_nl_partner_help', image='station', icon='station',
             check=partner_check, fields=[
                 Field('call', KIND_TEXT, 'wz_nl_call', help_key='wz_nl_call_hint', required=True,
                       check=checks.check_call, width=12),
                 Field('alias', KIND_TEXT, 'wz_nl_alias', help_key='wz_nl_alias_hint', check=check_alias, width=8),
                 Field('info', KIND_TEXT, 'wz_nl_info', help_key='wz_nl_info_hint', width=30),
             ]),
        Step('typ', 'wz_nl_type_title', help_key='wz_nl_type_help', icon='network', fields=[
            Field('typ', KIND_CHOICE, 'wz_nl_type', default=DEFAULT_TYPE, choices=[
                Choice('N', 'wz_nl_type_N', 'wz_nl_type_N_help', icon='network'),
                Choice('N-', 'wz_nl_type_Nminus', 'wz_nl_type_Nminus_help', icon='station'),
                Choice('I', 'wz_nl_type_I', 'wz_nl_type_I_help', icon='internet'),
                Choice('F', 'wz_nl_type_F', 'wz_nl_type_F_help', icon='port'),
            ]),
        ]),
        Step('port', 'wz_nl_port_title', help_key='wz_nl_port_help', icon='port', check=port_check, fields=[
            Field('port_id', KIND_CHOICE, 'wz_nl_port', choices=port_choices,
                  default=lambda s: next(iter(sorted(ports)), 0), visible=lambda s: bool(ports), width=30),
            Field('no_port', KIND_INFO, 'wz_nl_no_port_info', visible=lambda s: not ports),
            Field('axip_ip', KIND_TEXT, 'wz_nl_axip_ip', help_key='wz_nl_axip_ip_hint', check=checks.check_host,
                  visible=is_axip, width=24),
            Field('axip_port', KIND_TEXT, 'wz_nl_axip_port', check=checks.check_port_number, visible=is_axip,
                  width=8),
            Field('digis', KIND_TEXT, 'wz_nl_digis', help_key='wz_nl_digis_hint', check=check_digis, width=20),
            # radio rule: both only in the preview radio block
            Field('link_on', KIND_BOOL, 'wz_nl_link_on', sends=True),
            Field('routing_on', KIND_BOOL, 'wz_nl_routing_on', sends=True, visible=lambda s: not routing_on),
        ]),
    ]

    def _plan(state):
        return plan(state, own_node)

    def _notes(state):
        return notes(state, routing_on, is_axip(state))

    wizard = Wizard(WIZARD_ID, 'wz_nl_title', steps, _plan, apply, icon='network', needs_core=True, notes=_notes)
    wizard.routing = routing
    wizard.node = own_node
    return wizard


def build_link(state: dict) -> dict:
    from core.routing.config import normalize_link
    axip_ip = str(state.get('axip_ip', '') or '').strip()
    return normalize_link(dict(
        call=checks.clean_call(state.get('call')), alias=_alias(state.get('alias', '')),
        typ=state.get('typ', DEFAULT_TYPE), port_id=_port_id(state) or 0, digis=digis(state.get('digis')),
        enabled=bool(state.get('link_on')),          # radio rule
        axip_ip=axip_ip, axip_port=(checks.to_int(state.get('axip_port')) or 0) if axip_ip else 0,
        info=str(state.get('info', '') or '').strip(),
    ))


def plan(state: dict, own_node: str = '') -> list:
    via = ' '.join(digis(state.get('digis')))
    alias = _alias(state.get('alias', ''))
    partner = checks.clean_call(state.get('call'))
    changes = [
        Change('netrom', 'wz_ch_nl_partner', new=f'{alias}:{partner}' if alias else partner),
        Change('netrom', 'wz_ch_nl_type', new=state.get('typ', DEFAULT_TYPE)),
        Change('netrom', 'wz_ch_nl_port', new=f"{_port_id(state)}" + (f' via {via}' if via else '')),
    ]
    if str(state.get('axip_ip', '') or '').strip():
        changes.append(Change('netrom', 'wz_ch_nl_axip', new=f"{state.get('axip_ip')}:{state.get('axip_port', '')}"))
    changes.append(Change('netrom', 'wz_ch_nl_node', new=own_node))
    changes.append(Change('netrom', 'wz_ch_nl_link_on', new='✔' if state.get('link_on') else '✖'))
    return changes


def notes(state: dict, routing_on: bool = False, axip: bool = False) -> list:
    ret = [Note('wz_note_nl_radio', icon='warn', radio=True)]
    if not routing_on:
        ret.append(Note('wz_note_nl_routing_off', icon='info', radio=True))
    if axip and not str(state.get('axip_ip', '') or '').strip():
        ret.append(Note('wz_note_nl_axip_empty', icon='info'))
    return ret


def _backup() -> str:
    from cfg.cfg_backup import make_backup
    return make_backup(tag='wizard-netrom')


def new_routing(routing: dict, state: dict, own_node: str) -> dict:
    """ The routing config after the wizard: one link more, routing on only when ticked. """
    from core.routing.config import normalize_routing_cfg
    new = normalize_routing_cfg(dict(routing or {}))
    new.pop('migrated_from', None)
    new['links'].append(build_link(state))
    if state.get('routing_on'):
        new['enabled'] = True
        if not new.get('node_call') and own_node:
            new['node_call'] = own_node
    return new


def _save_poll(work, timeout: float, lang: int = 0, clock=time.monotonic):
    """ Runs work() in a thread (the engine waits up to 2 s for its reload); poll() for the done page. """
    box = {}

    def run():
        try:
            box['res'] = work()
        except Exception as ex:
            box['err'] = ex
    th = threading.Thread(target=run, name='wizard-netrom-save', daemon=True)
    th.start()
    deadline = clock() + timeout

    def poll():
        if th.is_alive():
            if clock() >= deadline:
                return False, 'wz_res_nl_slow', ()
            return None
        if 'err' in box:
            err = box['err']
            text = problem_text(getattr(err, 'problems', None), lang) or str(err) or repr(err)
            return False, 'wz_res_nl_fail', (text,)
        return True, 'wz_res_nl_active', ()
    poll.thread = th
    return poll


def problem_text(problems, lang: int = 0) -> str:
    """ Errors of core.routing.config_check.validate as one line (texts of the routing window). """
    from core.routing.config_check import ERROR
    from fnc.str_fnc import get_strTab
    out = []
    for p in problems or ():
        if p.level != ERROR:
            continue
        try:
            text = p.text(lambda k: get_strTab(k, lang, warning=False))
        except Exception:
            text = p.key
        out.append(f'{p.where}: {text}')
    return '; '.join(out)


def apply(state: dict, ctx=None) -> list:
    """
    ctx: dict with cfg (POPT_CFG), admin (RoutingAdmin of the running engine or None), backup (fnc or None),
    node (own node call), save_timeout, lang (language of error texts).
    """
    ctx = ctx or {}
    cfg = ctx.get('cfg')
    if cfg is None:
        from cfg.popt_config import POPT_CFG as cfg
    results = []
    routing = cfg.get_routing_cfg()
    link = build_link(state)
    if link is None:
        return [ApplyResult(False, 'wz_err_call', (state.get('call', ''),))]
    if any(checks.clean_call(lk.get('call')) == link['call'] and checks.to_int(lk.get('port_id')) == link['port_id']
           for lk in routing.get('links', []) or []):
        return [ApplyResult(False, 'wz_err_nl_exists', (link['call'], link['port_id']))]
    backup = ctx.get('backup', _backup)
    if backup is not None:
        where = backup()
        if where:
            results.append(ApplyResult(True, 'wz_res_backup', (where,)))
    new = new_routing(routing, state, ctx.get('node', ''))
    admin = ctx.get('admin')
    label = (link['call'], link['typ'], link['port_id'])
    if admin is None:
        from core.routing.config_check import validate, has_errors
        problems = validate(new)
        if has_errors(problems):
            return results + [ApplyResult(False, 'wz_res_nl_fail', (problem_text(problems, ctx.get('lang', 0)),))]
        cfg.set_routing_cfg(new)
        # in the background (R28 S1): the GUI does not wait for the disk; fakes without request_save: synchronous
        saver = getattr(cfg, 'request_save', None)
        saver() if callable(saver) else cfg.save_MAIN_CFG_to_file()
        results.append(ApplyResult(True, 'wz_res_nl_saved', label))
        results.append(ApplyResult(True, 'wz_res_nl_next_start'))
        return results
    res = ApplyResult(True, 'wz_res_nl_saved', label)
    res.poll = _save_poll(lambda: admin.apply_config(new, base=routing), ctx.get('save_timeout', SAVE_TIMEOUT),
                          ctx.get('lang', 0))
    results.append(res)
    results.append(ApplyResult(True, 'wz_res_nl_on' if link['enabled'] else 'wz_res_nl_off'))
    return results
