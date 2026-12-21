"""
Wizard W3 'set up a beacon' (DEV-Wizard, plan §5 W3). Tk-free.

Steps: port -> own call (stations of the port) -> destination + via -> text (with $-variables as in the
beacon settings, byte counter, length <= 256 bytes as BeaconTask sends it) -> interval (10/20/30/60 min).

Radio rule: the beacon is saved with is_enabled False. Only the preview switch 'switch the beacon on now'
(a sends-field, never on by default) saves it enabled. The global beacon switch (gui_cfg_beacon) is not
touched; a note says so when it is off.

Apply: backup of the config, the beacon is appended to POPT_CFG beacon tasks (set_Beacon_tasks +
save_MAIN_CFG_to_file), then the core rebuilds its beacon tasks (popt_handler.reinit_beacon_task).
Existing beacons are not changed.
"""
from __future__ import annotations
import datetime

from core.wizard import checks
from core.wizard.model import (ApplyResult, Change, Choice, Field, Note, Step, Wizard,
                               KIND_BOOL, KIND_CHOICE, KIND_INFO, KIND_MEMO, KIND_TEXT)

WIZARD_ID = 'beacon'

MAX_TEXT_BYTES = 256            # BeaconTask sends text.encode()[:256]
MAX_VIAS = 8                    # AX.25 address field
INTERVALS = ('10', '20', '30', '60')     # minutes; plan: not under 10 minutes (band plan, courtesy)
DEFAULT_INTERVAL = '30'
DEST_SUGGESTIONS = ('BEACON', 'ID', 'CQ', 'QST')
DEFAULT_DEST = 'BEACON'
# $-variables that make sense in a beacon (cli/StringVARS.py marks them '- Bake')
TEXT_VARS = ('$ver', '$date', '$time', '$uptime', '$portNr', '$parmPacLen', '$parmMaxFrame')


def _port_id(state):
    return checks.to_int(state.get('port_id'))


def port_calls(port_cfgs: dict, port_id, all_calls) -> list:
    """ Own calls of the port (parm_StationCalls); all own stations when the port has none. """
    cfg = (port_cfgs or {}).get(port_id) or {}
    calls = [checks.clean_call(c) for c in (cfg.get('parm_StationCalls') or []) if c]
    calls = [c for c in calls if c in all_calls] or list(all_calls)
    return sorted(dict.fromkeys(calls))


def vias(value) -> list:
    return [checks.clean_call(c) for c in str(value or '').replace(',', ' ').split() if c.strip()]


def check_vias(value, _state=None):
    calls = vias(value)
    if len(calls) > MAX_VIAS:
        return 'wz_err_bw_vias', (MAX_VIAS,)
    for call in calls:
        if not checks.is_valid_call(call):
            return 'wz_err_call', (call,)
    return None


def expand_text(text: str, port_id=0, now=None, ver=None) -> str:
    """ The text as the beacon will look (as far as known without a running core): $ver, $date, $time and
    $portNr are filled in, other variables stay. Line ends as BeaconTask sends them (\\r). """
    from fnc.str_fnc import zeilenumbruch_lines
    if ver is None:
        from cfg.constant import VER as ver
    now = now or datetime.datetime.now()
    text = zeilenumbruch_lines(str(text or ''))
    if '$' in text:
        text = (text.replace('$ver', f'PoPT {ver}')
                .replace('$date', now.strftime('%d.%m.%Y'))
                .replace('$time', now.strftime('%H:%M:%S'))
                .replace('$portNr', str(port_id)))
    return text.replace('\n', '\r')


def text_bytes(text: str, port_id=0) -> int:
    return len(expand_text(text, port_id).encode('UTF-8', 'ignore'))


def _check_text(value, state):
    if not str(value or '').strip():
        return 'wz_err_required', ()
    size = text_bytes(value, _port_id(state) or 0)
    if size > MAX_TEXT_BYTES:
        return 'wz_err_bw_text_long', (size, MAX_TEXT_BYTES)
    return None


def _default_text(state):
    call = checks.clean_call(state.get('own_call', ''))
    return f'{call} - $ver' if call else '$ver'      # $ver = 'PoPT 2.x'


def same_beacon(state: dict, beacons: list):
    """ Index of an existing beacon with the same port, own call and destination, else None. """
    key = (_port_id(state), checks.clean_call(state.get('own_call')), checks.clean_call(state.get('dest_call')))
    for i, beacon in enumerate(beacons or []):
        other = (checks.to_int(beacon.get('port_id')), checks.clean_call(beacon.get('own_call')),
                 checks.clean_call(beacon.get('dest_call')))
        if other == key:
            return i
    return None


def build(port_cfgs: dict = None, stations=None, beacons=None, beacon_switch: bool = True,
          settings_open=None) -> Wizard:
    """
    port_cfgs: {port_id: cfg} (POPT_CFG.get_port_CFGs()); stations: own calls (POPT_CFG.get_stat_CFG_keys());
    beacons: POPT_CFG.get_Beacon_tasks(); beacon_switch: gui_cfg_beacon;
    settings_open: fnc() -> True while a settings window is open (its 'save' would drop the new beacon).
    """
    port_cfgs = dict(port_cfgs or {})
    all_calls = sorted({checks.clean_call(c) for c in (stations or []) if c and checks.clean_call(c) != 'NOCALL'})
    beacons = list(beacons or [])
    port_ids = sorted(port_cfgs)

    def port_choices(_state):
        return [Choice(pid, f"{pid}: {(port_cfgs.get(pid) or {}).get('parm_PortName', '')}") for pid in port_ids]

    def default_port(_state):
        for pid in port_ids:   # first port with an own station, else the first port
            if (port_cfgs.get(pid) or {}).get('parm_StationCalls'):
                return pid
        return port_ids[0] if port_ids else 0

    def call_choices(state):
        return [Choice(c, c) for c in port_calls(port_cfgs, _port_id(state), all_calls)]

    def default_call(state):
        calls = port_calls(port_cfgs, _port_id(state), all_calls)
        return calls[0] if calls else ''

    def port_check(state):
        if not port_ids:
            return [('', 'wz_err_bw_no_port', ())]
        if _port_id(state) not in port_cfgs:
            return [('port_id', 'wz_err_required', ())]
        return []

    def call_check(state):
        if not all_calls:
            return [('', 'wz_err_bw_no_station', ())]
        return []

    steps = [
        Step('port', 'wz_bw_port_title', help_key='wz_bw_port_help', image='beacon', icon='port',
             check=port_check, fields=[
                 Field('port_id', KIND_CHOICE, 'wz_bw_port', choices=port_choices, default=default_port,
                       visible=lambda s: bool(port_ids)),
                 Field('no_port', KIND_INFO, 'wz_bw_no_port_info', visible=lambda s: not port_ids),
             ]),
        Step('call', 'wz_bw_call_title', help_key='wz_bw_call_help', image='station', icon='station',
             check=call_check, fields=[
                 Field('own_call', KIND_CHOICE, 'wz_bw_own_call', choices=call_choices, default=default_call,
                       visible=lambda s: bool(all_calls)),
                 Field('no_call', KIND_INFO, 'wz_bw_no_station_info', visible=lambda s: not all_calls),
             ]),
        Step('dest', 'wz_bw_dest_title', help_key='wz_bw_dest_help', icon='beacon', fields=[
            Field('dest_call', KIND_TEXT, 'wz_bw_dest', help_key='wz_bw_dest_hint', required=True,
                  check=checks.check_call, default=DEFAULT_DEST, width=10,
                  choices=[Choice(c, c) for c in DEST_SUGGESTIONS]),
            Field('via', KIND_TEXT, 'wz_bw_via', help_key='wz_bw_via_hint', check=check_vias, default='',
                  width=30),
        ]),
        Step('text', 'wz_bw_text_title', help_key='wz_bw_text_help', icon='text', fields=[
            Field('text', KIND_MEMO, 'wz_bw_text', help_key='wz_bw_text_hint', required=True,
                  check=_check_text, default=_default_text, width=60, max_len=MAX_TEXT_BYTES,
                  count=lambda v, s: text_bytes(v, _port_id(s) or 0)),
            Field('text_vars', KIND_INFO, 'wz_bw_text_vars'),
        ]),
        Step('interval', 'wz_bw_interval_title', help_key='wz_bw_interval_help', image='clock', icon='clock',
             fields=[
                 Field('interval', KIND_CHOICE, 'wz_bw_interval', default=DEFAULT_INTERVAL, width=30,
                       choices=[Choice(i, 'wz_bw_min_' + i) for i in INTERVALS]),
                 # radio rule: the beacon is only switched on when the user ticks it in the preview
                 Field('enable_now', KIND_BOOL, 'wz_bw_enable_now', sends=True),
             ]),
    ]

    def _notes(state):
        return notes(state, beacons, beacon_switch, settings_open)

    wizard = Wizard(WIZARD_ID, 'wz_bw_title', steps, plan, apply, icon='beacon', needs_core=True, notes=_notes)
    wizard.port_cfgs = port_cfgs
    return wizard


def plan(state: dict) -> list:
    port_id = _port_id(state)
    via = ' '.join(vias(state.get('via')))
    return [
        Change('beacon', 'wz_ch_bw_port', new=port_id),
        Change('beacon', 'wz_ch_bw_from_to', new=f"{checks.clean_call(state.get('own_call'))} > "
                                                 f"{checks.clean_call(state.get('dest_call'))}"
                                                 + (f' via {via}' if via else '')),
        Change('beacon', 'wz_ch_bw_interval', new=state.get('interval', DEFAULT_INTERVAL)),
        Change('beacon', 'wz_ch_bw_text', new=expand_text(state.get('text', ''), port_id or 0).replace('\r', '\n'),
               args=(text_bytes(state.get('text', ''), port_id or 0), MAX_TEXT_BYTES)),
        Change('beacon', 'wz_ch_bw_state', new='✔' if state.get('enable_now') else '✖'),
    ]


def notes(state: dict, beacons=None, beacon_switch: bool = True, settings_open=None) -> list:
    ret = [Note('wz_note_bw_radio', icon='warn', radio=True)]
    if not beacon_switch:
        ret.append(Note('wz_note_bw_switch_off', icon='warn'))
    if same_beacon(state, beacons or []) is not None:
        ret.append(Note('wz_note_bw_same', icon='info'))
    if '$' in expand_text(state.get('text', '')):
        ret.append(Note('wz_note_bw_vars', icon='info'))
    if callable(settings_open) and settings_open():
        ret.append(Note('wz_note_bw_settings_open', icon='warn'))
    return ret


def build_beacon_cfg(state: dict, new_cfg: dict, new_schedule) -> dict:
    cfg = dict(new_cfg)
    cfg['port_id'] = _port_id(state) or 0
    cfg['is_enabled'] = bool(state.get('enable_now'))      # radio rule
    cfg['typ'] = 'Text'
    cfg['own_call'] = checks.clean_call(state.get('own_call'))
    cfg['dest_call'] = checks.clean_call(state.get('dest_call'))
    cfg['via_calls'] = vias(state.get('via'))
    cfg['text'] = str(state.get('text', '')).replace('\r\n', '\n').strip('\n')
    cfg['text_filename'] = ''
    cfg['scheduler_cfg'] = dict(new_schedule(intervall=checks.to_int(state.get('interval')) or 30))
    return cfg


def _backup() -> str:
    from cfg.cfg_backup import make_backup
    return make_backup(tag='wizard-beacon')


def apply(state: dict, ctx=None) -> list:
    """
    ctx: dict with cfg (POPT_CFG), popt_handler (core, may be None: the beacon starts with PoPT),
    new_beacon_cfg (getNew_BEACON_cfg), new_schedule (getNew_schedule_config), backup (fnc or None).
    """
    ctx = ctx or {}
    cfg = ctx.get('cfg')
    if cfg is None:
        from cfg.popt_config import POPT_CFG as cfg
    new_cfg = ctx.get('new_beacon_cfg')
    if new_cfg is None:
        from cfg.default_config import getNew_BEACON_cfg as new_cfg
    new_schedule = ctx.get('new_schedule')
    if new_schedule is None:
        from schedule.popt_sched import getNew_schedule_config as new_schedule
    results = []
    backup = ctx.get('backup', _backup)
    if backup is not None:
        where = backup()
        if where:
            results.append(ApplyResult(True, 'wz_res_backup', (where,)))
    beacon = build_beacon_cfg(state, new_cfg(), new_schedule)
    tasks = list(cfg.get_Beacon_tasks())
    tasks.append(beacon)
    cfg.set_Beacon_tasks(tasks)
    # in the background (R28 S1): the GUI does not wait for the disk; fakes without request_save: synchronous
    saver = getattr(cfg, 'request_save', None)
    saver() if callable(saver) else cfg.save_MAIN_CFG_to_file()
    results.append(ApplyResult(True, 'wz_res_bw_saved', (beacon['own_call'], beacon['dest_call'],
                                                         beacon['port_id'])))
    popt_handler = ctx.get('popt_handler')
    if popt_handler is not None:
        try:
            popt_handler.reinit_beacon_task()
        except Exception as ex:
            results.append(ApplyResult(False, 'wz_apply_error', (repr(ex),)))
            return results
    if beacon['is_enabled']:
        results.append(ApplyResult(True, 'wz_res_bw_on', (beacon['scheduler_cfg'].get('repeat_min', 30),)))
    else:
        results.append(ApplyResult(True, 'wz_res_bw_off'))
    return results
