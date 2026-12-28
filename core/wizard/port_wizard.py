"""
Wizard W2 'add a port' (DEV-Wizard, plan §5 W2). Tk-free.

Kinds: TNC on a serial port (KISS), sound card modem (KISS TCP, e.g. Direwolf), internet (AXIP),
Telnet access, Linux AX.25 interface, TNC2 emulator (R43 E6). Only the basic fields are asked; everything else comes from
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

TNC2 emulator (R43 E6, core of DEV-TNC ax25/ax25_ports/tnc_emu/setup.py, the same as the console and the
port settings use): an old TNC program (terminal, host mode, KISS) talks to PoPT as if to a TNC2, over TCP, a
pseudo terminal or a serial cable. Its radio side is an existing PoPT port or 'internal' (a new INTERN port pair,
nothing on air). The checks are the core's own (dry_run); the clash rules of the emulator live there too.
Radio rule: with a real radio port a program at the emulator can transmit, so the emulator starts now only with
the tick in the preview; 'internal' starts at once.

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
KIND_MESH = 'mesh'              # Meshtastic node or MeshCore companion (LoRa mesh, Lückenprüfung Meshtastic L1)
KIND_TNC2EMU = 'tnc2emu'
EMU_INTERN = 'intern'           # radio side of the emulator: a new INTERN pair, nothing on air
EMU_TRANSPORTS = ('tcp', 'pty', 'serial')
EMU_BAUDS = (1200, 2400, 4800, 9600, 19200, 38400, 57600, 115200)   # tnc_emu/config.SER_BAUDS
# fields of the emulator core -> fields of this wizard (errors are shown at the field)
EMU_FIELDS = {'radio_port': 'emu_side', 'transport': 'emu_transport', 'tcp_port': 'emu_tcp_port',
              'pty_link': 'emu_pty_link', 'ser_dev': 'emu_ser_dev', 'ser_baud': 'emu_ser_baud',
              'mycalls': 'emu_calls'}
PORT_TYPE = {KIND_SERIAL: 'KISSSER', KIND_MODEM: 'KISSTCP', KIND_AXIP: 'AXIP', KIND_TELNET: 'TELNET',
             KIND_KERNEL: 'AX25KERNEL', KIND_MESH: 'MESHTASTIC'}
DEFAULT_NAMES = {KIND_TNC2EMU: 'TNC2-EMU', KIND_SERIAL: 'TNC', KIND_MODEM: 'Modem', KIND_AXIP: 'AXIP', KIND_TELNET: 'Telnet',
                 KIND_KERNEL: 'AX25', KIND_MESH: 'Mesh'}
MESH_BACKENDS = ('MESHTASTIC', 'MESHCORE')
DEFAULT_AXIP_PORT = '10093'
DEFAULT_TELNET_BIND = '127.0.0.1'   # the safe choice; 0.0.0.0 only on purpose (note in the preview)
DEFAULT_KERNEL_IFACE = 'ax0'
LOCAL_BINDS = ('127.0.0.1', 'localhost', '::1')
RADIO_KINDS = (KIND_SERIAL, KIND_MODEM, KIND_KERNEL)
ON_AIR_KINDS = RADIO_KINDS + (KIND_MESH,)       # PoPT makes the device send: start only with the tick (radio rule)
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
    if kind == KIND_TNC2EMU:
        return 'TNC2-EMU', ('', 0), 0           # its address lives in parm_tnc2emu (emu_* helpers below)
    if kind == KIND_MESH:
        from ax25.ax25_ports.mesh.config import new_port_parts
        typ = mesh_backend(state)
        return typ, new_port_parts(typ, state.get('mesh_target'), mesh_tcp_port(state))['parm_PortParm'], 115200
    return PORT_TYPE[KIND_KERNEL], (str(state.get('kernel_iface', '')).strip(), 0), 1200


def is_radio(state) -> bool:
    """ True for the AX.25 radio kinds (TNC, modem, kernel): link values (T1, TX confirmation). """
    return _kind(state) in RADIO_KINDS


def on_air(state) -> bool:
    """ True for kinds that can make PoPT transmit once the port runs (radio kinds and the LoRa mesh). """
    return _kind(state) in ON_AIR_KINDS


def mesh_backend(state) -> str:
    backend = str(state.get('mesh_backend') or '').upper()
    return backend if backend in MESH_BACKENDS else MESH_BACKENDS[0]


def mesh_serial(state) -> bool:
    from ax25.ax25_ports.mesh.config import is_serial_device
    return is_serial_device(state.get('mesh_target'))


def mesh_tcp_port(state) -> int:
    """ TCP port of a mesh node (0 = the backend's default, also for a serial device) """
    if mesh_serial(state):
        return 0
    return checks.to_int(state.get('mesh_port')) or 0


def mesh_default_port(state) -> str:
    from ax25.ax25_ports.mesh.config import DEFAULT_TCP_PORTS
    return str(DEFAULT_TCP_PORTS[mesh_backend(state)])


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
        if typ in MESH_BACKENDS and other_typ in MESH_BACKENDS and other[0] == parm[0] and \
                (parm[1] == 0 or other[1] == parm[1]):
            return port_id      # one device, one client: the second port would push the first one off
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


# ------------------------------------------------------------------ TNC2 emulator (R43 E6)
class _CheckStore:
    """ Read only store for the dry run of the emulator core: the ports and stations the wizard was built with """

    def __init__(self, port_cfgs: dict, stations: dict):
        self._ports = port_cfgs
        self._stats = {call: {'stat_parm_Call': call, 'stat_parm_cli': typ} for call, typ in stations.items()}

    def get_port_CFGs(self):
        return dict(self._ports)

    def get_port_CFG_fm_id(self, port_id):
        return dict(self._ports.get(port_id) or {})

    def get_stat_CFGs(self):
        return dict(self._stats)

    def set_port_CFG_fm_id(self, *_args):          # never: dry run only
        raise RuntimeError('read only')

    set_stat_CFG_fm_conf = set_port_CFG_fm_id


def emu_intern(state) -> bool:
    return str(state.get('emu_side') or EMU_INTERN) == EMU_INTERN


def emu_transport(state) -> str:
    return str(state.get('emu_transport') or 'tcp')


def emu_address(state) -> str:
    """ the address argument of add_tnc2emu_port for the chosen transport """
    transport = emu_transport(state)
    if transport == 'tcp':
        return str(state.get('emu_tcp_port', '')).strip()
    if transport == 'pty':
        return str(state.get('emu_pty_link', '')).strip()
    dev = str(state.get('emu_ser_dev', '')).strip()
    return f"{dev}:{state.get('emu_ser_baud') or 9600}" if dev else ''


def emu_calls(state) -> list:
    out = []
    for call in str(state.get('emu_calls', '')).replace(',', ' ').replace(';', ' ').split():
        call = checks.clean_call(call)
        if call and call not in out:
            out.append(call)
    return out


def emu_calls_check(value, _state=None):
    """ every callsign of the list valid (the core only knows 'missing') """
    for call in str(value or '').replace(',', ' ').replace(';', ' ').split():
        if not checks.is_valid_call(call):
            return 'wz_err_call', (call,)
    return None


def emu_setup(store, state: dict, dry_run: bool, port_id=None):
    """ add_tnc2emu_port of DEV-TNC with the values of the wizard -> SetupResult """
    from ax25.ax25_ports.tnc_emu.setup import add_tnc2emu_port
    radio = EMU_INTERN if emu_intern(state) else checks.to_int(state.get('emu_radio'))
    return add_tnc2emu_port(store, radio, emu_transport(state), emu_address(state), emu_calls(state),
                            name=str(state.get('port_name', '') or DEFAULT_NAMES[KIND_TNC2EMU]).strip(),
                            port_id=port_id, dry_run=dry_run)


def _emu_errors(items) -> list:
    """ core errors [(core field, key, args)] -> step errors at the fields of this wizard """
    out = []
    for field, key, args in items or ():
        out.append((EMU_FIELDS.get(field, ''), key, tuple(args)))
    return out


def emu_radio_choices(port_cfgs: dict) -> list:
    """ [Choice] the PoPT ports the core allows as radio side of the emulator ('id: name') """
    from ax25.ax25_ports.tnc_emu.setup import radio_ports
    return [Choice(str(port_id), label) for port_id, label in radio_ports(_CheckStore(port_cfgs, {}))]


def emu_transport_choices(_state=None) -> list:
    from ax25.ax25_ports.tnc_emu.transport import pty_available
    icons = {'tcp': 'network', 'pty': 'kernel', 'serial': 'tnc'}
    return [Choice(t, f'wz_pw_emu_{t}', f'wz_pw_emu_{t}_help', icon=icons[t]) for t in EMU_TRANSPORTS
            if t != 'pty' or pty_available()]


def _emu_tcp_default(port_cfgs: dict) -> str:
    from ax25.ax25_ports.tnc_emu.setup import free_tcp_port
    return str(free_tcp_port(port_cfgs))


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

    radio_choices = emu_radio_choices(port_cfgs)
    check_store = _CheckStore(port_cfgs, stations)

    def emu_check(state):
        """ the checks of the emulator core (dry run): range, clashes with other ports, PTY link, calls """
        if not emu_intern(state) and not radio_choices:
            return [('emu_side', 'wz_pw_emu_no_radio', ())]
        return _emu_errors(emu_setup(check_store, state, dry_run=True).errors)

    def emu_probe(state):
        if emu_transport(state) != 'tcp':
            return ProbeResult(PROBE_OK, 'wz_pr_pw_emu_no_probe')
        return probes.tcp_free(state.get('emu_tcp_port'), '127.0.0.1')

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
                Choice(KIND_TNC2EMU, 'wz_pw_emu', 'wz_pw_emu_kind_help', icon='emu'),
                Choice(KIND_MESH, 'wz_pw_mesh', 'wz_pw_mesh_help', icon='network'),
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
        Step('emu_side', 'wz_pw_emu_side_title', help_key='wz_pw_emu_side_help', image='emu', icon='emu',
             visible=lambda s: _kind(s) == KIND_TNC2EMU, fields=[
                 Field('emu_side', KIND_CHOICE, 'wz_pw_emu_side', default=EMU_INTERN, choices=[
                     Choice(EMU_INTERN, 'wz_pw_emu_intern', 'wz_pw_emu_intern_help', icon='later'),
                     Choice('radio', 'wz_pw_emu_radio', 'wz_pw_emu_radio_help', icon='tnc')]),
                 Field('emu_radio', KIND_CHOICE, 'wz_pw_emu_radio_port', choices=lambda s: radio_choices,
                       default=radio_choices[0].value if radio_choices else '',
                       visible=lambda s: not emu_intern(s) and bool(radio_choices)),
                 Field('emu_no_radio', KIND_INFO, 'wz_pw_emu_no_radio',
                       visible=lambda s: not emu_intern(s) and not radio_choices),
             ]),
        Step('emu_link', 'wz_pw_emu_link_title', help_key='wz_pw_emu_link_help', icon='emu',
             visible=lambda s: _kind(s) == KIND_TNC2EMU, check=emu_check,
             probes=[Probe('emu_tcp', 'wz_pr_check', emu_probe)],
             fields=[
                 Field('emu_transport', KIND_CHOICE, 'wz_pw_emu_transport', default='tcp',
                       choices=emu_transport_choices),
                 Field('emu_tcp_port', KIND_TEXT, 'wz_tcp_port', help_key='wz_pw_emu_tcp_port_help', required=True,
                       check=checks.check_port_number, width=8, default=lambda s: _emu_tcp_default(port_cfgs),
                       visible=lambda s: emu_transport(s) == 'tcp'),
                 Field('emu_pty_link', KIND_TEXT, 'wz_pw_emu_pty_link', help_key='wz_pw_emu_pty_link_help', width=24,
                       visible=lambda s: emu_transport(s) == 'pty'),
                 Field('emu_ser_dev', KIND_TEXT, 'wz_pw_emu_ser_dev', required=True, width=20,
                       choices=device_choices, visible=lambda s: emu_transport(s) == 'serial'),
                 Field('emu_ser_baud', KIND_CHOICE, 'wz_serial_baud', default='9600',
                       choices=[Choice(str(b), str(b)) for b in EMU_BAUDS],
                       visible=lambda s: emu_transport(s) == 'serial'),
                 Field('emu_calls', KIND_TEXT, 'wz_pw_emu_calls', help_key='wz_pw_emu_calls_help', width=24,
                       check=emu_calls_check),        # missing calls: the core says so (not needed for 'intern')
             ]),
        Step('mesh', 'wz_pw_mesh_title', help_key='wz_pw_mesh_step_help', image='network', icon='network',
             visible=lambda s: _kind(s) == KIND_MESH, check=_conflict_check(port_cfgs),
             fields=[
                 Field('mesh_backend', KIND_CHOICE, 'wz_pw_mesh_backend', default=MESH_BACKENDS[0], choices=[
                     Choice('MESHTASTIC', 'Meshtastic'), Choice('MESHCORE', 'MeshCore')]),
                 Field('mesh_target', KIND_TEXT, 'wz_pw_mesh_target', help_key='wz_pw_mesh_target_help',
                       required=True, choices=device_choices, width=24),
                 # no probe: a WiFi node takes one client only, a test connect would push the phone app off
                 Field('mesh_port', KIND_TEXT, 'wz_tcp_port', required=True, check=checks.check_port_number,
                       default=mesh_default_port, width=8, visible=lambda s: not mesh_serial(s)),
                 Field('mesh_info', KIND_INFO, 'wz_pw_mesh_info'),
             ]),
        Step('stations', 'wz_pw_stations_title', help_key='wz_pw_stations_help', icon='station',
             visible=lambda s: _kind(s) not in (KIND_TELNET, KIND_TNC2EMU),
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
                  visible=lambda s: on_air(s) and not managed_dw(s)),
            # radio rule: an emulator on a real radio port lets a program transmit: only with this tick
            Field('emu_start', KIND_BOOL, 'wz_pw_emu_start', sends=True,
                  visible=lambda s: _kind(s) == KIND_TNC2EMU and not emu_intern(s)),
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
    if _kind(state) == KIND_MESH:
        from ax25.ax25_ports.mesh.config import new_port_parts
        # backend config with factory values, text bridge off (no guest access), fixed AX.25 values
        cfg.update(new_port_parts(typ, state.get('mesh_target'), mesh_tcp_port(state)))
    return cfg


def emu_where(state) -> str:
    """ where the program connects: '127.0.0.1:10093', the PTY link or the serial device """
    transport = emu_transport(state)
    if transport == 'tcp':
        return f"127.0.0.1:{str(state.get('emu_tcp_port', '')).strip()}"
    if transport == 'pty':
        return str(state.get('emu_pty_link', '')).strip() or '/dev/pts/…'
    return emu_address(state)


def emu_plan(state: dict, port_cfgs: dict) -> list:
    port_id = free_port_id(port_cfgs)
    changes = [Change('port', 'wz_ch_port', new=str(state.get('port_name', '')).strip(),
                      args=('TNC2-EMU', emu_where(state))),
               Change('port', 'wz_ch_port_id', new='-' if port_id is None else port_id)]
    if emu_intern(state):
        from ax25.ax25_ports.tnc_emu.setup import plan_intern_pair
        pair = plan_intern_pair({**port_cfgs, port_id: {}}) if port_id is not None else None
        changes.append(Change('port', 'wz_ch_emu_intern', new='-' if pair is None else f'{pair[0]} + {pair[1]}'))
    else:
        label = (port_cfgs.get(checks.to_int(state.get('emu_radio'))) or {}).get('parm_PortName', '')
        changes.append(Change('port', 'wz_ch_emu_radio', new=f"{state.get('emu_radio', '')}: {label}"))
        changes.append(Change('port', 'wz_ch_emu_start', new=_yes_no(state.get('emu_start')),
                              sends=bool(state.get('emu_start'))))
    calls = emu_calls(state) or (['TNC2'] if emu_intern(state) else [])
    changes.append(Change('port', 'wz_ch_emu_calls', new=', '.join(calls)))
    return changes


def plan(state: dict, port_cfgs: dict) -> list:
    if _kind(state) == KIND_TNC2EMU:
        return emu_plan(state, port_cfgs)
    typ, parm, _baud = _addr(state)
    port_id = free_port_id(port_cfgs)
    where = parm[0] if typ in ('KISSSER', 'AX25KERNEL') or (typ in MESH_BACKENDS and not parm[1]) \
        else f'{parm[0]}:{parm[1]}'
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
    elif kind == KIND_MESH:
        ret.append(Note('wz_note_mesh', icon='info', radio=True))
        if mesh_backend(state) == 'MESHTASTIC' and not _mesh_library():
            ret.append(Note('wz_note_mesh_lib', icon='warn'))
    elif kind == KIND_AXIP:
        ret.append(Note('wz_note_axip_all', (state.get('axip_port', ''),), icon='warn'))
    elif kind == KIND_TNC2EMU:
        if emu_intern(state):
            ret.append(Note('wz_note_emu_intern', icon='info'))
        else:
            ret.append(Note('wz_note_emu_radio', icon='warn', radio=True))
        ret.append(Note(f'wz_note_emu_{emu_transport(state)}', (emu_where(state),), icon='info'))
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
    if not on_air(state) and kind != KIND_TNC2EMU:
        ret.append(Note('wz_note_port_start', icon='info'))
    return ret


def _mesh_library() -> bool:
    """ True if the optional meshtastic package is there (the factory driver of a Meshtastic port needs it) """
    try:
        from ax25.ax25_ports.mesh.link import library_available
        return library_available()[0]
    except Exception:
        return False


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
    if _kind(state) == KIND_TNC2EMU:
        return emu_apply(state, ctx, cfg, results)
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
        from core.ext_process.direwolf_setup import InstanceRefused, store_port_instance
        try:
            store_port_instance(cfg, inst)
        except InstanceRefused as ex:      # R77: nothing stored, no port without its instance
            return results + [ApplyResult(False, 'wz_res_pw_dw_fail', (str(ex),))]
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
    if port_manager is None or (on_air(state) and not start_now):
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



def emu_apply(state: dict, ctx: dict, cfg, results: list) -> list:
    """ TNC2 emulator: the core of DEV-TNC checks again and stores the port, the TNC stations and an INTERN pair;
    here the backup, the file and the start (INTERN pair and emulator at once, on a radio port only with the tick) """
    port_id = free_port_id(cfg.get_port_CFGs())
    if port_id is None:
        return [ApplyResult(False, 'wz_res_no_port_id')]
    check = emu_setup(cfg, state, dry_run=True, port_id=port_id)
    if check.errors:
        return [ApplyResult(False, 'wz_res_emu_fail', ('; '.join(_emu_texts(check.errors)),))]
    backup = ctx.get('backup', _backup)
    if backup is not None:
        where = backup()
        if where:
            results.append(ApplyResult(True, 'wz_res_backup', (where,)))
    res = emu_setup(cfg, state, dry_run=False, port_id=port_id)
    if res.port_id is None:
        cfg.save_PORT_CFG_to_file()             # an INTERN pair may be stored already: keep file and memory alike
        results.append(ApplyResult(False, 'wz_res_emu_fail', ('; '.join(_emu_texts(res.errors)),)))
        return results
    cfg.save_PORT_CFG_to_file()
    results.append(ApplyResult(True, 'wz_res_port_saved', (res.port_id, res.cfg.get('parm_PortName', ''))))
    if res.intern_ids:
        results.append(ApplyResult(True, 'wz_res_emu_intern', tuple(res.intern_ids)))
    if res.stations:
        results.append(ApplyResult(True, 'wz_res_emu_stations', (', '.join(res.stations),)))
    port_manager = ctx.get('port_manager')
    if port_manager is None or not (emu_intern(state) or state.get('emu_start')):
        results.append(ApplyResult(True, 'wz_res_port_next_start', (res.port_id,)))
        return results
    try:
        for pid in tuple(res.intern_ids or ()) + (res.port_id,):    # the pair first: the emulator needs its radio side
            start_port(port_manager, pid)
    except Exception as ex:
        results.append(ApplyResult(False, 'wz_apply_error', (repr(ex),)))
        return results
    started = ApplyResult(True, 'wz_res_port_starting', (res.port_id,))
    started.poll = port_poll(port_manager, res.port_id, ctx.get('poll_timeout', START_TIMEOUT))
    results.append(started)
    return results


def _emu_texts(items) -> list:
    """ core errors as text for the result page (language of the GUI) """
    try:
        from ax25.ax25_ports.tnc_emu.setup import error_texts
        from cfg.popt_config import POPT_CFG
        return error_texts(items, POPT_CFG.get_guiCFG_language())
    except Exception:
        return [f'{field}: {key}' for field, key, _args in items or ()]
