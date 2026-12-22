"""
Wizard W2 'add a port' (DEV-Wizard, plan §5 W2). Tk-free.

Kinds: TNC on a serial port (KISS), sound card modem (KISS TCP, e.g. Direwolf), internet (AXIP),
Telnet access, Linux AX.25 interface. Only the basic fields are asked; everything else comes from
getNew_port_cfg() and stays changeable in the port settings.

Checks: the values (field checks), a clash with an existing PoPT port (same device, UDP/TCP port),
and local probes (core/wizard/probes.py, nothing sent on air). They run when the step is shown.

Radio rule: TNC, modem and kernel ports start at once only if the user ticks 'start now' in the
preview (a sends-field, never on by default); otherwise they open with the next start of PoPT.
AXIP and Telnet do not transmit on air and start at once.

Managed Dire Wolf (sound card modem, KOORDINATION GO after W7, API of DEV-Direwolf core/ext_process/direwolf_setup.py):
'let PoPT start Dire Wolf' adds a step for the program (found in PATH, never installed: only a hint), the sound card
and the PTT. PoPT writes the direwolf.conf (conf_mode 'popt'); the port gets parm_ext_instance and 127.0.0.1. The
instance only starts with PoPT (autostart) and now when the user ticks it in the preview (sends-field); without the
tick it is started later in the port settings and the port follows.

Link step (R42, radio kinds only): the factory values of the port are taken unless the user unticks
'factory values'; then TX confirmation (KISS TCP only: a managed Dire Wolf), T1 at most and the T1 random addition can be set.
The factory values are read from cfg/default_config.py (getNew_port_cfg + PORT_TYPE_DEFAULTS), the
limits from ax25/ax25_ports/port_limits.py, so the wizard follows when they change.

Apply: backup of the config, set_port_CFG_fm_id + save_PORT_CFG_to_file, then the port is started
by the core: PortManager.apply_port_cfg() where it exists (DEV-Core T2), else reinit_port() (for a
new port that is the plain init; no other port or connection is touched). The result carries a
poll function: the display asks it until the port runs or the time is up.
"""
from __future__ import annotations
import time

from cfg.constant import CLI_TYP_NODE, KISSDEVICES
from core.wizard import checks, probes
from core.wizard.first_start import BAUD_RATES, DEFAULT_MODEM_HOST, DEFAULT_MODEM_PORT, free_port_id, \
    serial_devices
from core.wizard.model import (ApplyResult, Change, Choice, Field, Note, Probe, ProbeResult, Step, Wizard,
                               KIND_BOOL, KIND_CHOICE, KIND_INFO, KIND_LIST, KIND_TEXT, PROBE_OK, PROBE_WARN)

WIZARD_ID = 'port'

KIND_SERIAL = 'serial'
KIND_MODEM = 'modem'
KIND_AXIP = 'axip'
KIND_TELNET = 'telnet'
KIND_KERNEL = 'kernel'
PORT_TYPE = {KIND_SERIAL: 'KISSSER', KIND_MODEM: 'KISSTCP', KIND_AXIP: 'AXIP', KIND_TELNET: 'TELNET',
             KIND_KERNEL: 'AX25KERNEL'}
DEFAULT_NAMES = {KIND_SERIAL: 'TNC', KIND_MODEM: 'Modem', KIND_AXIP: 'AXIP', KIND_TELNET: 'Telnet',
                 KIND_KERNEL: 'AX25'}
DEFAULT_AXIP_PORT = '10093'
DEFAULT_TELNET_BIND = '127.0.0.1'   # the safe choice; 0.0.0.0 only on purpose (note in the preview)
DEFAULT_KERNEL_IFACE = 'ax0'
LOCAL_BINDS = ('127.0.0.1', 'localhost', '::1')
RADIO_KINDS = (KIND_SERIAL, KIND_MODEM, KIND_KERNEL)
KISS_KINDS = (KIND_SERIAL, KIND_MODEM)
TXC_KINDS = (KIND_MODEM,)
PTT_NONE, PTT_SERIAL, PTT_CM108, PTT_GPIO = 'none', 'serial', 'cm108', 'gpio'
PTT_LINES = ('RTS', 'DTR')
DW_HOST = '127.0.0.1'
DW_MODEM = 1200                 # factory value of direwolf_conf.GEN_DEFAULTS (Lückenprüfung L4: now chosen here)
DW_ADEVICE = 'plughw:1,0'       # factory value of direwolf_conf.GEN_DEFAULTS     # a managed Dire Wolf sits behind a KISS TCP port only (direwolf_model)
TX_CONFIRM_MODES = ('off', 'ptt')
LINK_KEYS = ('parm_tx_confirm', 'parm_T1_max', 'parm_T1_jitter')
START_TIMEOUT = 15.0




def modem_choices(_state=None) -> list:
    """ Dire Wolf modems PoPT writes into the generated conf (direwolf_conf.MODEMS), label = baud """
    from core.ext_process import direwolf_conf as dwc
    return [Choice(str(m), f'{m} Bd') for m in dwc.MODEMS]

def ptt_choices(_state=None) -> list:
    """ PTT kinds of this system: GPIO only on Linux (Lücken-Audit P16, direwolf_conf.ptt_types) """
    from core.ext_process import direwolf_conf as dwc
    keys = {PTT_NONE: 'wz_pw_dw_ptt_none', PTT_SERIAL: 'wz_pw_dw_ptt_serial', PTT_CM108: 'wz_pw_dw_ptt_cm108',
            PTT_GPIO: 'wz_pw_dw_ptt_gpio'}
    offered = dwc.ptt_types()
    return [Choice(k, keys[k]) for k in (PTT_NONE, PTT_SERIAL, PTT_CM108, PTT_GPIO) if k in offered]

def _kind(state):
    return state.get('kind', KIND_MODEM)


def _addr(state):
    """ (port type, (param1, int param2), baud) of the chosen kind """
    kind = _kind(state)
    if kind == KIND_SERIAL:
        baud = checks.to_int(state.get('serial_baud')) or 9600
        return PORT_TYPE[kind], (str(state.get('serial_dev', '')).strip(), baud), baud
    if kind == KIND_MODEM:
        host = DW_HOST if managed_dw(state) else str(state.get('modem_host', '')).strip()
        return PORT_TYPE[kind], (host, checks.to_int(state.get('modem_port'))), 1200
    if kind == KIND_AXIP:
        return PORT_TYPE[kind], ('0.0.0.0', checks.to_int(state.get('axip_port'))), 115200
    if kind == KIND_TELNET:
        return PORT_TYPE[kind], (str(state.get('tn_bind', '')).strip(), checks.to_int(state.get('tn_port'))), 115200
    return PORT_TYPE[KIND_KERNEL], (str(state.get('kernel_iface', '')).strip(), 0), 1200


def is_radio(state) -> bool:
    """ True for kinds that can make PoPT transmit once the port runs (TNC, modem, kernel). """
    return _kind(state) in RADIO_KINDS


def link_factory(kind: str) -> dict:
    """ Factory values of the link keys for a new port of this kind (LINK_KEYS). """
    from cfg.default_config import getNew_port_cfg, port_type_defaults   # lazy (no import cycle)
    cfg = getNew_port_cfg()
    cfg.update(port_type_defaults(PORT_TYPE.get(kind, '')))
    return {key: cfg.get(key) for key in LINK_KEYS}


def link_limits(key: str) -> tuple:
    from ax25.ax25_ports.port_limits import PORT_LIMITS
    return PORT_LIMITS[key]


def _custom_link(state) -> bool:
    """ True when the user changes the link values (radio kinds, 'factory values' unticked) """
    return is_radio(state) and not state.get('link_factory', True)


def _range_check(key):
    def check(value, _state=None):
        low, high = link_limits(key)
        num = checks.to_int(value)
        if num is None or not low <= num <= high:
            return 'wz_err_pw_range', (low, high)
        return None
    return check


def link_values(state: dict) -> dict:
    """ {parm key: value} the new port gets for LINK_KEYS (factory values, or the user's) """
    kind = _kind(state)
    ret = link_factory(kind)
    if _custom_link(state):
        if kind in TXC_KINDS and state.get('tx_confirm') in TX_CONFIRM_MODES:
            ret['parm_tx_confirm'] = state.get('tx_confirm')
        for key, field in (('parm_T1_max', 't1_max'), ('parm_T1_jitter', 't1_jitter')):
            num = checks.to_int(state.get(field))
            if num is not None and _range_check(key)(num) is None:
                ret[key] = num
    if kind not in KISS_KINDS:
        ret['parm_tx_confirm'] = 'off'      # TX confirmation only exists on KISS ports
    return ret


def managed_dw(state) -> bool:
    """ True: sound card modem with a Dire Wolf started by PoPT """
    return _kind(state) == KIND_MODEM and bool(state.get('dw_managed'))


def dw_gen(state) -> dict:
    """ the WIZARD_GEN_KEYS of direwolf_setup.new_port_instance from the answers """
    ptt = state.get('dw_ptt') or PTT_NONE
    gen = dict(adevice=str(state.get('dw_adevice') or DW_ADEVICE).strip(), ptt_type=ptt)
    modem = checks.to_int(state.get('dw_modem'))
    gen['modem'] = DW_MODEM if modem is None else modem         # a wrong value is reported by check_gen
    if ptt in (PTT_SERIAL, PTT_CM108):
        gen['ptt_device'] = str(state.get('dw_ptt_device') or '').strip()
    if ptt == PTT_SERIAL:
        gen['ptt_line'] = state.get('dw_ptt_line') if state.get('dw_ptt_line') in PTT_LINES else 'RTS'
    if ptt == PTT_GPIO:
        gen['ptt_gpio'] = checks.to_int(state.get('dw_ptt_gpio'))
        if gen['ptt_gpio'] is None:
            gen['ptt_gpio'] = -1
    return gen


def dw_instance(state: dict, port_cfg: dict, check_files: bool = True):
    """ -> (instance cfg, errors [str]) through DEV-Direwolf's API; nothing is stored or started """
    from core.ext_process.direwolf_setup import new_port_instance
    return new_port_instance(port_cfg, str(state.get('dw_exe') or '').strip(),
                             autostart=bool(state.get('dw_start')), check_files=check_files, **dw_gen(state))


def port_conflict(state: dict, port_cfgs: dict):
    """ Id of an existing PoPT port that uses the same device / UDP port / TCP listen port, else None.
    KISS TCP clients to the same modem are no clash for the OS, but almost always a mistake: reported too. """
    typ, parm, _baud = _addr(state)
    for port_id, cfg in sorted((port_cfgs or {}).items()):
        other_typ = cfg.get('parm_PortTyp', '')
        other = tuple(cfg.get('parm_PortParm', ('', 0)) or ('', 0)) + ('', 0)
        if typ in ('AXIP',) and other_typ == 'AXIP' and other[1] == parm[1]:
            return port_id
        if typ == 'TELNET' and other_typ == 'TELNET' and other[1] == parm[1]:
            return port_id
        if typ == 'KISSSER' and other_typ == 'KISSSER' and other[0] == parm[0]:
            return port_id
        if typ == 'KISSTCP' and other_typ == 'KISSTCP' and other[1] == parm[1] \
                and checks.same_host(other[0], parm[0]):
            return port_id
        if typ == 'AX25KERNEL' and other_typ == 'AX25KERNEL' and other[0] == parm[0]:
            return port_id
    return None


def _conflict_check(port_cfgs):
    def check(state):
        port_id = port_conflict(state, port_cfgs)
        if port_id is not None:
            name = (port_cfgs.get(port_id) or {}).get('parm_PortName', '')
            return [('', 'wz_err_port_used', (port_id, name))]
        return []
    return check


def _guarded(port_cfgs, fnc):
    """ Probe wrapper: a device / socket an own PoPT port already uses is not touched. """
    def run(state):
        port_id = port_conflict(state, port_cfgs)
        if port_id is not None:
            return ProbeResult(PROBE_WARN, 'wz_pr_skip_own', (port_id,))
        return fnc(state)
    return run


def _name_check(state):
    if not str(state.get('port_name', '')).strip():
        return [('port_name', 'wz_err_required', ())]
    return []


def _telnet_check(port_cfgs):
    conflict = _conflict_check(port_cfgs)

    def check(state):
        if not state.get('tn_station'):
            return [('', 'wz_err_no_node', ())]
        return conflict(state)
    return check


def _find_exe() -> str:
    from core.ext_process.direwolf_setup import find_direwolf_exe
    return find_direwolf_exe()


def _audio_devices() -> list:
    """ [(ADEVICE value, label)] from 'arecord -l' (read only, timeout), [] without arecord """
    from core.ext_process.direwolf_conf import list_audio_devices
    devices, _err = list_audio_devices()
    return list(devices)


def build(port_cfgs: dict = None, stations: dict = None, devices=serial_devices, find_exe=_find_exe,
          audio=_audio_devices) -> Wizard:
    """
    port_cfgs: {port_id: cfg} (POPT_CFG.get_port_CFGs()); stations: {call: cli type}.
    find_exe() -> path of direwolf or ''; audio() -> [(ADEVICE, label)] (both only read, asked once).
    """
    port_cfgs = dict(port_cfgs or {})
    stations = dict(stations or {})
    calls = sorted(stations)
    node_calls = sorted(c for c, typ in stations.items() if typ == CLI_TYP_NODE)
    cache = {}

    def device_choices(_state):
        return [Choice(d, d) for d in devices()]

    def exe_found():
        if 'exe' not in cache:
            cache['exe'] = find_exe() or ''
        return cache['exe']

    def audio_choices(_state):
        if 'audio' not in cache:
            cache['audio'] = list(audio() or [])
        return [Choice(dev, dev) for dev, _label in cache['audio']]

    def modem_probe(state):
        if managed_dw(state):
            return ProbeResult(PROBE_OK, 'wz_pr_pw_dw_later')   # Dire Wolf is not running yet: nothing to ask
        return probes.tcp_reachable(state.get('modem_host'), state.get('modem_port'))

    def dw_check(state):
        from cfg.default_config import getNew_port_cfg
        port_cfg = build_port_cfg(state, free_port_id(port_cfgs) or 0, getNew_port_cfg())
        _inst, errors = dw_instance(state, port_cfg)
        out = []
        for text in errors:
            field = 'dw_exe' if text.startswith('exe') else ''
            if not any(f == field for f, _k, _a in out):
                out.append((field, 'wz_err_pw_dw', (text,)))
        return out

    def ptt_is(*types):
        return lambda s: managed_dw(s) and (s.get('dw_ptt') or PTT_NONE) in types

    steps = [
        Step('kind', 'wz_pw_kind_title', help_key='wz_pw_kind_help', icon='port', fields=[
            Field('kind', KIND_CHOICE, 'wz_pw_kind', default=KIND_MODEM, choices=[
                Choice(KIND_SERIAL, 'wz_way_serial', 'wz_way_serial_help', icon='tnc'),
                Choice(KIND_MODEM, 'wz_way_modem', 'wz_way_modem_help', icon='modem'),
                Choice(KIND_AXIP, 'wz_way_axip', 'wz_way_axip_help', icon='internet'),
                Choice(KIND_TELNET, 'wz_pw_telnet', 'wz_pw_telnet_help', icon='telnet'),
                Choice(KIND_KERNEL, 'wz_pw_kernel', 'wz_pw_kernel_help', icon='kernel'),
            ]),
        ]),
        Step('serial', 'wz_fs_serial_title', help_key='wz_fs_serial_help', image='tnc', icon='tnc',
             visible=lambda s: _kind(s) == KIND_SERIAL, check=_conflict_check(port_cfgs),
             probes=[Probe('serial', 'wz_pr_check', _guarded(port_cfgs, lambda s: probes.serial_present(s.get('serial_dev'), devices)))],
             fields=[
                 Field('serial_dev', KIND_TEXT, 'wz_serial_dev', help_key='wz_serial_dev_help', required=True,
                       choices=device_choices, width=24, default=lambda s: next(iter(devices()), '')),
                 Field('serial_baud', KIND_CHOICE, 'wz_serial_baud', default='9600',
                       choices=[Choice(b, b) for b in BAUD_RATES]),
             ]),
        Step('modem', 'wz_fs_modem_title', help_key='wz_fs_modem_help', image='modem', icon='modem',
             visible=lambda s: _kind(s) == KIND_MODEM, check=_conflict_check(port_cfgs),
             probes=[Probe('modem', 'wz_pr_check', _guarded(port_cfgs, modem_probe))],
             fields=[
                 Field('dw_managed', KIND_BOOL, 'wz_pw_dw_managed', help_key='wz_pw_dw_managed_help', default=False),
                 Field('modem_host', KIND_TEXT, 'wz_host', help_key='wz_modem_host_help', required=True,
                       check=checks.check_host, default=DEFAULT_MODEM_HOST, width=24,
                       visible=lambda s: not managed_dw(s)),
                 Field('modem_port', KIND_TEXT, 'wz_tcp_port', help_key='wz_modem_port_help', required=True,
                       check=checks.check_port_number, default=DEFAULT_MODEM_PORT, width=8),
             ]),
        Step('axip', 'wz_fs_axip_title', help_key='wz_fs_axip_help', image='internet', icon='internet',
             visible=lambda s: _kind(s) == KIND_AXIP, check=_conflict_check(port_cfgs),
             probes=[Probe('axip', 'wz_pr_check', _guarded(port_cfgs, lambda s: probes.udp_free(s.get('axip_port'))),
                           needs_ok=True)],
             fields=[
                 Field('axip_port', KIND_TEXT, 'wz_udp_port', help_key='wz_axip_port_help', required=True,
                       check=checks.check_port_number, default=DEFAULT_AXIP_PORT, width=8),
                 Field('axip_note', KIND_INFO, 'wz_axip_note'),
             ]),
        Step('telnet', 'wz_pw_telnet_title', help_key='wz_pw_telnet_step_help', image='telnet', icon='telnet',
             visible=lambda s: _kind(s) == KIND_TELNET, check=_telnet_check(port_cfgs),
             probes=[Probe('telnet', 'wz_pr_check', _guarded(port_cfgs, lambda s: probes.tcp_free(s.get('tn_port'), s.get('tn_bind'))),
                           needs_ok=True)],
             fields=[
                 Field('tn_bind', KIND_TEXT, 'wz_pw_tn_bind', help_key='wz_pw_tn_bind_help', required=True,
                       check=checks.check_host, default=DEFAULT_TELNET_BIND, width=24,
                       choices=[Choice('127.0.0.1', '127.0.0.1'), Choice('0.0.0.0', '0.0.0.0')]),
                 Field('tn_port', KIND_TEXT, 'wz_tcp_port', required=True, check=checks.check_port_number,
                       default=str(_telnet_default_port()), width=8),
                 Field('tn_station', KIND_CHOICE, 'wz_pw_tn_station', help_key='wz_pw_tn_station_help',
                       choices=[Choice(c, c) for c in node_calls], default=node_calls[0] if node_calls else '',
                       visible=lambda s: bool(node_calls)),
                 Field('tn_no_node', KIND_INFO, 'wz_pw_tn_no_node', visible=lambda s: not node_calls),
                 Field('tn_guest', KIND_BOOL, 'wz_pw_tn_guest', default=False),
             ]),
        Step('kernel', 'wz_pw_kernel_title', help_key='wz_pw_kernel_step_help', image='kernel', icon='kernel',
             visible=lambda s: _kind(s) == KIND_KERNEL, check=_conflict_check(port_cfgs),
             probes=[Probe('kernel', 'wz_pr_check', _guarded(port_cfgs, lambda s: probes.kernel_iface(s.get('kernel_iface'))))],
             fields=[
                 Field('kernel_iface', KIND_TEXT, 'wz_pw_kernel_iface', required=True,
                       default=DEFAULT_KERNEL_IFACE, width=10),
             ]),
        Step('stations', 'wz_pw_stations_title', help_key='wz_pw_stations_help', icon='station',
             visible=lambda s: _kind(s) != KIND_TELNET,
             check=lambda s: [] if s.get('stations') else [('stations', 'wz_err_no_station', ())],
             fields=[
                 Field('stations', KIND_LIST, 'wz_pw_stations', choices=[Choice(c, c) for c in calls],
                       default=list(calls)),
                 Field('st_none', KIND_INFO, 'wz_pw_no_stations', visible=lambda s: not calls),
             ]),
        Step('direwolf', 'wz_pw_dw_title', help_key='wz_pw_dw_help', image='modem', icon='modem',
             visible=managed_dw, check=dw_check, fields=[
                 Field('dw_exe', KIND_TEXT, 'wz_pw_dw_exe', help_key='wz_pw_dw_exe_hint', required=True, width=28,
                       default=lambda s: exe_found()),
                 Field('dw_missing', KIND_INFO, 'wz_pw_dw_missing', visible=lambda s: not exe_found()),
                 Field('dw_adevice', KIND_TEXT, 'wz_pw_dw_adevice', help_key='wz_pw_dw_adevice_hint', width=20,
                       choices=audio_choices, default=lambda s: next(iter(c.value for c in audio_choices(s)),
                                                                     DW_ADEVICE)),
                 Field('dw_modem', KIND_CHOICE, 'wz_pw_dw_modem', default=str(DW_MODEM), choices=modem_choices),
                 Field('dw_ptt', KIND_CHOICE, 'wz_pw_dw_ptt', default=PTT_NONE, choices=ptt_choices),
                 Field('dw_ptt_device', KIND_TEXT, 'wz_pw_dw_ptt_device', help_key='wz_pw_dw_ptt_device_hint',
                       width=20, choices=device_choices, visible=ptt_is(PTT_SERIAL, PTT_CM108)),
                 Field('dw_ptt_line', KIND_CHOICE, 'wz_pw_dw_ptt_line', default='RTS', visible=ptt_is(PTT_SERIAL),
                       choices=[Choice(line, line) for line in PTT_LINES]),
                 Field('dw_ptt_gpio', KIND_TEXT, 'wz_pw_dw_ptt_gpio_pin', width=4, default='17', visible=ptt_is(PTT_GPIO)),
                 # radio rule: Dire Wolf (and with it the port) only starts with this tick in the preview
                 Field('dw_start', KIND_BOOL, 'wz_pw_dw_start', sends=True, default=False, visible=managed_dw),
             ]),
        Step('link', 'wz_pw_link_title', help_key='wz_pw_link_help', icon='modem', visible=is_radio, fields=[
            Field('link_factory', KIND_BOOL, 'wz_pw_link_factory', default=True),
            Field('tx_confirm', KIND_CHOICE, 'wz_pw_tx_confirm', help_key='wz_pw_tx_confirm_help',
                  visible=lambda s: _custom_link(s) and _kind(s) in TXC_KINDS,
                  default=lambda s: link_factory(_kind(s))['parm_tx_confirm'],
                  choices=[Choice('ptt', 'wz_pw_txc_ptt'), Choice('off', 'wz_pw_txc_off')]),
            Field('t1_max', KIND_TEXT, 'wz_pw_t1_max', help_key='wz_pw_t1_max_help', width=8, visible=_custom_link, required=True,
                  default=lambda s: str(link_factory(_kind(s))['parm_T1_max']), check=_range_check('parm_T1_max')),
            Field('t1_jitter', KIND_TEXT, 'wz_pw_t1_jitter', help_key='wz_pw_t1_jitter_help', width=4,
                  visible=_custom_link, required=True, default=lambda s: str(link_factory(_kind(s))['parm_T1_jitter']),
                  check=_range_check('parm_T1_jitter')),
        ]),
        Step('name', 'wz_pw_name_title', icon='port', check=_name_check, fields=[
            Field('port_name', KIND_TEXT, 'wz_port_name', check=checks.check_name, width=20,
                  default=lambda s: DEFAULT_NAMES.get(_kind(s), 'Port')),
            # radio rule: a radio port only starts now when the user ticks it in the preview
            Field('start_now', KIND_BOOL, 'wz_pw_start_now', sends=True,
                  visible=lambda s: is_radio(s) and not managed_dw(s)),
        ]),
    ]
    wizard = Wizard(WIZARD_ID, 'wz_pw_title', steps, lambda s: plan(s, port_cfgs), apply, icon='port',
                    needs_core=True, notes=notes)
    wizard.port_cfgs = port_cfgs
    return wizard


def _telnet_default_port():
    try:
        from ax25.ax25_ports.telnet.config import DEFAULT_TCP_PORT
        return DEFAULT_TCP_PORT
    except Exception:
        return 4719


def build_port_cfg(state: dict, port_id: int, new_cfg: dict) -> dict:
    typ, parm, baud = _addr(state)
    cfg = dict(new_cfg)
    cfg['parm_PortNr'] = port_id
    cfg['parm_PortName'] = str(state.get('port_name', '') or DEFAULT_NAMES.get(_kind(state), 'Port')).strip()
    cfg['parm_PortTyp'] = typ
    cfg['parm_PortParm'] = parm
    cfg['parm_baud'] = baud
    cfg['parm_kiss_is_on'] = typ in KISSDEVICES
    from cfg.default_config import port_type_defaults      # lazy like getNew_port_cfg (no import cycle)
    cfg.update(port_type_defaults(typ))         # U2c B3: factory values of the type (new port)
    if _kind(state) in RADIO_KINDS:
        cfg.update(link_values(state))          # R42: TX confirmation, T1 at most, T1 random addition
    if managed_dw(state):
        from core.ext_process.direwolf_setup import default_name
        cfg['parm_ext_instance'] = default_name(port_id)     # Direwolf-Port (direwolf_model.apply_to_cfg)
    cfg['parm_kiss_multi_master'] = -1
    cfg['parm_axip_Multicast'] = False
    if typ == 'TELNET':
        from ax25.ax25_ports.telnet.config import FIXED_PORT_PARAMS, getNew_telnet_cfg, normalize_telnet_cfg
        telnet = getNew_telnet_cfg()
        telnet['station'] = str(state.get('tn_station', '')).upper()
        telnet['guest_login'] = bool(state.get('tn_guest'))
        cfg['parm_telnet'] = normalize_telnet_cfg(telnet)
        cfg.update(FIXED_PORT_PARAMS)
        cfg['parm_StationCalls'] = [cfg['parm_telnet']['station']] if cfg['parm_telnet']['station'] else []
    else:
        cfg['parm_StationCalls'] = [checks.clean_call(c) for c in (state.get('stations') or [])]
    return cfg


def plan(state: dict, port_cfgs: dict) -> list:
    typ, parm, _baud = _addr(state)
    port_id = free_port_id(port_cfgs)
    where = parm[0] if typ in ('KISSSER', 'AX25KERNEL') else f'{parm[0]}:{parm[1]}'
    changes = [Change('port', 'wz_ch_port', new=str(state.get('port_name', '')).strip(), args=(typ, where)),
               Change('port', 'wz_ch_port_id', new='-' if port_id is None else port_id)]
    if typ == 'TELNET':
        changes.append(Change('port', 'wz_ch_tn_station', new=state.get('tn_station', '')))
        changes.append(Change('port', 'wz_ch_tn_guest', new=_yes_no(state.get('tn_guest'))))
    else:
        changes.append(Change('port', 'wz_ch_stations', new=', '.join(state.get('stations') or [])))
    if managed_dw(state):
        gen = dw_gen(state)
        ptt = gen['ptt_type'] + (f" {gen.get('ptt_device', '')}".rstrip() if gen.get('ptt_device') else '')
        changes.append(Change('port', 'wz_ch_pw_dw', new=str(state.get('dw_exe') or '').strip()))
        changes.append(Change('port', 'wz_ch_pw_dw_audio', new=gen['adevice']))
        changes.append(Change('port', 'wz_ch_pw_dw_ptt', new=ptt))
        changes.append(Change('port', 'wz_ch_pw_dw_start', new=_yes_no(state.get('dw_start')),
                              sends=bool(state.get('dw_start'))))
    if is_radio(state):
        link = link_values(state)
        if _kind(state) in TXC_KINDS:
            changes.append(Change('port', 'wz_ch_tx_confirm', new=_yes_no(link['parm_tx_confirm'] == 'ptt')))
        changes.append(Change('port', 'wz_ch_t1_max', new=f"{link['parm_T1_max']} ms"))
        changes.append(Change('port', 'wz_ch_t1_jitter', new=f"{link['parm_T1_jitter']} %"))
    return changes


def _yes_no(value) -> str:
    return '✔' if value else '✖'


def notes(state: dict) -> list:
    kind = _kind(state)
    ret = []
    if kind == KIND_SERIAL:
        ret.append(Note('wz_note_kiss_init', icon='warn', radio=True))
    elif kind == KIND_MODEM:
        if not managed_dw(state):
            ret.append(Note('wz_note_modem', icon='info', radio=True))
        if managed_dw(state):
            ret.append(Note('wz_note_pw_dw', icon='info', radio=True))   # instead of wz_note_modem (room)
            if not state.get('dw_start'):
                ret.append(Note('wz_note_pw_dw_later', icon='info'))
    elif kind == KIND_KERNEL:
        ret.append(Note('wz_note_kernel', icon='info', radio=True))
    elif kind == KIND_AXIP:
        ret.append(Note('wz_note_axip_all', (state.get('axip_port', ''),), icon='warn'))
    elif kind == KIND_TELNET:
        if str(state.get('tn_bind', '')).strip() not in LOCAL_BINDS:
            ret.append(Note('wz_note_telnet_open', (state.get('tn_port', ''),), icon='warn'))
        else:
            ret.append(Note('wz_note_telnet_local', icon='info'))
        if state.get('tn_guest'):
            ret.append(Note('wz_note_telnet_guest', icon='warn'))
        ret.append(Note('wz_note_telnet_pw', icon='info'))
    if _kind(state) in TXC_KINDS and link_values(state)['parm_tx_confirm'] == 'ptt' and not managed_dw(state):
        ret.append(Note('wz_note_tx_confirm', icon='info'))
    if not is_radio(state):
        ret.append(Note('wz_note_port_start', icon='info'))
    return ret


def _backup() -> str:
    from cfg.cfg_backup import make_backup
    return make_backup(tag='wizard-port')


def start_port(port_manager, port_id: int) -> str:
    """ Starts a new port in the running core. 'live'/'reinit'/'none' from apply_port_cfg (DEV-Core T2) or
    'reinit' on cores without it. For a new port reinit is only its init: no other port is touched. """
    apply_cfg = getattr(port_manager, 'apply_port_cfg', None)
    res = apply_cfg(port_id) if callable(apply_cfg) else 'reinit'
    if res == 'reinit':
        port_manager.reinit_port(port_id)
    return res


def port_poll(port_manager, port_id: int, timeout: float = START_TIMEOUT, clock=time.monotonic):
    """ fnc() -> None while starting, then (ok, text key, args); for the result page. """
    deadline = clock() + timeout

    def poll():
        port = port_manager.get_port_by_id(port_id) if port_manager is not None else None
        if port is not None and getattr(port, 'device_is_running', False):
            return True, 'wz_res_port_running', (port_id,)
        if clock() >= deadline:
            return False, 'wz_res_port_not_running', (port_id,)
        return None
    return poll


def apply(state: dict, ctx=None) -> list:
    """
    ctx: dict with cfg (POPT_CFG), port_manager (core, may be None: then the port starts with PoPT),
    new_port_cfg (getNew_port_cfg), backup (fnc or None), poll_timeout.
    """
    ctx = ctx or {}
    cfg = ctx.get('cfg')
    if cfg is None:
        from cfg.popt_config import POPT_CFG as cfg
    new_port_cfg = ctx.get('new_port_cfg')
    if new_port_cfg is None:
        from cfg.default_config import getNew_port_cfg as new_port_cfg
    results = []
    port_cfgs = cfg.get_port_CFGs()
    if port_conflict(state, port_cfgs) is not None:
        return [ApplyResult(False, 'wz_err_port_used', (port_conflict(state, port_cfgs), ''))]
    port_id = free_port_id(port_cfgs)
    if port_id is None:
        return [ApplyResult(False, 'wz_res_no_port_id')]
    backup = ctx.get('backup', _backup)
    if backup is not None:
        where = backup()
        if where:
            results.append(ApplyResult(True, 'wz_res_backup', (where,)))
    port_cfg = build_port_cfg(state, port_id, new_port_cfg())
    if managed_dw(state):
        # the instance first: the port init looks it up (core/ext_process/port_link.ensure_ready_safe)
        inst, errors = dw_instance(state, port_cfg, check_files=ctx.get('check_files', True))
        if errors:
            return results + [ApplyResult(False, 'wz_res_pw_dw_fail', ('; '.join(errors),))]
        from core.ext_process.direwolf_setup import store_port_instance
        store_port_instance(cfg, inst)
        cfg.request_save()
        results.append(ApplyResult(True, 'wz_res_pw_dw_saved', (inst['name'],)))
    if not cfg.set_port_CFG_fm_id(port_id, port_cfg):
        results.append(ApplyResult(False, 'wz_res_port_fail', (port_id,)))
        return results
    cfg.save_PORT_CFG_to_file()
    results.append(ApplyResult(True, 'wz_res_port_saved', (port_id, port_cfg['parm_PortName'])))
    port_manager = ctx.get('port_manager')
    start_now = state.get('dw_start') if managed_dw(state) else state.get('start_now')
    if managed_dw(state) and not start_now:
        results.append(ApplyResult(True, 'wz_res_pw_dw_later', (port_id,)))
        return results
    if port_manager is None or (is_radio(state) and not start_now):
        results.append(ApplyResult(True, 'wz_res_port_next_start', (port_id,)))
        return results
    try:
        start_port(port_manager, port_id)
    except Exception as ex:
        results.append(ApplyResult(False, 'wz_apply_error', (repr(ex),)))
        return results
    res = ApplyResult(True, 'wz_res_port_starting', (port_id,))
    res.poll = port_poll(port_manager, port_id, ctx.get('poll_timeout', START_TIMEOUT))
    results.append(res)
    return results

