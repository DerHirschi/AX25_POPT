"""
Wizard W9 'set up the mailbox' (DEV-Wizard, plan §5 W9, agreed with DEV-BBS: BBS>PLAN-WIZARD-1). Tk-free.

Steps: kind (only a mailbox for me = PMS, enable_fwd off / mailbox with forward to other BBS) -> BBS call (an
existing BOX station or a new one, e.g. MD1ABC-8; the sysop call) -> hierarchical address (regio, needed with
forward, checked by bbs.bbs_cfg_check.check_regio) -> ports (radio/AXIP ports where the BBS station listens;
Telnet ports carry their station in the port settings and are not offered) -> preview. No login step: every
user sets the own login password with 'A PW' (one sentence in the preview). The done page offers the BBS
settings and the forward partner wizard (W7).

Radio rule: the BBS answers connects to its call on the chosen ports and sends nothing by itself. Forward
connects (auto_conn, the main switch of the automatic forward calls, factory on since R42 Block A) are never
switched on here and normally left alone: new partners (W7) never call out without their own tick. Only when forward
goes on here (it was off), auto_conn is on and a partner already would call by itself (noConnect off: it is called
when mail waits, with reverseFWD also by schedule; DEV-BBS BBS-8), auto_conn is set off, so it is not dialled before
the sysop switches it on in the BBS settings. Incoming forward and 'FWD now' work with auto_conn off.

Save (BBS>PLAN-WIZARD-1, BS1b): first the station (CLI type BOX) and the port assignment, then the BBS config
through BBS.apply_cfg(cfg) of the running BBS (checks, set, save, reinit once no forward runs) or, without a
running BBS (DB init failed), bbs_cfg_check.apply_offline (check and save, takes effect after a restart).
Read-modify-write: every key the wizard does not ask for stays as it is (partners, l4_hint_sent ...).
"""
from __future__ import annotations

import copy

from core.wizard import checks
from core.wizard.model import (ApplyResult, Change, Choice, Field, Note, Step, Wizard,
                               KIND_CHOICE, KIND_INFO, KIND_LIST, KIND_TEXT)
from core.wizard.netrom_wizard import routing_ports
from core.wizard.node_wizard import new_port_cfgs, new_station, station_ports, suggest_call

WIZARD_ID = 'bbs'
NEW = 'new'
KIND_PMS, KIND_FWD = 'pms', 'fwd'
BOX_SSID = 8


def box_stations(stations: dict) -> list:
    return sorted(checks.clean_call(c) for c, cfg in (stations or {}).items()
                  if str((cfg or {}).get('stat_parm_cli', '')).upper() == 'BOX')


def sysop_call(stations: dict) -> str:
    """ Base call of the first USER (sysop) station, '' without one. """
    users = sorted(checks.clean_call(c) for c, cfg in (stations or {}).items()
                   if str((cfg or {}).get('stat_parm_cli', '')).upper() == 'USER')
    return users[0].split('-')[0] if users else ''


def configured(bbs_cfg: dict) -> bool:
    user = checks.clean_call((bbs_cfg or {}).get('user', ''))
    return bool(user) and user != 'NOCALL'


def chosen_call(state: dict) -> str:
    if state.get('box') == NEW:
        return checks.clean_call(state.get('new_call'))
    return checks.clean_call(state.get('box'))


def norm_regio(value) -> str:
    from bbs.bbs_cfg_check import check_regio
    return check_regio(value)[0]


def check_regio(value, _state=None):
    from bbs.bbs_cfg_check import check_regio as bbs_check
    regio, key = bbs_check(value)
    return (key, (regio,)) if key else None


def address(state: dict) -> str:
    """ The full address as the BBS builds it: '<call>.<regio>', only the call without regio. """
    regio = norm_regio(state.get('regio', ''))
    call = chosen_call(state)
    return f'{call}.{regio}' if regio else call


def _ports(state) -> list:
    return sorted(checks.to_int(p) for p in (state.get('ports') or []) if checks.to_int(p) is not None)


def build(bbs_cfg: dict = None, port_cfgs: dict = None, stations: dict = None, settings_open=None) -> Wizard:
    """
    bbs_cfg: POPT_CFG.get_BBS_cfg(); port_cfgs: POPT_CFG.get_port_CFGs(); stations: POPT_CFG.get_stat_CFGs();
    settings_open: fnc() -> True while a settings window is open.
    """
    bbs_cfg = dict(bbs_cfg or {})
    port_cfgs = dict(port_cfgs or {})
    stations = dict(stations or {})
    ports = routing_ports(port_cfgs)            # radio and AXIP, never Telnet/INTERN
    boxes = box_stations(stations)
    others = {checks.clean_call(c) for c in stations} - set(boxes)
    cur_user = checks.clean_call(bbs_cfg.get('user', ''))
    current = cur_user if cur_user in boxes else (boxes[0] if boxes else NEW)
    cur_kind = KIND_FWD if configured(bbs_cfg) and bbs_cfg.get('enable_fwd', True) else KIND_PMS

    def box_choices(_state):
        return ([Choice(c, c, 'wz_bb_box_existing', icon='mail') for c in boxes] +
                [Choice(NEW, 'wz_bb_box_new', 'wz_bb_box_new_help', icon='station')])

    def box_check(state):
        out = []
        if state.get('box') != NEW:
            if chosen_call(state) not in boxes:
                out.append(('box', 'wz_err_required', ()))
        else:
            call = chosen_call(state)
            if call in boxes:
                out.append(('new_call', 'wz_err_bb_is_box', (call,)))
            elif call in others:
                out.append(('new_call', 'wz_err_bb_taken', (call,)))
        sysop = checks.clean_call(state.get('sysop'))
        if not out and sysop and sysop == chosen_call(state):
            out.append(('sysop', 'wz_err_bb_sysop_is_box', (sysop,)))
        return out

    def regio_check(state):
        if state.get('kind') == KIND_FWD and not norm_regio(state.get('regio', '')):
            return [('regio', 'wz_err_bb_regio_needed', ())]
        return []

    def port_choices(_state):
        return [Choice(pid, f'{pid}: {name} ({typ})') for pid, (name, typ) in sorted(ports.items())]

    def default_ports(state):
        have = [p for p in station_ports(port_cfgs, chosen_call(state)) if p in ports]
        return have or sorted(ports)

    def ports_check(state):
        if not ports:
            return [('', 'wz_err_bb_no_port', ())]
        if not [p for p in _ports(state) if p in ports]:
            return [('ports', 'wz_err_rn_ports', ())]
        return []

    steps = [
        Step('kind', 'wz_bb_kind_title', help_key='wz_bb_kind_help', image='mail', icon='mail', fields=[
            Field('kind', KIND_CHOICE, 'wz_bb_kind', default=cur_kind, choices=[
                Choice(KIND_PMS, 'wz_bb_kind_pms', 'wz_bb_kind_pms_help', icon='mail'),
                Choice(KIND_FWD, 'wz_bb_kind_fwd', 'wz_bb_kind_fwd_help', icon='forward'),
            ]),
        ]),
        Step('box', 'wz_bb_box_title', help_key='wz_bb_box_help', icon='mail', check=box_check, fields=[
            Field('box', KIND_CHOICE, 'wz_bb_box', choices=box_choices, default=current),
            Field('new_call', KIND_TEXT, 'wz_bb_new_call', help_key='wz_bb_new_call_hint', required=True,
                  check=checks.check_call, default=suggest_call(stations, BOX_SSID), width=12,
                  visible=lambda s: s.get('box') == NEW),
            Field('sysop', KIND_TEXT, 'wz_bb_sysop', help_key='wz_bb_sysop_hint', required=True,
                  check=checks.check_call, width=12,
                  default=checks.clean_call(bbs_cfg.get('sysop')) or sysop_call(stations)),
        ]),
        Step('regio', 'wz_bb_regio_title', help_key='wz_bb_regio_help', icon='forward', check=regio_check,
             fields=[
                 Field('regio', KIND_TEXT, 'wz_bb_regio', help_key='wz_bb_regio_hint', check=check_regio,
                       width=20, default=str(bbs_cfg.get('regio') or '')),
                 Field('regio_info', KIND_INFO, 'wz_bb_regio_info'),
             ]),
        Step('ports', 'wz_bb_ports_title', help_key='wz_bb_ports_help', icon='port', check=ports_check, fields=[
            Field('ports', KIND_LIST, 'wz_rn_ports', choices=port_choices, default=default_ports),
            Field('ports_info', KIND_INFO, 'wz_bb_ports_info'),
        ]),
    ]

    def _plan(state):
        return plan(state, bbs_cfg, port_cfgs, boxes)

    def _notes(state):
        return notes(state, bbs_cfg, settings_open, stations, port_cfgs)

    wizard = Wizard(WIZARD_ID, 'wz_bb_title', steps, _plan, apply, icon='mail', needs_core=True, notes=_notes)
    wizard.bbs_cfg = bbs_cfg
    return wizard


def _fwd_switched_on(state: dict, bbs_cfg: dict) -> bool:
    was_on = configured(bbs_cfg) and bool(bbs_cfg.get('enable_fwd', True))
    return state.get('kind') == KIND_FWD and not was_on


def calling_partners(bbs_cfg: dict) -> list:
    """ Partners that the BBS calls by itself (noConnect off), DEV-BBS BBS-8. """
    return sorted(c for c, p in ((bbs_cfg or {}).get('fwd_bbs_cfg') or {}).items()
                  if c != 'NOCALL' and isinstance(p, dict) and not p.get('noConnect', False))


def guards_auto_conn(state: dict, bbs_cfg: dict) -> bool:
    """ True: forward goes on here while auto_conn is on and partners would be called -> auto_conn off """
    return _fwd_switched_on(state, bbs_cfg) and bool(bbs_cfg.get('auto_conn')) and bool(calling_partners(bbs_cfg))


def plan(state: dict, bbs_cfg: dict = None, port_cfgs: dict = None, boxes=()) -> list:
    bbs_cfg = bbs_cfg or {}
    call = chosen_call(state)
    before = station_ports(port_cfgs, call)
    after = _ports(state)
    old_user = checks.clean_call(bbs_cfg.get('user', ''))
    old_regio = str(bbs_cfg.get('regio') or '')
    regio = norm_regio(state.get('regio', ''))
    sysop = checks.clean_call(state.get('sysop'))
    old_sysop = checks.clean_call(bbs_cfg.get('sysop'))
    kind = 'BBS + Forward' if state.get('kind') == KIND_FWD else 'PMS'
    out = []
    if call not in boxes:
        out.append(Change('station', 'wz_ch_bb_station_new', new=call))
    out.append(Change('bbs', 'wz_ch_bb_kind', new=kind))
    out.append(Change('bbs', 'wz_ch_bb_call', new=call,
                      old=old_user if old_user not in ('', 'NOCALL', call) else ''))
    out.append(Change('bbs', 'wz_ch_bb_sysop', new=sysop, old=old_sysop if old_sysop != sysop else ''))
    out.append(Change('bbs', 'wz_ch_bb_regio', new=regio or '–', old=old_regio if old_regio != regio else ''))
    out.append(Change('bbs', 'wz_ch_bb_address', new=address(state)))
    out.append(Change('bbs', 'wz_ch_bb_ports', new=', '.join(str(p) for p in after),
                      old=', '.join(str(p) for p in before) if before != after else ''))
    if guards_auto_conn(state, bbs_cfg):
        out.append(Change('bbs', 'wz_ch_bb_auto_conn_off', new='✖', old='✔'))
    return out


def node_on_ports(state: dict, stations: dict = None, port_cfgs: dict = None) -> list:
    """ R66 gap list 2: node stations that listen on a port the mailbox gets (both answer there, each on its own
    call); the mailbox call itself as a node is the setup check's hint (wz_ck_box_is_node) """
    chosen = set(_ports(state))
    box = chosen_call(state)
    out = []
    for call, cfg in sorted((stations or {}).items()):
        call = checks.clean_call(call)
        if str((cfg or {}).get('stat_parm_cli', '')).upper() != 'NODE' or call == box:
            continue
        if chosen & set(station_ports(port_cfgs or {}, call)):
            out.append(call)
    return out


def notes(state: dict, bbs_cfg: dict = None, settings_open=None, stations: dict = None,
          port_cfgs: dict = None) -> list:
    bbs_cfg = bbs_cfg or {}
    ret = [Note('wz_note_bb_radio', icon='info', radio=True)]
    if state.get('kind') == KIND_FWD:
        if not (bbs_cfg.get('fwd_bbs_cfg') or {}):
            ret.append(Note('wz_note_bb_no_partner', icon='info'))
        elif guards_auto_conn(state, bbs_cfg):
            ret.append(Note('wz_note_bb_auto_conn', (', '.join(calling_partners(bbs_cfg)),), icon='warn', radio=True))
    ret.append(Note('wz_note_bb_login', icon='info'))
    nodes = node_on_ports(state, stations, port_cfgs)
    if nodes:
        ret.append(Note('wz_note_bb_node_ports', (', '.join(nodes), chosen_call(state)), icon='info'))
    # R66 gap list 3/4: references only (mail server: POP3/NNTP/SMTP in the BBS settings; signatures in PMS/BBS)
    ret.append(Note('wz_note_bb_mailsrv', icon='info'))
    ret.append(Note('wz_note_bb_signatures', icon='info'))
    if callable(settings_open) and settings_open():
        ret.append(Note('wz_note_rn_settings_open', icon='warn'))
    return ret


def new_bbs_cfg(bbs_cfg: dict, state: dict) -> dict:
    """ Read-modify-write: only the fields of the wizard change. """
    new = copy.deepcopy(bbs_cfg or {})
    if guards_auto_conn(state, bbs_cfg or {}):
        new['auto_conn'] = False                # radio rule: partners are not dialled before the sysop wants it
    new['user'] = chosen_call(state)
    new['sysop'] = checks.clean_call(state.get('sysop'))
    new['regio'] = norm_regio(state.get('regio', ''))
    new['enable_fwd'] = state.get('kind') == KIND_FWD
    return new


def error_text(errors, lang: int = 0) -> str:
    """ Errors of bbs_cfg_check [(field, key, value)] as one line (texts of the BBS settings). """
    from fnc.str_fnc import get_strTab
    out = []
    for field, key, value in errors or ():
        text = get_strTab(key, lang, warning=False)
        try:
            text = text.format(value) if '{}' in text else text
        except (IndexError, KeyError, ValueError):
            pass                                # a text with other placeholders: shown as it is
        out.append(f'{field}: {text}')
    return '; '.join(out) or '?'


def _backup() -> str:
    from cfg.cfg_backup import make_backup
    return make_backup(tag='wizard-bbs')


def apply(state: dict, ctx=None) -> list:
    """
    ctx: dict with cfg (POPT_CFG), bbs (the running BBS or None: then apply_offline), backup (fnc or None),
    lang (language of error texts).
    """
    from cfg.constant import CLI_TYP_BOX
    ctx = ctx or {}
    cfg = ctx.get('cfg')
    if cfg is None:
        from cfg.popt_config import POPT_CFG as cfg
    results = []
    call = chosen_call(state)
    if not checks.is_valid_call(call):
        return [ApplyResult(False, 'wz_err_call', (call,))]
    stations = cfg.get_stat_CFGs()
    boxes = box_stations(stations)
    if call not in boxes and call in {checks.clean_call(c) for c in stations}:
        return [ApplyResult(False, 'wz_err_bb_taken', (call,))]
    backup = ctx.get('backup', _backup)
    if backup is not None:
        where = backup()
        if where:
            results.append(ApplyResult(True, 'wz_res_backup', (where,)))
    # step 1: station (BOX) and port assignment
    if call not in boxes:
        if not cfg.set_stat_CFG_fm_conf(new_station(call, CLI_TYP_BOX)):
            return results + [ApplyResult(False, 'wz_res_bb_station_fail', (call,))]
        results.append(ApplyResult(True, 'wz_res_bb_station', (call,)))
    changed = new_port_cfgs(cfg.get_port_CFGs(), call, _ports(state))
    for pid, port_cfg in changed.items():
        if not cfg.set_port_CFG_fm_id(pid, port_cfg):
            return results + [ApplyResult(False, 'wz_res_port_fail', (pid,))]
    if changed:
        cfg.save_PORT_CFG_to_file()
    results.append(ApplyResult(True, 'wz_res_bb_ports', (', '.join(str(p) for p in _ports(state)),)))
    # step 2: the BBS config, one save path with the BBS settings (BS1b)
    new = new_bbs_cfg(cfg.get_BBS_cfg(), state)
    bbs = ctx.get('bbs')
    if bbs is not None:
        ok, errors, pending = bbs.apply_cfg(new, way='wizard')          # the audit of the sharing switches
    else:
        from bbs.bbs_cfg_check import apply_offline
        ok, errors, pending = apply_offline(new, cfg, way='wizard')
    if not ok:
        return results + [ApplyResult(False, 'wz_res_bb_fail', (error_text(errors, ctx.get('lang', 0)),))]
    results.append(ApplyResult(True, 'wz_res_bb_saved', (address(state),)))
    if bbs is None:
        results.append(ApplyResult(True, 'wz_res_bb_next_start'))
    elif pending:
        results.append(ApplyResult(True, 'wz_res_bb_pending'))
    if new.get('enable_fwd') and new.get('auto_conn'):
        results.append(ApplyResult(True, 'wz_res_bb_auto_conn_on'))
    elif new.get('enable_fwd'):
        results.append(ApplyResult(True, 'wz_res_bb_auto_conn_off'))
    return results
