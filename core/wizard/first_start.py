"""
Wizard W1 'first start' (DEV-Wizard S2, plan §5 W1): language, station, how PoPT reaches the
network, the first port. Replaces setup_wizard/wguiSetup_app.py; the station part is saved with
core.console_setup.save_setup() (the same function the console setup uses), the port with
POPT_CFG.set_port_CFG_fm_id(). Nothing is set before finish(); 'first setup done' only then.

Tk-free. Serial devices are listed with pyserial when it is there (a dependency of PoPT).
"""
from __future__ import annotations

from cfg.constant import LANG_IND
from core.wizard import checks
from core.wizard.model import (ApplyResult, Change, Choice, Field, Note, Step, Wizard, KIND_CALL,
                               KIND_CHOICE, KIND_INFO, KIND_LOCATOR, KIND_TEXT)

WIZARD_ID = 'first_start'

# 'how do you reach the network' -> port type, picture name
WAY_SERIAL = 'serial'
WAY_MODEM = 'modem'
WAY_AXIP = 'axip'
WAY_LATER = 'later'
PORT_TYPE = {WAY_SERIAL: 'KISSSER', WAY_MODEM: 'KISSTCP', WAY_AXIP: 'AXIP'}

LANG_NAMES = (
    ('DE', 'Deutsch'), ('EN', 'English'), ('NL', 'Nederlands'), ('FR', 'Français'), ('CZ', 'Čeština'),
    ('PL', 'Polski'), ('PT', 'Português'), ('IT', 'Italiano'), ('RU', 'Русский'), ('UA', 'Українська'),
    ('ESP', 'Español'),
)
BAUD_RATES = ('1200', '2400', '4800', '9600', '19200', '38400', '57600', '115200')
DEFAULT_MODEM_HOST = '127.0.0.1'
DEFAULT_MODEM_PORT = '8001'      # KISS TCP port of Direwolf (KISSPORT)
DEFAULT_AXIP_PORT = '10093'
DEFAULT_NAMES = {WAY_SERIAL: 'TNC', WAY_MODEM: 'Modem', WAY_AXIP: 'AXIP'}
# N131 M3: the GUI view (gui/gui_modules.PROFILE_ORDER, kept equal by tests/test_gui_modules_m3; the core does not
# import the GUI). Stored only in the GUI config (gui_main_parm 'gui_cfg_modules'), nothing in the core changes.
MODULE_PROFILES = (('term', 'port'), ('term_mail', 'mail'), ('sysop', 'network'), ('all', 'preview'))
MODULES_DEFAULT = 'all'            # no choice made: everything, as before (sketch 5)
MODULES_CFG_KEY = 'gui_cfg_modules'


def serial_devices() -> list:
    """ Device names pyserial finds (empty without pyserial or devices). """
    try:
        import serial.tools.list_ports
        return sorted(p.device for p in serial.tools.list_ports.comports())
    except Exception:
        return []


def _lang_choices(_state):
    return [Choice(LANG_IND[code], name) for code, name in LANG_NAMES if code in LANG_IND]


def _device_choices(_state):
    return [Choice(dev, dev) for dev in serial_devices()]


def _way(state):
    return state.get('way', WAY_LATER)


def _port_check(state):
    """ Step check of the port steps: a port name must be given (shown in the monitor). """
    key = _port_name_key(_way(state))
    if not str(state.get(key, '')).strip():
        return [(key, 'wz_err_required', ())]
    return []


def build_steps(themes=(), cur_theme='', cur_lang=1, cur_locator='', cur_qth='', has_ports=False) -> list:
    """ has_ports: a config with ports already (setup run again): no view step (sketch 5) """
    lang_default = cur_lang if cur_lang in LANG_IND.values() else LANG_IND['EN']
    return [
        Step('welcome', 'wz_fs_welcome_title', help_key='wz_fs_welcome_help', image='logo', icon='language',
             fields=[
                 Field('lang', KIND_CHOICE, 'wz_lang', choices=_lang_choices, default=lang_default),
                 Field('theme', KIND_CHOICE, 'wz_theme', gui_only=True,
                       choices=[Choice(t, t) for t in themes], default=cur_theme or (themes[0] if themes else '')),
             ]),
        Step('station', 'wz_fs_station_title', help_key='wz_fs_station_help', image='station', icon='station',
             fields=[
                 Field('call', KIND_CALL, 'wz_call', help_key='wz_call_help', required=True,
                       check=checks.check_call, width=10),
                 Field('name', KIND_TEXT, 'wz_name', check=checks.check_name, width=20),
                 Field('locator', KIND_LOCATOR, 'wz_locator', help_key='wz_locator_help',
                       check=checks.check_locator, default=cur_locator or '', width=10),
                 Field('qth', KIND_TEXT, 'wz_qth', default=cur_qth or '', width=20,
                       check=lambda v, s: checks.check_name(v, s, max_len=40)),
             ]),
        Step('modules', 'wz_fs_modules_title', help_key='wz_fs_modules_help', icon='preview',
             visible=lambda _s, skip=bool(has_ports): not skip,
             fields=[
                 Field('modules', KIND_CHOICE, 'wz_fs_modules', gui_only=True, default=MODULES_DEFAULT, choices=[
                     Choice(pid, 'prof_' + pid, f'prof_{pid}_help', icon=icon) for pid, icon in MODULE_PROFILES]),
             ]),
        Step('way', 'wz_fs_way_title', help_key='wz_fs_way_help', icon='network',
             fields=[
                 Field('way', KIND_CHOICE, 'wz_fs_way', default=WAY_MODEM, choices=[
                     Choice(WAY_SERIAL, 'wz_way_serial', 'wz_way_serial_help', icon='tnc'),
                     Choice(WAY_MODEM, 'wz_way_modem', 'wz_way_modem_help', icon='modem'),
                     Choice(WAY_AXIP, 'wz_way_axip', 'wz_way_axip_help', icon='internet'),
                     Choice(WAY_LATER, 'wz_way_later', 'wz_way_later_help', icon='later'),
                 ]),
             ]),
        Step('port_serial', 'wz_fs_serial_title', help_key='wz_fs_serial_help', image='tnc', icon='tnc',
             visible=lambda s: _way(s) == WAY_SERIAL, check=_port_check,
             fields=[
                 Field('serial_dev', KIND_TEXT, 'wz_serial_dev', help_key='wz_serial_dev_help', required=True,
                       choices=_device_choices, width=24),
                 Field('serial_baud', KIND_CHOICE, 'wz_serial_baud', default='9600',
                       choices=[Choice(b, b) for b in BAUD_RATES]),
                 Field('port_name', KIND_TEXT, 'wz_port_name', check=checks.check_name,
                       default=DEFAULT_NAMES[WAY_SERIAL], width=20),
             ]),
        Step('port_modem', 'wz_fs_modem_title', help_key='wz_fs_modem_help', image='modem', icon='modem',
             visible=lambda s: _way(s) == WAY_MODEM, check=_port_check,
             fields=[
                 Field('modem_host', KIND_TEXT, 'wz_host', help_key='wz_modem_host_help', required=True,
                       check=checks.check_host, default=DEFAULT_MODEM_HOST, width=24),
                 Field('modem_port', KIND_TEXT, 'wz_tcp_port', help_key='wz_modem_port_help', required=True,
                       check=checks.check_port_number, default=DEFAULT_MODEM_PORT, width=8),
                 Field('modem_note', KIND_INFO, 'wz_modem_note'),
                 Field('port_name_m', KIND_TEXT, 'wz_port_name', check=checks.check_name,
                       default=DEFAULT_NAMES[WAY_MODEM], width=20),
             ]),
        Step('port_axip', 'wz_fs_axip_title', help_key='wz_fs_axip_help', image='internet', icon='internet',
             visible=lambda s: _way(s) == WAY_AXIP, check=_port_check,
             fields=[
                 Field('axip_port', KIND_TEXT, 'wz_udp_port', help_key='wz_axip_port_help', required=True,
                       check=checks.check_port_number, default=DEFAULT_AXIP_PORT, width=8),
                 Field('axip_note', KIND_INFO, 'wz_axip_note'),
                 Field('port_name_a', KIND_TEXT, 'wz_port_name', check=checks.check_name,
                       default=DEFAULT_NAMES[WAY_AXIP], width=20),
             ]),
    ]


def _port_name_key(way: str) -> str:
    return {WAY_SERIAL: 'port_name', WAY_MODEM: 'port_name_m', WAY_AXIP: 'port_name_a'}.get(way, 'port_name')


def port_values(state: dict):
    """ (port type, (param1, param2), name, baud) of the chosen way, None for 'later'. """
    way = _way(state)
    if way not in PORT_TYPE:
        return None
    name = str(state.get(_port_name_key(way), '') or DEFAULT_NAMES[way]).strip()
    if way == WAY_SERIAL:
        baud = checks.to_int(state.get('serial_baud')) or 9600
        return PORT_TYPE[way], (str(state.get('serial_dev', '')).strip(), baud), name, baud
    if way == WAY_MODEM:
        return (PORT_TYPE[way], (str(state.get('modem_host', '')).strip(), checks.to_int(state.get('modem_port'))),
                name, 1200)
    return PORT_TYPE[way], ('0.0.0.0', checks.to_int(state.get('axip_port'))), name, 115200


def free_port_id(port_cfgs: dict, max_ports: int = 10):
    for port_id in range(max_ports):
        if port_id not in (port_cfgs or {}):
            return port_id
    return None


def build_port_cfg(state: dict, port_id: int, new_cfg: dict, existing: bool = False) -> dict:
    """ new_cfg: getNew_port_cfg(), or the config of the existing port with the same connection.
    Same keys as port_settings/model.collect() sets. existing=True (review R17b S1): the port keeps its
    stations (the call is only added if missing), its name, baud, multi-master and multicast settings
    (review R18 NIT). """
    from cfg.constant import KISSDEVICES
    typ, parm, name, baud = port_values(state)
    call = checks.clean_call(state.get('call'))
    cfg = dict(new_cfg)
    cfg['parm_PortNr'] = port_id
    cfg['parm_PortTyp'] = typ
    cfg['parm_PortParm'] = parm
    cfg['parm_kiss_is_on'] = typ in KISSDEVICES
    if not existing or not cfg.get('parm_PortName'):
        cfg['parm_PortName'] = name
    if not existing or not cfg.get('parm_baud'):
        cfg['parm_baud'] = baud
    if existing:
        calls = list(cfg.get('parm_StationCalls') or [])
        if call not in calls:
            calls.append(call)
        cfg['parm_StationCalls'] = calls
        return cfg
    from cfg.default_config import port_type_defaults
    cfg.update(port_type_defaults(typ))         # U2c B3: factory values of the type, only for a new port
    cfg['parm_kiss_multi_master'] = -1
    cfg['parm_axip_Multicast'] = False
    cfg['parm_StationCalls'] = [call]
    return cfg


def _lang_name(lang) -> str:
    for code, name in LANG_NAMES:
        if LANG_IND.get(code) == lang:
            return name
    return str(lang)


def plan(state: dict) -> list:
    changes = [
        Change('general', 'wz_ch_lang', new=_lang_name(state.get('lang'))),
        Change('station', 'wz_ch_call', new=checks.clean_call(state.get('call'))),
    ]
    for key, text_key in (('name', 'wz_ch_name'), ('locator', 'wz_ch_locator'), ('qth', 'wz_ch_qth')):
        value = state.get(key, '')
        if key == 'locator':
            value = checks.clean_locator(value)
        if str(value or '').strip():
            changes.append(Change('station', text_key, new=value))
    pid = modules_profile(state)
    if pid:
        changes.append(Change('general', 'wz_ch_mod_' + pid))
    port = port_values(state)
    if port is None:
        changes.append(Change('port', 'wz_ch_no_port'))
    else:
        typ, parm, name, _baud = port
        changes.append(Change('port', 'wz_ch_port', new=name, args=(typ, f'{parm[0]}:{parm[1]}')))
    return changes


def has_ports() -> bool:
    """ a config with ports already (setup run again): the first start skips the view step (N131 M3) """
    from cfg.popt_config import POPT_CFG
    try:
        return bool(POPT_CFG.get_port_CFGs())
    except Exception:
        return False


def modules_profile(state: dict) -> str:
    """ the view chosen ('' if the step was not shown or the value is unknown) """
    pid = state.get('modules')
    return pid if pid in dict(MODULE_PROFILES) else ''


def modules_value(pid: str) -> dict:
    """ the gui_cfg_modules value of a profile (equal to gui_modules.make_cfg(PROFILES[pid])) """
    return {'profile': pid, 'on': []}


def _backup_if_config() -> str:
    """ Copy of an existing config (setup run again after a cancel or with old data), else ''. """
    import os
    from cfg.constant import CFG_data_path, CFG_MAIN_data_file
    if not os.path.isfile(os.path.join(CFG_data_path, CFG_MAIN_data_file)):
        return ''
    from cfg.cfg_backup import make_backup
    return make_backup(tag='wizard')


def same_port_id(port_cfgs: dict, typ: str, parm: tuple):
    """ Id of a port with the same type and connection (setup run again): it is updated, not doubled. """
    for port_id, port_cfg in sorted((port_cfgs or {}).items()):
        other = tuple(port_cfg.get('parm_PortParm', ()) or ()) + ('', 0)
        if port_cfg.get('parm_PortTyp') == typ and other[1] == parm[1] and checks.same_host(other[0], parm[0]):
            return port_id
    return None


def notes(state: dict) -> list:
    """ Preview hints (review R17 S2/S3): what the new port does when PoPT starts. """
    way = _way(state)
    if way == WAY_SERIAL:
        return [Note('wz_note_kiss_init', icon='warn', radio=True)]
    if way == WAY_AXIP:
        return [Note('wz_note_axip_all', (state.get('axip_port', ''),), icon='warn')]
    if way == WAY_MODEM:
        return [Note('wz_note_modem', icon='info', radio=True)]
    return []


def apply(state: dict, ctx=None) -> list:
    """
    ctx: optional dict for tests: cfg (POPT_CFG), save_setup (console_setup.save_setup),
    new_port_cfg (getNew_port_cfg), backup (fnc() -> backup dir or '', None = no backup).

    Order (review R17 S1): backup of an existing config (cfg/cfg_backup.py), theme, then the station
    with save_setup() (writes the main config and sets 'first setup done'); the port only if the
    station was saved. A port with the same type and connection is updated instead of added again,
    so a second run never doubles it. Ports live in their own files: save_PORT_CFG_to_file().
    """
    ctx = ctx or {}
    cfg = ctx.get('cfg')
    if cfg is None:
        from cfg.popt_config import POPT_CFG as cfg
    save_setup = ctx.get('save_setup')
    if save_setup is None:
        from core.console_setup import save_setup
    new_port_cfg = ctx.get('new_port_cfg')
    if new_port_cfg is None:
        from cfg.default_config import getNew_port_cfg as new_port_cfg

    results = []
    call = checks.clean_call(state.get('call'))
    backup = ctx.get('backup', _backup_if_config)
    if backup is not None:
        where = backup()
        if where:
            results.append(ApplyResult(True, 'wz_res_backup', (where,)))
    theme = state.get('theme')
    old_theme = None
    if theme and hasattr(cfg, 'set_guiCFG_style_name'):
        # set before save_setup (it writes the main config); taken back if the station is not saved
        old_theme = cfg.get_guiCFG_style_name() if hasattr(cfg, 'get_guiCFG_style_name') else None
        cfg.set_guiCFG_style_name(str(theme))
    pid = modules_profile(state)
    old_gui = None
    if pid and hasattr(cfg, 'load_guiPARM_main') and hasattr(cfg, 'save_guiPARM_main'):
        # N131 M3: the GUI view, before save_setup like the theme (it writes the main config); taken back if the
        # station is not saved
        old_gui = dict(cfg.load_guiPARM_main() or {})
        cfg.save_guiPARM_main(dict(old_gui, **{MODULES_CFG_KEY: modules_value(pid)}))
    ok = save_setup(call, name=state.get('name', ''), locator=checks.clean_locator(state.get('locator', '')),
                    qth=state.get('qth', ''), lang=state.get('lang'))
    if not ok and old_gui is not None:
        cfg.save_guiPARM_main(old_gui)
    if not ok and old_theme is not None:
        cfg.set_guiCFG_style_name(old_theme)
    results.insert(0, ApplyResult(bool(ok), 'wz_res_station' if ok else 'wz_res_station_fail', (call,)))
    port = port_values(state)
    if not ok or port is None:
        return results
    port_cfgs = cfg.get_port_CFGs()
    port_id = same_port_id(port_cfgs, port[0], port[1])
    base = dict(port_cfgs[port_id]) if port_id is not None else new_port_cfg()
    if port_id is None:
        port_id = free_port_id(port_cfgs)
    if port_id is None:
        results.append(ApplyResult(False, 'wz_res_no_port_id'))
        return results
    port_cfg = build_port_cfg(state, port_id, base, existing=port_id in port_cfgs)
    if cfg.set_port_CFG_fm_id(port_id, port_cfg):
        cfg.save_PORT_CFG_to_file()
        results.append(ApplyResult(True, 'wz_res_port', (port_id, port_cfg['parm_PortName'])))
    else:
        results.append(ApplyResult(False, 'wz_res_port_fail', (port_id,)))
    return results


def build(themes=(), cur_theme='', cur_lang=None, cur_locator='', cur_qth='', has_ports=False) -> Wizard:
    """ The wizard description; current values come from the caller (no config read in here). """
    return Wizard(WIZARD_ID, 'wz_fs_title',
                  build_steps(themes, cur_theme, cur_lang if cur_lang is not None else LANG_IND['EN'],
                              cur_locator, cur_qth, has_ports),
                  plan, apply, icon='station', notes=notes)
