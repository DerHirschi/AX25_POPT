"""
Wizard W4 'set up APRS' (DEV-Wizard, plan §5 W4, agreed with DEV-APRS: APRS>PLAN-WIZARD-1/-2). Tk-free.

Steps: start (which parts: beacon, APRS-IS, I-Gate) -> station (APRS call, locator -> position) -> symbol
-> beacon (ports, path, interval, comment) -> APRS-IS (login call, passcode, filter radius, connect)
-> I-Gate (ports). Parts that were not chosen are skipped.

Beacon ports (R70 L2, audit R69, with DEV-APRS): the radio ports and 'I-NET' (APRS-IS, the stored form of
ax25aprs.aprs_port_id.beacon_ports) when APRS-IS is on, is set up in the same run or the call's beacon already
has it. The ports of the call's beacon are the start value, so a second run keeps I-NET. The I-Gate stays radio.

Radio rule: the APRS beacon is saved with be_enabled False and the I-Gate config is not touched, unless
the user ticks 'send the APRS beacon' / 'switch the I-Gate on' in the preview (sends-fields, never on by
default). IS->RF (internet to radio) is never offered: it stays as it is and is locked in the code anyway
(ax25aprs.aprs_constant.APRS_IGATE_IS_TO_RF_ALLOWED). The APRS-IS login (internet, not radio) is a normal
tick box in its step, off by default.

Passcode: written only through set_CFG_aprs_ais, shown masked, never in the preview, a log or an error
text. The wizard never computes or suggests one; if DEV-APRS offers ax25aprs passcode_matches(call, code),
a passcode that does not fit the call gives a warning in the preview.

Apply (same order as gui/aprs/guiAPRS_Settings/guiAPRS_Settings_Main._save_cfg, APRS>PLAN-WIZARD-2):
backup, ais.save_conf_to_file() (runtime first), read-modify-write of get_CFG_aprs_ais / get_CFG_aprs_igate
(only the wizard's keys change, DEV-APRS adds keys), save_MAIN_CFG_to_file(), ais.reinit() (beacon task,
tracer, I-Gate, digi, APRS-IS login).
"""
from __future__ import annotations

from core.wizard import checks
from core.wizard.model import (ApplyResult, Change, Choice, Field, Note, Probe, Step, Wizard,
                               KIND_BOOL, KIND_CHOICE, KIND_INFO, KIND_LIST, KIND_PASSWORD, KIND_TEXT)

WIZARD_ID = 'aprs'

PART_BEACON = 'beacon'
PART_IS = 'is'
PART_IGATE = 'igate'
PARTS = (PART_BEACON, PART_IS, PART_IGATE)
DEFAULT_PARTS = [PART_BEACON]

# (symbol as stored in be_symbol: table/overlay char + symbol char, icon) – APRS>PLAN-WIZARD-2
SYMBOLS = (
    ('/-', 'house'),        # house (QTH)
    ('/>', 'car'),          # car
    ('/#', 'digi'),         # digipeater
    ('/n', 'network'),      # node
    ('I&', 'igate'),        # I-Gate: alternate table '&' with overlay 'I'
)
DEFAULT_SYMBOL = '/-'

# path as be_via (space separated, be_wide stays 0); '' = direct, no digipeater
PATHS = ('', 'WIDE1-1', 'WIDE1-1 WIDE2-1')
DEFAULT_PATH = 'WIDE1-1'
INTERVALS = ('10', '20', '30', '60')     # minutes, not under 10 (like W3)
DEFAULT_INTERVAL = '30'
COMMENT_MAX = 40                         # ax25aprs.aprs_constant.APRS_POS_BEACON_COMMENT_MAX
RADII = ('25', '50', '100')              # km around the own position (APRS-IS filter r/lat/lon/km)
DEFAULT_RADIUS = '50'
RECEIVE_ONLY = '-1'                     # APRS-IS passcode for 'receive only' (no warning, a hint)
VIRTUAL_PORT_TYPES = ('TELNET', 'INTERN')    # no radio: no APRS beacon, no I-Gate there
INET_PORT = 'I-NET'                     # ax25aprs.aprs_constant.APRS_INET_PORT_ID: the APRS-IS 'port' of a beacon


def beacon_port_of(value):
    """ a beacon port in the stored form: int radio port, INET_PORT, or None """
    if str(value).strip() == INET_PORT:
        return INET_PORT
    port = checks.to_int(value)
    return port if port is not None and port >= 0 else None


def inet_offered(state: dict, ais_cfg: dict) -> bool:
    """ I-NET is a beacon port choice: APRS-IS on, set up in this run, or the call's beacon has it """
    if ais_cfg.get('ais_active') or has_part(state, PART_IS):
        return True
    return INET_PORT in _old_beacon_ports(state, ais_cfg)


def inet_will_run(state: dict, ais_cfg: dict) -> bool:
    """ APRS-IS is on after the apply (the tick of this run, else the stored switch) """
    return bool(state.get('is_active')) if has_part(state, PART_IS) else bool(ais_cfg.get('ais_active'))


def _old_beacon_ports(state: dict, ais_cfg: dict) -> list:
    beacon = (ais_cfg.get('aprs_beacons') or {}).get(checks.clean_call(state.get('aprs_call')))
    out = []
    for value in (beacon or {}).get('be_ports') or [] if isinstance(beacon, dict) else []:
        port = beacon_port_of(value)
        if port is not None and port not in out:
            out.append(port)
    return out


def _parts(state) -> list:
    value = state.get('parts') or []
    return [p for p in value if p in PARTS]


def has_part(state, part: str) -> bool:
    return part in _parts(state)


def radio_ports(port_cfgs: dict) -> list:
    out = []
    for pid, cfg in sorted((port_cfgs or {}).items()):
        if str((cfg or {}).get('parm_PortTyp', '')).upper() in VIRTUAL_PORT_TYPES:
            continue
        out.append(pid)
    return out


def position(locator: str):
    """ (lat, lon) of the middle of the locator square, None when it is not valid. """
    from fnc.loc_fnc import locator_to_coordinates
    loc = checks.clean_locator(locator)
    if checks.check_locator(loc):
        return None
    lat, lon = locator_to_coordinates(loc)
    if not lat and not lon:
        return None
    return float(lat), float(lon)


def is_filter(locator: str, radius) -> str:
    """ APRS-IS range filter around the own position, '' without a valid locator. """
    pos = position(locator)
    if pos is None:
        return ''
    return f'r/{pos[0]:.2f}/{pos[1]:.2f}/{checks.to_int(radius) or int(DEFAULT_RADIUS)}'


def check_passcode(value, _state=None):
    """ Form only: digits (APRS-IS passcodes are numbers, -1 = receive only). Never echoes the value. """
    text = str(value or '').strip()
    if text and not (text.isdigit() or text == RECEIVE_ONLY):
        return 'wz_err_aw_passcode', ()
    return None


def passcode_fits(call: str, code) -> bool | None:
    """ True/False from ax25aprs.aprs_passcode.passcode_matches (DEV-APRS, d8e8e772), None while that is
    missing (then no warning). True only means 'fits the call' (XOR hash, not unique). """
    try:
        from ax25aprs import aprs_passcode
        matches = aprs_passcode.passcode_matches
    except Exception:
        return None
    try:
        return bool(matches(call, code))
    except Exception:
        return None


def _check_comment(value, _state=None):
    text = str(value or '')
    if '\n' in text or '\r' in text or len(text) > COMMENT_MAX:
        return 'wz_err_text', (COMMENT_MAX,)
    return None


def build(ais_cfg: dict = None, igate_cfg: dict = None, port_cfgs: dict = None, stations=None,
          locator: str = '', settings_open=None) -> Wizard:
    """
    ais_cfg: POPT_CFG.get_CFG_aprs_ais(); igate_cfg: POPT_CFG.get_CFG_aprs_igate();
    port_cfgs: POPT_CFG.get_port_CFGs(); stations: own calls; locator: own locator (first start);
    settings_open: fnc() -> True while the APRS settings window is open (its 'save' would drop the changes).
    """
    ais_cfg = dict(ais_cfg or {})
    igate_cfg = dict(igate_cfg or {})
    port_cfgs = dict(port_cfgs or {})
    all_calls = sorted({checks.clean_call(c) for c in (stations or []) if c and checks.clean_call(c) != 'NOCALL'})
    ports = radio_ports(port_cfgs)
    own_loc = checks.clean_locator(ais_cfg.get('ais_loc') or locator or '')
    has_pass = bool(str(ais_cfg.get('ais_pass') or '').strip())

    def port_choices(_state):
        return [Choice(pid, f"{pid}: {(port_cfgs.get(pid) or {}).get('parm_PortName', '')}") for pid in ports]

    def be_port_choices(state):
        return port_choices(state) + ([Choice(INET_PORT, 'wz_aw_port_inet', icon='internet')]
                                      if inet_offered(state, ais_cfg) else [])

    def default_call(_state):
        call = checks.clean_call(ais_cfg.get('ais_call', ''))
        if call and call != 'NOCALL':
            return call
        return all_calls[0] if all_calls else ''

    def default_is_call(state):
        return checks.clean_call(state.get('aprs_call', '')) or default_call(state)

    def default_ports(state):
        old = [p for p in _old_beacon_ports(state, ais_cfg) if p in ports or p == INET_PORT]
        if old:
            return old
        return ([pid for pid in ports if (port_cfgs.get(pid) or {}).get('parm_StationCalls')] or list(ports[:1])
                or ([INET_PORT] if inet_offered(state, ais_cfg) else []))

    def igate_default_ports(_state):
        saved = [checks.to_int(p) for p in igate_cfg.get('igate_ports') or []]
        return [p for p in saved if p in ports] or list(ports)

    def ports_check(key):
        def check(state):
            if not ports and not (key == 'be_ports' and inet_offered(state, ais_cfg)):
                return [('', 'wz_err_aw_no_port', ())]
            if not state.get(key):
                return [(key, 'wz_err_aw_choose_port', ())]
            return []
        return check

    def is_probe(_state):
        from core.wizard import probes
        host = ais_cfg.get('ais_host') or ('', 0)
        try:
            name, port = host[0], host[1]
        except (TypeError, IndexError):
            name, port = '', 0
        return probes.tcp_reachable(name, port)

    steps = [
        Step('start', 'wz_aw_start_title', help_key='wz_aw_start_help', image='aprs', icon='aprs',
             fields=[
                 Field('parts', KIND_LIST, 'wz_aw_parts', default=list(DEFAULT_PARTS),
                       choices=[Choice(PART_BEACON, 'wz_aw_part_beacon', icon='beacon'),
                                Choice(PART_IS, 'wz_aw_part_is', icon='internet'),
                                Choice(PART_IGATE, 'wz_aw_part_igate', icon='igate')]),
                 Field('parts_info', KIND_INFO, 'wz_aw_parts_info'),
             ]),
        Step('station', 'wz_aw_station_title', help_key='wz_aw_station_help', image='station', icon='station',
             fields=[
                 Field('aprs_call', KIND_TEXT, 'wz_aw_call', help_key='wz_aw_call_hint', required=True,
                       check=checks.check_call, default=default_call, width=12,
                       choices=[Choice(c, c) for c in all_calls]),
                 Field('locator', KIND_TEXT, 'wz_aw_locator', help_key='wz_aw_locator_hint', required=True,
                       check=checks.check_locator, default=own_loc, width=10),
             ]),
        Step('symbol', 'wz_aw_symbol_title', help_key='wz_aw_symbol_help', icon='aprs', fields=[
            Field('symbol', KIND_CHOICE, 'wz_aw_symbol', default=DEFAULT_SYMBOL,
                  choices=[Choice(sym, 'wz_aw_sym_' + icon, icon=icon) for sym, icon in SYMBOLS]),
        ]),
        Step('beacon', 'wz_aw_beacon_title', help_key='wz_aw_beacon_help', image='beacon', icon='beacon',
             visible=lambda s: has_part(s, PART_BEACON), check=ports_check('be_ports'), fields=[
                 Field('be_ports', KIND_LIST, 'wz_aw_be_ports', choices=be_port_choices, default=default_ports),
                 Field('be_path', KIND_CHOICE, 'wz_aw_path', default=DEFAULT_PATH, width=34,
                       choices=[Choice(p, 'wz_aw_path_' + (p.replace(' ', '_').replace('-', '') or 'none'))
                                for p in PATHS]),
                 Field('be_interval', KIND_CHOICE, 'wz_aw_interval', default=DEFAULT_INTERVAL, width=34,
                       choices=[Choice(i, 'wz_bw_min_' + i) for i in INTERVALS]),
                 Field('be_comment', KIND_TEXT, 'wz_aw_comment', help_key='wz_aw_comment_hint',
                       check=_check_comment, default='', width=42, max_len=COMMENT_MAX,
                       count=lambda v, s: len(str(v or ''))),
                 # radio rule: the beacon only sends when the user ticks it in the preview
                 Field('enable_beacon', KIND_BOOL, 'wz_aw_enable_beacon', sends=True),
             ]),
        Step('is', 'wz_aw_is_title', help_key='wz_aw_is_help', image='internet', icon='internet',
             visible=lambda s: has_part(s, PART_IS),
             probes=[Probe('aprs_is', 'wz_aw_probe_is', is_probe, online=True)], fields=[
                 Field('is_call', KIND_TEXT, 'wz_aw_is_call', required=True, check=checks.check_call,
                       default=default_is_call, width=14),
                 Field('is_pass', KIND_PASSWORD, 'wz_aw_is_pass',
                       help_key='wz_aw_is_pass_keep' if has_pass else 'wz_aw_is_pass_hint',
                       check=check_passcode, default='', width=10),
                 Field('is_radius', KIND_CHOICE, 'wz_aw_is_radius', default=DEFAULT_RADIUS, width=22,
                       choices=[Choice(r, 'wz_aw_km_' + r) for r in RADII]),
                 Field('is_active', KIND_BOOL, 'wz_aw_is_active', help_key='wz_aw_is_active_hint',
                       default=bool(ais_cfg.get('ais_active'))),
             ]),
        Step('igate', 'wz_aw_igate_title', help_key='wz_aw_igate_help', image='igate', icon='igate',
             visible=lambda s: has_part(s, PART_IGATE), check=ports_check('igate_ports'), fields=[
                 Field('igate_ports', KIND_LIST, 'wz_aw_igate_ports', choices=port_choices,
                       default=igate_default_ports),
                 Field('igate_info', KIND_INFO, 'wz_aw_igate_info'),
                 Field('enable_igate', KIND_BOOL, 'wz_aw_enable_igate', sends=True),
             ]),
    ]

    def _plan(state):
        return plan(state, ais_cfg)

    def _notes(state):
        return notes(state, ais_cfg, igate_cfg, settings_open)

    wizard = Wizard(WIZARD_ID, 'wz_aw_title', steps, _plan, apply, icon='aprs', needs_core=True, notes=_notes)
    wizard.port_cfgs = port_cfgs
    return wizard


def _path_text(path: str) -> str:
    return ', '.join(path.split()) if path else '–'


def plan(state: dict, ais_cfg: dict = None) -> list:
    ais_cfg = ais_cfg or {}
    pos = position(state.get('locator', ''))
    call = checks.clean_call(state.get('aprs_call'))
    sym = str(state.get('symbol') or DEFAULT_SYMBOL)
    out = [
        Change('aprs', 'wz_ch_aw_call', new=call),
        Change('aprs', 'wz_ch_aw_pos', new=checks.clean_locator(state.get('locator')),
               args=((f'{pos[0]:.4f}', f'{pos[1]:.4f}') if pos else ('?', '?'))),
        Change('aprs', 'wz_ch_aw_symbol', new=sym),
    ]
    if has_part(state, PART_BEACON):
        out += [
            Change('aprs_beacon', 'wz_ch_aw_be_ports', new=', '.join(str(p) for p in state.get('be_ports') or [])),
            Change('aprs_beacon', 'wz_ch_aw_be_path', new=_path_text(str(state.get('be_path') or ''))),
            Change('aprs_beacon', 'wz_ch_bw_interval', new=state.get('be_interval', DEFAULT_INTERVAL)),
            Change('aprs_beacon', 'wz_ch_aw_comment', new=str(state.get('be_comment') or '')),
            Change('aprs_beacon', 'wz_ch_bw_state', new='✔' if state.get('enable_beacon') else '✖'),
        ]
    if has_part(state, PART_IS):
        new_pass = str(state.get('is_pass') or '').strip()
        old_pass = bool(str(ais_cfg.get('ais_pass') or '').strip())
        out += [
            Change('aprs_is', 'wz_ch_aw_is_call', new=checks.clean_call(state.get('is_call'))),
            # never the passcode itself (not even masked in the Change): only new / kept / none
            Change('aprs_is', 'wz_ch_aw_is_pass_new' if new_pass else
                   ('wz_ch_aw_is_pass_kept' if old_pass else 'wz_ch_aw_is_pass_none'),
                   new='••••' if new_pass or old_pass else '–'),
            Change('aprs_is', 'wz_ch_aw_is_filter', new=is_filter(state.get('locator', ''), state.get('is_radius'))),
            Change('aprs_is', 'wz_ch_aw_is_active', new='✔' if state.get('is_active') else '✖'),
        ]
    if has_part(state, PART_IGATE):
        out += [
            Change('igate', 'wz_ch_aw_igate', new=(', '.join(str(p) for p in state.get('igate_ports') or [])
                                                   if state.get('enable_igate') else '✖')),
            Change('igate', 'wz_ch_aw_is_to_rf', new='✖'),
        ]
    return out


def notes(state: dict, ais_cfg: dict = None, igate_cfg: dict = None, settings_open=None) -> list:
    ais_cfg, igate_cfg = ais_cfg or {}, igate_cfg or {}
    ret = []
    if has_part(state, PART_BEACON) or has_part(state, PART_IGATE):
        ret.append(Note('wz_note_aw_radio', icon='warn', radio=True))
    call = checks.clean_call(state.get('aprs_call'))
    if has_part(state, PART_BEACON) and call in (ais_cfg.get('aprs_beacons') or {}):
        ret.append(Note('wz_note_aw_beacon_replaced', (call,), icon='warn'))
    if has_part(state, PART_BEACON) and INET_PORT in [beacon_port_of(p) for p in state.get('be_ports') or []] \
            and not inet_will_run(state, ais_cfg):
        # R70 L2: the beacon on I-NET goes out only while APRS-IS is connected
        ret.append(Note('wz_note_aw_inet_off', icon='warn'))
    if has_part(state, PART_IS):
        code = str(state.get('is_pass') or '').strip()
        if code == RECEIVE_ONLY:
            ret.append(Note('wz_note_aw_no_pass', icon='info'))
        elif code and passcode_fits(checks.clean_call(state.get('is_call')), code) is False:
            ret.append(Note('wz_note_aw_passcode', icon='warn'))
        if not code and not str(ais_cfg.get('ais_pass') or '').strip():
            ret.append(Note('wz_note_aw_no_pass', icon='info'))
    if has_part(state, PART_IGATE):
        is_on = state.get('is_active') if has_part(state, PART_IS) else ais_cfg.get('ais_active')
        if state.get('enable_igate') and not is_on:
            ret.append(Note('wz_note_aw_igate_no_is', icon='warn'))
    if igate_cfg.get('igate_is_to_rf'):
        ret.append(Note('wz_note_aw_is_to_rf', icon='warn'))
    if callable(settings_open) and settings_open():
        ret.append(Note('wz_note_aw_settings_open', icon='warn'))
    return ret


def build_beacon_cfg(state: dict, new_cfg: dict, new_schedule) -> dict:
    cfg = dict(new_cfg)
    cfg['be_from'] = checks.clean_call(state.get('aprs_call'))
    cfg['be_symbol'] = str(state.get('symbol') or DEFAULT_SYMBOL)
    cfg['be_via'] = str(state.get('be_path') or '')
    cfg['be_wide'] = 0
    cfg['be_ports'] = []
    for value in state.get('be_ports') or []:
        port = beacon_port_of(value)
        if port is not None and port not in cfg['be_ports']:
            cfg['be_ports'].append(port)
    cfg['be_text'] = str(state.get('be_comment') or '')[:COMMENT_MAX]
    cfg['be_enabled'] = bool(state.get('enable_beacon'))      # radio rule
    cfg['be_scheduler_cfg'] = dict(new_schedule(intervall=checks.to_int(state.get('be_interval')) or 30))
    return cfg


def new_ais_cfg(state: dict, ais_cfg: dict, new_beacon, new_schedule) -> dict:
    """ read-modify-write: a copy of the current aprs_ais config with only the wizard's keys changed. """
    cfg = dict(ais_cfg)
    loc = checks.clean_locator(state.get('locator'))
    pos = position(loc)
    if pos is not None:
        cfg['ais_loc'] = loc
        cfg['ais_lat'], cfg['ais_lon'] = pos
    if has_part(state, PART_BEACON):
        beacons = dict(cfg.get('aprs_beacons') or {})
        beacon = build_beacon_cfg(state, new_beacon(), new_schedule)
        beacons[beacon['be_from']] = beacon
        cfg['aprs_beacons'] = beacons
    if has_part(state, PART_IS):
        cfg['ais_call'] = checks.clean_call(state.get('is_call'))
        code = str(state.get('is_pass') or '').strip()
        if code:
            cfg['ais_pass'] = code
        flt = is_filter(loc, state.get('is_radius'))
        if flt:
            cfg['ais_filter'] = flt
        cfg['ais_active'] = bool(state.get('is_active'))
    return cfg


def new_igate_cfg(state: dict, igate_cfg: dict) -> dict:
    """ Only with the preview tick: RF->IS on the chosen ports. IS->RF is never touched. """
    cfg = dict(igate_cfg)
    if has_part(state, PART_IGATE) and state.get('enable_igate'):
        cfg['igate_active'] = True
        cfg['igate_rf_to_is'] = True
        cfg['igate_ports'] = [checks.to_int(p) for p in state.get('igate_ports') or []
                              if checks.to_int(p) is not None]
    return cfg


def _backup() -> str:
    from cfg.cfg_backup import make_backup
    return make_backup(tag='wizard-aprs')


def apply(state: dict, ctx=None) -> list:
    """
    ctx: dict with cfg (POPT_CFG), ais (running APRS station, may be None: the settings take effect at the
    next start), new_beacon_cfg (getNew_APRS_beacon_cfg), new_schedule (getNew_schedule_config),
    backup (fnc or None).
    """
    ctx = ctx or {}
    cfg = ctx.get('cfg')
    if cfg is None:
        from cfg.popt_config import POPT_CFG as cfg
    new_beacon = ctx.get('new_beacon_cfg')
    if new_beacon is None:
        from cfg.default_config import getNew_APRS_beacon_cfg as new_beacon
    new_schedule = ctx.get('new_schedule')
    if new_schedule is None:
        from schedule.popt_sched import getNew_schedule_config as new_schedule
    ais = ctx.get('ais')
    results = []
    backup = ctx.get('backup', _backup)
    if backup is not None:
        where = backup()
        if where:
            results.append(ApplyResult(True, 'wz_res_backup', (where,)))
    if ais is not None:
        try:
            ais.save_conf_to_file()       # runtime first, like the APRS settings window
        except Exception as ex:
            results.append(ApplyResult(False, 'wz_apply_error', (repr(ex),)))
            return results
    ais_cfg = new_ais_cfg(state, cfg.get_CFG_aprs_ais(), new_beacon, new_schedule)
    cfg.set_CFG_aprs_ais(ais_cfg)
    old_igate = cfg.get_CFG_aprs_igate()
    igate = new_igate_cfg(state, old_igate)
    if igate != old_igate:
        cfg.set_CFG_aprs_igate(igate)
    # in the background (R28 S1): the GUI does not wait for the disk; fakes without request_save: synchronous
    saver = getattr(cfg, 'request_save', None)
    saver() if callable(saver) else cfg.save_MAIN_CFG_to_file()
    call = checks.clean_call(state.get('aprs_call'))
    results.append(ApplyResult(True, 'wz_res_aw_saved', (call,)))
    if ais is not None:
        try:
            ais.reinit()
        except Exception as ex:
            results.append(ApplyResult(False, 'wz_apply_error', (repr(ex),)))
            return results
    else:
        results.append(ApplyResult(True, 'wz_res_aw_next_start'))
    if has_part(state, PART_BEACON):
        results.append(ApplyResult(True, 'wz_res_aw_beacon_on' if state.get('enable_beacon') else 'wz_res_aw_beacon_off'))
    if has_part(state, PART_IGATE):
        results.append(ApplyResult(True, 'wz_res_aw_igate_on' if state.get('enable_igate') else 'wz_res_aw_igate_off'))
    return results
