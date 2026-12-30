"""
Wizard W7 'add a forward partner' (DEV-Wizard, plan §5 W7). Tk-free.

Steps: partner (call of the other BBS, e.g. MD2BBS-8, and its hierarchical address) -> way (port, digipeaters or
the AXIP address on an AXIP port) -> software of the partner (sets the forward protocol and the binary mode) ->
what goes over this partner (private mail, bulletins all/none) -> preview. The mailbox itself must be set up
first (W9); routing lists, connect script, S&F password and timeouts stay in the BBS settings.

Radio rule: a forward is a connect on air. The new partner never calls out by itself: noConnect on and no
scheduled forward, unless the user ticks 'PoPT calls the partner' in the preview (a sends-field, never on by
default): then noConnect is off (the BBS calls when mail waits, DEV-BBS BBS-8) and reverseFWD adds a call every
30 min. Without the tick the partner can forward to us (incoming), and the sysop starts an outgoing forward by hand
('FWD now') or switches it on in the BBS settings later. auto_conn (main switch of the automatic calls) is not
touched; when it is off, the preview says so.

Save: like W9 (BS1b) - read-modify-write of the BBS config with only the new partner added, then BBS.apply_cfg of
the running BBS or bbs_cfg_check.apply_offline. The checks are the ones of the BBS settings
(bbs_cfg_check.check_partner), so wizard and settings window never disagree.
"""
from __future__ import annotations

import copy

from core.wizard import checks
from core.wizard.bbs_wizard import configured, error_text
from core.wizard.model import (ApplyResult, Change, Choice, Field, Note, Step, Wizard,
                               KIND_BOOL, KIND_CHOICE, KIND_INFO, KIND_TEXT)
from core.wizard.netrom_wizard import routing_ports

WIZARD_ID = 'fwd'
SCHEDULE_MIN = 30           # plan §5 W7: template 'every 30 min'
SW_POPT, SW_FBB, SW_BCM, SW_OTHER = 'popt', 'fbb', 'openbcm', 'other'
# software of the partner -> (fwd_mode, bin_mode); AUTO picks FBB when the partner's SID has F (bbs_fwd_w0rli)
SOFTWARE = {SW_POPT: ('AUTO', True), SW_FBB: ('FBB', True), SW_BCM: ('AUTO', False), SW_OTHER: ('AUTO', False)}
BL_ALL, BL_NONE = 'all', 'none'
AXIP = 'AXIP'


def partner_key(call) -> str:
    """ key of the partner in fwd_bbs_cfg: the base call (bbs_cfg_check.check_partner) """
    return checks.clean_call(call).split('-')[0]


def _port_id(state):
    return checks.to_int(state.get('port'))


def _vias(state) -> list:
    return [v.upper() for v in str(state.get('via', '') or '').replace(',', ' ').split()]


def _bbs_check():
    from bbs import bbs_cfg_check
    return bbs_cfg_check


def new_partner(state: dict) -> dict:
    """ The partner entry from the answers: factory partner (getNew_BBS_FWD_cfg) + the wizard fields. """
    from cfg.default_config import getNew_BBS_FWD_cfg
    from schedule.popt_sched import getNew_schedule_config
    entry = copy.deepcopy(getNew_BBS_FWD_cfg())
    for field in _bbs_check().RUNTIME_PARTNER_FIELDS:
        entry.pop(field, None)
    fwd_mode, bin_mode = SOFTWARE.get(state.get('software'), SOFTWARE[SW_POPT])
    connect = bool(state.get('connect'))
    entry.update(
        dest_call=checks.clean_call(state.get('dest_call')),
        regio=_bbs_check().check_regio(state.get('regio', ''))[0],
        port_id=_port_id(state),
        via_calls=_vias(state),
        axip_add=(str(state.get('axip_host', '') or '').strip(), checks.to_int(state.get('axip_port')) or 0),
        fwd_mode=fwd_mode,
        bin_mode=bin_mode,
        pn_fwd=bool(state.get('pn_fwd', True)),
        bl_fwd=state.get('bl', BL_ALL) == BL_ALL,
        # radio rule: calls out only with the tick in the preview
        noConnect=not connect,
        reverseFWD=connect,
        scheduler_cfg=getNew_schedule_config(intervall=SCHEDULE_MIN),
    )
    return entry


def new_bbs_cfg(bbs_cfg: dict, state: dict) -> dict:
    """ Read-modify-write: only the new partner is added. """
    new = copy.deepcopy(bbs_cfg or {})
    partners = new.setdefault('fwd_bbs_cfg', {})
    partners.pop('NOCALL', None)                # old placeholder of the settings window
    partners[partner_key(state.get('dest_call'))] = new_partner(state)
    return new


def _own_calls(bbs_cfg: dict, stations: dict) -> list:
    return [checks.clean_call(bbs_cfg.get('user', ''))] + [checks.clean_call(c) for c in stations]


def _errors_for(fields, errors) -> list:
    """ bbs_cfg_check errors [(field, key, value)] of these fields as wizard errors [(field, key, args)] """
    return [(f, k, (v,)) for f, k, v in errors if f in fields]


def build(bbs_cfg: dict = None, port_cfgs: dict = None, stations: dict = None, settings_open=None) -> Wizard:
    """
    bbs_cfg: POPT_CFG.get_BBS_cfg(); port_cfgs: POPT_CFG.get_port_CFGs(); stations: POPT_CFG.get_stat_CFGs();
    settings_open: fnc() -> True while a settings window is open.
    """
    bbs_cfg = dict(bbs_cfg or {})
    port_cfgs = dict(port_cfgs or {})
    stations = dict(stations or {})
    ports = routing_ports(port_cfgs)            # radio and AXIP, never Telnet/INTERN
    partners = {c for c, p in (bbs_cfg.get('fwd_bbs_cfg') or {}).items() if c != 'NOCALL' and isinstance(p, dict)}
    own = _own_calls(bbs_cfg, stations)
    port_types = {pid: typ for pid, (_name, typ) in ports.items()}

    def is_axip(state):
        return port_types.get(_port_id(state)) == AXIP

    def partner_check(state):
        if not configured(bbs_cfg):
            return [('', 'wz_err_fw_no_bbs', ())]
        call = checks.clean_call(state.get('dest_call'))
        if partner_key(call) in partners:
            return [('dest_call', 'wz_err_fw_exists', (partner_key(call),))]
        errors, _warn = _bbs_check().check_partner(partner_key(call), new_partner(state), port_types, own)
        out = [('dest_call', 'wz_err_fw_own', ()) if k == 'bbs_err_partner_own' else (f, k, a)
               for f, k, a in _errors_for(('dest_call',), errors)]     # short text: the field shows the call
        if not out and not _bbs_check().check_regio(state.get('regio', ''))[0]:
            out.append(('regio', 'wz_err_fw_regio_needed', ()))
        return out

    def way_check(state):
        if not ports:
            return [('', 'wz_err_bb_no_port', ())]
        errors, _warn = _bbs_check().check_partner(partner_key(state.get('dest_call')), new_partner(state),
                                                   port_types, own)
        out = _errors_for(('port_id', 'via_calls'), errors)
        if is_axip(state):
            out += [('axip_host' if 'host' in k else 'axip_port', k, (v,))
                    for f, k, v in errors if f == 'axip_add']
        return out

    def port_choices(_state):
        return [Choice(pid, f'{pid}: {name} ({typ})') for pid, (name, typ) in sorted(ports.items())]

    steps = [
        Step('partner', 'wz_fw_partner_title', help_key='wz_fw_partner_help', image='mail', icon='forward',
             check=partner_check, fields=[
                 Field('dest_call', KIND_TEXT, 'wz_fw_call', help_key='wz_fw_call_hint', required=True,
                       check=checks.check_call, width=12),
                 Field('regio', KIND_TEXT, 'wz_fw_regio', help_key='wz_bb_regio_hint', required=True,
                       check=_regio_check, width=20),
                 Field('regio_info', KIND_INFO, 'wz_fw_regio_info'),
             ]),
        Step('way', 'wz_fw_way_title', help_key='wz_fw_way_help', icon='port', check=way_check, fields=[
            Field('port', KIND_CHOICE, 'wz_fw_port', choices=port_choices,
                  default=lambda s: next(iter(sorted(ports)), None)),
            Field('via', KIND_TEXT, 'wz_fw_via', help_key='wz_fw_via_hint', width=24,
                  visible=lambda s: not is_axip(s)),
            Field('axip_host', KIND_TEXT, 'wz_host', help_key='wz_fw_axip_hint', required=True, width=24,
                  check=checks.check_host, visible=is_axip),
            Field('axip_port', KIND_TEXT, 'wz_udp_port', required=True, width=8, default='10093',
                  check=checks.check_port_number, visible=is_axip),
        ]),
        Step('software', 'wz_fw_sw_title', help_key='wz_fw_sw_help', icon='forward', fields=[
            Field('software', KIND_CHOICE, 'wz_fw_sw', default=SW_POPT, choices=[
                Choice(SW_POPT, 'wz_fw_sw_popt', 'wz_fw_sw_popt_help', icon='mail'),
                Choice(SW_FBB, 'wz_fw_sw_fbb', 'wz_fw_sw_fbb_help', icon='mail'),
                Choice(SW_BCM, 'wz_fw_sw_bcm', 'wz_fw_sw_bcm_help', icon='mail'),
                Choice(SW_OTHER, 'wz_fw_sw_other', 'wz_fw_sw_other_help', icon='mail'),
            ]),
        ]),
        Step('what', 'wz_fw_what_title', help_key='wz_fw_what_help', icon='mail', fields=[
            Field('pn_fwd', KIND_BOOL, 'wz_fw_pn', default=True),
            Field('bl', KIND_CHOICE, 'wz_fw_bl', default=BL_ALL,
                  choices=[Choice(BL_ALL, 'wz_fw_bl_all'), Choice(BL_NONE, 'wz_fw_bl_none')]),
            Field('what_info', KIND_INFO, 'wz_fw_what_info'),
            # radio rule: the partner is only called out with this tick in the preview
            Field('connect', KIND_BOOL, 'wz_fw_connect', sends=True, default=False),
        ]),
    ]

    def _plan(state):
        return plan(state, port_cfgs)

    def _notes(state):
        return notes(state, bbs_cfg, settings_open)

    wizard = Wizard(WIZARD_ID, 'wz_fw_title', steps, _plan, apply, icon='forward', needs_core=True, notes=_notes)
    wizard.bbs_cfg = bbs_cfg
    return wizard


def _regio_check(value, _state=None):
    regio, key = _bbs_check().check_regio(value)
    return (key, (regio,)) if key else None


def _yes_no(value) -> str:
    return '✔' if value else '✖'


def address(state: dict) -> str:
    regio = _bbs_check().check_regio(state.get('regio', ''))[0]
    call = checks.clean_call(state.get('dest_call'))
    return f'{call}.{regio}' if regio else call


def way_text(state: dict, port_cfgs: dict) -> str:
    entry = new_partner(state)
    pid = entry['port_id']
    name = str((port_cfgs.get(pid) or {}).get('parm_PortName', '') or '')
    typ = str((port_cfgs.get(pid) or {}).get('parm_PortTyp', '') or '').upper()
    if typ == AXIP:
        return f'{pid}: {name} → {entry["axip_add"][0]}:{entry["axip_add"][1]}'
    via = ' via ' + ' '.join(entry['via_calls']) if entry['via_calls'] else ''
    return f'{pid}: {name}{via}'


def plan(state: dict, port_cfgs: dict = None) -> list:
    entry = new_partner(state)
    return [
        Change('bbs', 'wz_ch_fw_partner', new=address(state)),
        Change('bbs', 'wz_ch_fw_way', new=way_text(state, port_cfgs or {})),
        Change('bbs', 'wz_ch_fw_mode', new=f"{entry['fwd_mode']}, Bin {_yes_no(entry['bin_mode'])}"),
        Change('bbs', 'wz_ch_fw_pn', new=_yes_no(entry['pn_fwd'])),
        Change('bbs', 'wz_ch_fw_bl', new=_yes_no(entry['bl_fwd'])),
        Change('bbs', 'wz_ch_fw_connect', new=_yes_no(not entry['noConnect']), args=(SCHEDULE_MIN,),
               sends=not entry['noConnect']),
    ]


def notes(state: dict, bbs_cfg: dict = None, settings_open=None) -> list:
    bbs_cfg = bbs_cfg or {}
    ret = [Note('wz_note_fw_radio', (SCHEDULE_MIN,), icon='info', radio=True)]
    if not bbs_cfg.get('enable_fwd', True):
        ret.append(Note('wz_note_fw_pms', icon='warn'))
    elif state.get('connect') and not bbs_cfg.get('auto_conn', True):
        ret.append(Note('wz_note_fw_auto_conn_off', icon='info', radio=True))
    ret.append(Note('wz_note_fw_more', icon='info'))
    if callable(settings_open) and settings_open():
        ret.append(Note('wz_note_rn_settings_open', icon='warn'))
    return ret


def _backup() -> str:
    from cfg.cfg_backup import make_backup
    return make_backup(tag='wizard-fwd')


def apply(state: dict, ctx=None) -> list:
    """
    ctx: dict with cfg (POPT_CFG), bbs (the running BBS or None: then apply_offline), backup (fnc or None),
    lang (language of error texts).
    """
    ctx = ctx or {}
    cfg = ctx.get('cfg')
    if cfg is None:
        from cfg.popt_config import POPT_CFG as cfg
    bbs_cfg = cfg.get_BBS_cfg()
    if not configured(bbs_cfg):
        return [ApplyResult(False, 'wz_err_fw_no_bbs')]
    key = partner_key(state.get('dest_call'))
    if key in (bbs_cfg.get('fwd_bbs_cfg') or {}):
        return [ApplyResult(False, 'wz_err_fw_exists', (key,))]
    results = []
    backup = ctx.get('backup', _backup)
    if backup is not None:
        where = backup()
        if where:
            results.append(ApplyResult(True, 'wz_res_backup', (where,)))
    new = new_bbs_cfg(bbs_cfg, state)
    bbs = ctx.get('bbs')
    if bbs is not None:
        ok, errors, pending = bbs.apply_cfg(new, way='wizard')          # the audit of the sharing switches
    else:
        ok, errors, pending = _bbs_check().apply_offline(new, cfg, way='wizard')
    if not ok:
        return results + [ApplyResult(False, 'wz_res_bb_fail', (error_text(errors, ctx.get('lang', 0)),))]
    results.append(ApplyResult(True, 'wz_res_fw_saved', (address(state),)))
    if bbs is None:
        results.append(ApplyResult(True, 'wz_res_bb_next_start'))
    elif pending:
        results.append(ApplyResult(True, 'wz_res_bb_pending'))
    results.append(ApplyResult(True, 'wz_res_fw_connect_on' if state.get('connect') else 'wz_res_fw_connect_off',
                               (SCHEDULE_MIN,)))
    return results
