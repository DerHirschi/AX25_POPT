"""
Port settings – Tk-free model (T5.1).

Everything the port tab decides lives here, so it can be tested without a display:
type choices (incl. Multiport master/slave), which field groups a type shows, the start values
of the fields, collect() = form -> port config (same result as the old guiPortSettings.py for
valid input, but errors as a list instead of an exception or silent clamping), needs_reinit(),
and the telnet parts (groups, link ports, bind hint, session and access log rows).

A "form" is a plain dict of what the widgets hold (strings and bools):
    name, choice, param1, param2, txd, baud, t1_min, t1_max, t1_jitter, t2, t2_auto, t3, n2, paclen, maxframe, maxframe_auto,
    dtr, rts, xonxoff, mcast, stations (list of checked calls), station_list (False: dual port
    secondary, the old GUI saved no stations there), telnet (dict, see telnet_form())
"""
import time

from ax25.ax25_ports.telnet.config import FIXED_PORT_PARAMS, TELNET_LIMITS, DEFAULT_BIND, DEFAULT_TCP_PORT, \
    PORT_TYPE as TELNET_TYPE, normalize_telnet_cfg, validate_telnet_cfg
from ax25.ax25_ports.tnc_emu.config import PORT_TYPE as TNC2EMU_TYPE
from gui.settings.port_settings import tnc2emu_model
from cfg.constant import KISSDEVICES, MULTI_CH_TNC_DEV, CLI_TYP_NODE
from gui.settings.port_settings import mesh_model
from gui.settings.port_settings import direwolf_model
from gui.settings.port_settings import agw_model
from gui.settings.port_settings import device_model
from gui.settings.port_settings import link_model
from gui.settings.port_settings import axip_block_model
from gui.settings.port_settings import protocol_model
from cfg.port_kind import PORT_KIND_KEY, PORT_KINDS, KIND_AUTO, kind_of_type, normalize_port_kind
from core.ui_port.leaks import REDACTED      # F1 (R82): the mark of a value masked for a network client
from cfg.schema.port_stat import ENTRIES as PORT_KIND_ENTRIES, GROUPS as PORT_KIND_GROUPS
from cfg.schema.ax25 import ENTRIES as AX25_ENTRIES       # pure since R60 (test_schema_prefix_pure)
from cfg.schema.lookup import find_in
import fnc.date_fmt as date_fmt  # PRIO 184 (rest d): the date format of the GUI

MASTER_PREFIX = 'Multiport(Master-Port): '
SLAVE_PREFIX = 'Multiport(Slave): '

TNC_EMU_TYPES = ('TNC-EMU-TCP-SRV', 'TNC-EMU-TCP-CL')
# U7-1 (DEV-AX25 AX25>GUI-2-4): 6PACK on a serial line, device and baud like KISSSER, but its own kind: the driver
# sets no RTS/DTR/XON-XOFF (no 'serial' group); it takes TXD, persistence, slot and full duplex of the KISS values
SIXPACK_TYPE = '6PACK'
SIXPACK_BAUD_RANGE = (1, 4000000)
KIND_BY_TYPE = {
    'KISSTCP': 'tcp',
    'AGWPE-TCP': 'tcp',
    'AXIP': 'axip',
    'KISSSER': 'serial',
    SIXPACK_TYPE: 'sixpack',
    'AX25KERNEL': 'kernel',
    'TNC-EMU-TCP-SRV': 'tnc_emu',
    'TNC-EMU-TCP-CL': 'tnc_emu',
    TELNET_TYPE: 'telnet',
    **mesh_model.KIND_BY_TYPE,
    direwolf_model.TYPE_CHOICE: direwolf_model.KIND,
    TNC2EMU_TYPE: 'tnc2emu',
    'INTERN': 'intern',
}

# kind -> field groups / single fields shown in the tab
#   conn: param1 (+ param2 if 'param2' in the set), mcast, serial (flow control), kiss (button),
#   ax25: AX.25 parameters, stations, colors, telnet (inner notebook instead of ax25/stations)
GROUPS = {
    'tcp':     {'conn', 'param2', 'kiss', 'ax25', 'stations', 'colors'},
    'axip':    {'conn', 'param2', 'mcast', 'ax25', 'stations', 'colors'},
    'serial':  {'conn', 'param2', 'serial', 'kiss', 'ax25', 'stations', 'colors'},
    'sixpack': {'conn', 'param2', 'kiss', 'ax25', 'stations', 'colors'},
    'kernel':  {'conn', 'kiss', 'ax25', 'stations', 'colors'},
    'tnc_emu': {'conn', 'param2', 'kiss', 'ax25', 'stations', 'colors'},
    'master':  {'conn', 'kiss', 'ax25', 'stations', 'colors'},
    'slave':   {'conn', 'kiss', 'ax25', 'stations', 'colors'},
    'telnet':  {'conn', 'param2', 'telnet', 'colors'},
    **{kind: mesh_model.GROUPS for kind in mesh_model.KINDS},
    direwolf_model.KIND: direwolf_model.GROUPS,
    'tnc2emu': {'tnc2emu', 'stations', 'colors'},       # own field groups: tnc2emu_views.py
    'intern':  {'conn', 'ax25', 'stations', 'colors'},  # param1 = the other port of the pair (T11)
    'none':    {'ax25', 'stations', 'colors'},
}

# kind -> (text key param1, text key param2)
PARAM_LABELS = {
    'tcp':     ('address', 'pset_tcp_port'),
    'axip':    ('address', 'pset_udp_port'),
    'serial':  ('pset_serial_dev', 'pset_serial_baud'),
    'sixpack': ('pset_serial_dev', 'pset_serial_baud'),
    'kernel':  ('pset_interface', ''),
    'intern':  ('t2e_intern_peer', ''),
    'tnc_emu': ('address', 'pset_tcp_port'),
    'telnet':  ('tn_bind', 'pset_tcp_port'),
    **{kind: mesh_model.PARAM_LABELS for kind in mesh_model.KINDS},
    direwolf_model.KIND: direwolf_model.PARAM_LABELS,
}

PACLEN_RANGE = (30, 256)
# C4 (CORE>GUI-55, cfg/schema/ax25.py): highest PacLen a new link takes from the learnt peer; 0 = by port kind
PACLEN_AUTO_KEY = 'parm_PacLen_auto_max'
PACLEN_AUTO_RANGE = (0, 256)
TCP_PORT_RANGE = (1, 65535)


# ------------------------------------------------------------------ types
def master_choice(port_id: int) -> str:
    return f'{MASTER_PREFIX}{port_id}'


def slave_choice(port_id: int) -> str:
    return f'{SLAVE_PREFIX}{port_id}'


def parse_multiport(choice: str):
    """ Port id from a Multiport choice ('Multiport(Master-Port): 12' -> 12), else None. """
    if not isinstance(choice, str) or not (choice.startswith(MASTER_PREFIX) or choice.startswith(SLAVE_PREFIX)):
        return None
    try:
        return int(choice.split(':', 1)[1].strip())
    except (ValueError, IndexError):
        return None


def type_choices(device_types, master_ids=(), slave_master_id: int = -1) -> list:
    choices = list(device_types)
    if 'KISSTCP' in choices:     # Direwolf-Port = KISSTCP + managed program, right after KISSTCP
        choices.insert(choices.index('KISSTCP') + 1, direwolf_model.TYPE_CHOICE)
    choices += [master_choice(port_id) for port_id in master_ids]
    if slave_master_id is not None and slave_master_id >= 0:
        choices.append(slave_choice(slave_master_id))
    return choices


def initial_choice(cfg: dict) -> str:
    master = cfg.get('parm_kiss_multi_master', -1)
    if master is not None and master >= 0:
        return slave_choice(master)
    if direwolf_model.is_direwolf_cfg(cfg):
        return direwolf_model.TYPE_CHOICE
    return cfg.get('parm_PortTyp', '') or ''


def kind_of(choice: str) -> str:
    if isinstance(choice, str) and choice.startswith(MASTER_PREFIX):
        return 'master'
    if isinstance(choice, str) and choice.startswith(SLAVE_PREFIX):
        return 'slave'
    return KIND_BY_TYPE.get(choice, 'none')


def kiss_button_enabled(choice: str) -> bool:
    return choice in KISSDEVICES or choice == SIXPACK_TYPE or choice == direwolf_model.TYPE_CHOICE or choice in MULTI_CH_TNC_DEV or kind_of(choice) in ('master', 'slave')


def groups_of(choice: str) -> set:
    groups = set(GROUPS[kind_of(choice)])
    if 'kiss' in groups and not kiss_button_enabled(choice):
        groups.discard('kiss')
    if agw_model.shows(choice):
        groups.add(agw_model.GROUP)         # PRIO 39 G6: AGW port, flow control
    groups |= device_model.groups(choice)   # R34: serial lines, device restart
    groups |= link_model.groups(choice)     # U4: AXIP full duplex and watch, kernel foreign frames
    return groups


# ------------------------------------------------------------------ start values
def serial_default(platform: str) -> str:
    return {'linux': '/dev/ttyS1', 'macos': '/dev/tty.'}.get(platform, 'COM1')


def connection_values(kind: str, cfg: dict, platform: str = 'linux'):
    """ (param1, param2) the old GUI showed when this type was chosen; None = keep the field. """
    parm = tuple(cfg.get('parm_PortParm', ('', 0)) or ('', 0)) + ('', 0)
    host, port = parm[0], parm[1]
    port_str = str(port) if port else ''
    if kind == 'tcp':
        return host, str(port)
    if kind == 'axip':
        return host or '0.0.0.0', port_str
    if kind == 'tnc_emu':
        # SECURITY>GUI-15 MUSS-1: a TNC emulator is local unless the user names an address (KISS goes on air)
        return host or '127.0.0.1', port_str
    if kind in ('serial', 'sixpack'):
        return host or serial_default(platform), port_str
    if kind == 'kernel':
        return host or 'ax0', port_str
    if kind == 'intern':
        peer = cfg.get('parm_intern_peer', -1)
        return (str(peer) if isinstance(peer, int) and peer >= 0 else ''), ''
    if kind == 'telnet':
        return host or DEFAULT_BIND, str(port or DEFAULT_TCP_PORT)
    if kind in mesh_model.KINDS:
        return mesh_model.connection_values(cfg, kind)
    if kind == direwolf_model.KIND:
        return direwolf_model.connection_values(cfg)
    return None, None


def baud_value(kind: str, cfg: dict):
    """ (text, editable) of the timer baud field. """
    if kind == 'axip':
        return '115200', False
    return str(cfg.get('parm_baud', 1200)), True


def form_from_cfg(cfg: dict, platform: str = 'linux', station_keys=(), station_list: bool = True,
                  ext_cfgs=None) -> dict:
    choice = initial_choice(cfg)
    param1, param2 = connection_values(kind_of(choice), cfg, platform)
    baud, _editable = baud_value(kind_of(choice), cfg)
    return dict(
        name=str(cfg.get('parm_PortName', '')),
        choice=choice,
        param1='' if param1 is None else param1,
        param2='' if param2 is None else param2,
        txd=str(cfg.get('parm_TXD', 400)),
        baud=baud,
        t1_min=str(cfg.get(T1_MIN_KEY, t1_default('t1_min'))),
        t1_max=str(cfg.get(T1_KEYS['t1_max'], t1_default('t1_max'))),
        t1_jitter=str(cfg.get(T1_KEYS['t1_jitter'], t1_default('t1_jitter'))),
        t2=str(cfg.get('parm_T2', 1700)),
        t2_auto=bool(cfg.get('parm_T2_auto', True)),
        t3=str(cfg.get('parm_T3', 180)),
        n2=str(cfg.get('parm_N2', 20)),
        paclen=str(cfg.get('parm_PacLen', 160)),
        paclen_auto_max=str(cfg.get(PACLEN_AUTO_KEY, 0)),
        maxframe=str(cfg.get('parm_MaxFrame', 3)),
        maxframe_auto=bool(cfg.get('parm_MaxFrameAuto', True)),
        dtr=bool(cfg.get('parm_serial_dtr', True)),
        rts=bool(cfg.get('parm_serial_rts', True)),
        xonxoff=bool(cfg.get('parm_serial_xonxoff', False)),
        mcast=bool(cfg.get('parm_axip_Multicast', False)) and kind_of(choice) == 'axip',
        stations=[call for call in station_keys if call in cfg.get('parm_StationCalls', [])],
        station_list=bool(station_list),
        telnet=telnet_form(cfg.get('parm_telnet', {})),
        mesh=mesh_model.mesh_form_of(cfg),
        direwolf=dict(direwolf_model.dw_form_of(cfg, ext_cfgs), port_tx_confirm=tx_confirm_of(cfg)),
        agw=agw_model.form_of(cfg),
        device=device_model.form_of(cfg),
        link=link_model.form_of(cfg),
        axip_block=axip_block_model.form_of(cfg),
        protocol=protocol_model.form_of(cfg),
        tnc2emu=tnc2emu_model.tnc2emu_form(cfg.get('parm_tnc2emu', {})),
        port_kind=normalize_port_kind(cfg.get(PORT_KIND_KEY)),
    )


# ------------------------------------------------------------------ T1 limits (R41 B-0465, R42 B-0475, AX-HT1)
T1_MIN_KEY = 'parm_T1_min'
# form field -> port key; factory value from default_config, range from PORT_LIMITS, label/help/unit from the schema
T1_FIELDS = (('t1_min', T1_MIN_KEY), ('t1_max', 'parm_T1_max'), ('t1_jitter', 'parm_T1_jitter'))
T1_KEYS = dict(T1_FIELDS)


def t1_default(field: str = 't1_min') -> int:
    from cfg.default_config import getNew_port_cfg
    return int(getNew_port_cfg()[T1_KEYS[field]])


def t1_range(field: str = 't1_min') -> tuple:
    from ax25.ax25_ports.port_limits import PORT_LIMITS
    return tuple(PORT_LIMITS[T1_KEYS[field]])


def t1_texts(field: str, lang: int) -> dict:
    """ label, help and unit of a T1 field from the config schema (cfg/schema/ax25.py), DE for index 0, else EN """
    entry = find_in(AX25_ENTRIES, 'port_cfgs.0.' + T1_KEYS[field])     # cfg/schema/lookup.py (R60 plan 2)
    return dict(label=_schema_text(entry['label'], lang), help=_schema_text(entry['help'], lang),
                unit=entry.get('unit') or '')


def paclen_auto_texts(lang: int) -> dict:
    """ C4: label and help of parm_PacLen_auto_max from the config schema, DE for index 0, else EN """
    entry = find_in(AX25_ENTRIES, 'port_cfgs.0.' + PACLEN_AUTO_KEY)
    return dict(label=_schema_text(entry['label'], lang), help=_schema_text(entry['help'], lang))


def t1_min_default() -> int:
    return t1_default('t1_min')


def t1_min_range() -> tuple:
    return t1_range('t1_min')


def t1_min_texts(lang: int) -> dict:
    return t1_texts('t1_min', lang)


def _collect_t1(cfg: dict, form: dict, new: dict, errors: list):
    """ an old port without the key and the factory value in the field: nothing is written (no restart) """
    for field, key in T1_FIELDS:
        value = _int(form.get(field))
        low, high = t1_range(field)
        if value is None:
            errors.append((field, 'tn_err_number', ()))
        elif not low <= value <= high:
            errors.append((field, 'tn_err_range', (low, high)))
        elif key in cfg or value != t1_default(field):
            new[key] = value


# ------------------------------------------------------------------ TX confirmation (R42 B-0141)
# doc/protokolle/TX_BESTAETIGUNG.md §6: port key parm_tx_confirm; works only on a port with a managed Dire Wolf
# (parm_ext_instance) that writes its PTT lines (instance switch tx_confirm, '-d o'). 'queue_calc' (stage 2) is
# not offered; a stored value is kept and shown.
TX_CONFIRM_KEY = 'parm_tx_confirm'
TX_CONFIRM_OFF = 'off'
TX_CONFIRM_PTT = 'ptt'
TX_CONFIRM_CHOICES = (TX_CONFIRM_OFF, TX_CONFIRM_PTT)


def tx_confirm_of(cfg: dict) -> str:
    """ the value the port runs with: a missing key counts as 'off' (as the port does, tx_confirm_port) """
    value = str((cfg or {}).get(TX_CONFIRM_KEY, TX_CONFIRM_OFF) or TX_CONFIRM_OFF).strip().lower()
    return value


def tx_confirm_choices(cfg: dict) -> tuple:
    """ the values of the selection; a stored value the GUI does not offer (e.g. 'queue_calc') stays selectable """
    value = tx_confirm_of(cfg)
    return TX_CONFIRM_CHOICES if value in TX_CONFIRM_CHOICES else TX_CONFIRM_CHOICES + (value,)


def _collect_tx_confirm(cfg: dict, form: dict, new: dict):
    """ only the Dire Wolf form carries it; an old port without the key stays without it while 'off' """
    value = str((form.get('direwolf') or {}).get('port_tx_confirm', '') or '').strip().lower()
    if value not in tx_confirm_choices(cfg):
        return
    if TX_CONFIRM_KEY in new and value == tx_confirm_of(cfg):
        return          # R79 S2: set by the PTT pin on the AX.25 page; the Dire Wolf tab left it as it was
    if TX_CONFIRM_KEY in cfg or value != TX_CONFIRM_OFF:
        new[TX_CONFIRM_KEY] = value


# ------------------------------------------------------------------ port kind (PRIO 43, statistics only)
# keys that only feed the statistics: a change never restarts the port
STATS_ONLY_KEYS = (PORT_KIND_KEY,)


def _schema_text(pair, lang: int) -> str:
    """ (DE, EN) of the schema: DE for language index 0, else EN """
    return pair[0] if lang == 0 else pair[1]


def port_kind_texts(lang: int) -> dict:
    """ group title, label and help of 'port counts as' (cfg/schema/port_stat.py) """
    entry = PORT_KIND_ENTRIES[0]
    return dict(group=_schema_text(PORT_KIND_GROUPS[entry['group']], lang),
                label=_schema_text(entry['label'], lang),
                help=_schema_text(entry['help'], lang))


def type_of_choice(choice: str, cfg: dict) -> str:
    """ the parm_PortTyp a type choice of the form stands for (as collect() saves it) """
    kind = kind_of(choice)
    if kind in ('master', 'slave'):
        return str(cfg.get('parm_PortTyp', ''))
    if kind == direwolf_model.KIND:
        return direwolf_model.BASE_TYPE
    return choice


def port_kind_choices(choice: str, cfg: dict, lang: int) -> list:
    """ [(value, shown text)] for the combobox; 'auto' shows what the CHOSEN type counts as """
    names = {value: _schema_text(name, lang) for value, name in PORT_KIND_ENTRIES[0]['choices']}
    auto_as = names[kind_of_type(type_of_choice(choice, cfg))]
    return [(value, f'{names[value]}: {auto_as}' if value == KIND_AUTO else names[value]) for value in PORT_KINDS]


# form fields that a saved TELNET port holds with FIXED_PORT_PARAMS (T10)
_FIXED_FORM_FIELDS = (('txd', 'parm_TXD', str), ('baud', 'parm_baud', str), ('paclen', 'parm_PacLen', str),
                      ('maxframe', 'parm_MaxFrame', str), ('maxframe_auto', 'parm_MaxFrameAuto', bool),
                      ('t2_auto', 'parm_T2_auto', bool))


def _port_defaults() -> dict:
    from cfg.default_config import getNew_port_cfg
    return getNew_port_cfg()


def leave_telnet(form: dict, cfg: dict) -> dict:
    """ Type change in the GUI away from a SAVED Telnet port: its fixed link values become the defaults
    again (T10). An unsaved TELNET -> radio round trip keeps the values the user had. """
    if cfg.get('parm_PortTyp', '') != TELNET_TYPE:
        return form
    defaults = _port_defaults()
    for field, key, conv in _FIXED_FORM_FIELDS:
        form[field] = conv(defaults.get(key))
    return form


def mcast_state(cfg_port_id: int, mcast_port_id, cfg_value: bool):
    """ (enabled, checked) of the AXIP multicast box: only one port can be the multicast port. """
    if mcast_port_id is None:
        return True, bool(cfg_value)
    if cfg_port_id == mcast_port_id:
        return True, True
    return False, False


# ------------------------------------------------------------------ collect
def _int(text):
    try:
        return int(str(text).strip())
    except (TypeError, ValueError):
        return None


def apply_type_defaults(cfg: dict, choice: str) -> dict:
    """ U2c B3 (review DEV-Config CONFIG>TNC-3): a NEW port (not saved yet) takes the factory values of the
    chosen type (default_config.port_type_defaults) at the moment the type is chosen, into its config. So the KISS
    window shows them, and a later choice of the user there wins. The values of the type chosen before go back to
    getNew_port_cfg(). Never for a saved port. Returns cfg. """
    from cfg.default_config import PORT_TYPE_DEFAULTS, getNew_port_cfg, port_type_defaults
    base = getNew_port_cfg()
    for values in PORT_TYPE_DEFAULTS.values():
        for key in values:
            cfg[key] = base.get(key)
    cfg.update(port_type_defaults(defaults_type(choice)))
    return cfg


def defaults_type(choice: str) -> str:
    """ the port type whose factory values (PORT_TYPE_DEFAULTS) a type choice takes: Dire Wolf those of KISS TCP """
    return direwolf_model.BASE_TYPE if kind_of(choice) == direwolf_model.KIND else str(choice or '')


def collect(cfg: dict, form: dict, port_cfg_of=None, station_keys=()):
    """ Form -> (new port config, errors). errors: [(field, error key, format args)]; with errors
    the result must not be saved. port_cfg_of(port_id) -> dict gives the master port config. """
    errors = []
    new = dict(cfg)
    if port_cfg_of:
        # no field here: edited on the MCast page, which may have saved first in the same OK (DEV-Multicast)
        live_anti_spam = (port_cfg_of(cfg.get('parm_PortNr', -1)) or {}).get('parm_Multicast_anti_spam')
        if live_anti_spam is not None:
            new['parm_Multicast_anti_spam'] = live_anti_spam
    choice = form.get('choice', '')
    kind = kind_of(choice)
    new['parm_PortName'] = form.get('name', '')
    new['parm_PortTyp'] = choice

    param1, param2 = form.get('param1', ''), str(form.get('param2', '') or '').strip()
    port_value = _int(param2) if param2 else 0
    if port_value is None:
        port_value = 0
        if 'param2' in GROUPS[kind]:
            errors.append(('param2', 'tn_err_number', ()))
    if kind == 'kernel':
        port_value = 0
    if kind == 'telnet' and not TCP_PORT_RANGE[0] <= port_value <= TCP_PORT_RANGE[1]:
        errors.append(('param2', 'tn_err_range', TCP_PORT_RANGE))
    sixpack_text = kind == 'sixpack' and param2 and _int(param2) is None       # 'tn_err_number' already
    if kind == 'sixpack' and not sixpack_text and not SIXPACK_BAUD_RANGE[0] <= port_value <= SIXPACK_BAUD_RANGE[1]:
        errors.append(('param2', 'tn_err_range', SIXPACK_BAUD_RANGE))      # the driver needs a baud > 0 (empty too)
    new['parm_PortParm'] = (param1, port_value)

    for field, key in (('txd', 'parm_TXD'), ('baud', 'parm_baud'), ('t3', 'parm_T3'), ('n2', 'parm_N2'),
                       ('maxframe', 'parm_MaxFrame')):
        value = _int(form.get(field))
        if value is None or value < 0:
            errors.append((field, 'tn_err_number', ()))
        else:
            new[key] = value
    _collect_t1(cfg, form, new, errors)
    new['parm_T2_auto'] = bool(form.get('t2_auto'))
    t2 = _int(form.get('t2'))
    if t2 is not None and t2 >= 0:
        new['parm_T2'] = t2
    elif not new['parm_T2_auto']:
        errors.append(('t2', 'tn_err_number', ()))
    paclen = _int(form.get('paclen'))
    if paclen is None:
        errors.append(('paclen', 'tn_err_number', ()))
    elif not PACLEN_RANGE[0] <= paclen <= PACLEN_RANGE[1]:
        errors.append(('paclen', 'tn_err_range', PACLEN_RANGE))
    else:
        new['parm_PacLen'] = paclen
    auto_max = _int(form.get('paclen_auto_max', cfg.get(PACLEN_AUTO_KEY, 0)))
    if auto_max is None:
        errors.append(('paclen_auto_max', 'tn_err_number', ()))
    elif not PACLEN_AUTO_RANGE[0] <= auto_max <= PACLEN_AUTO_RANGE[1]:
        errors.append(('paclen_auto_max', 'tn_err_range', PACLEN_AUTO_RANGE))
    else:
        new[PACLEN_AUTO_KEY] = auto_max
    new['parm_MaxFrameAuto'] = bool(form.get('maxframe_auto'))
    new['parm_serial_dtr'] = bool(form.get('dtr'))
    new['parm_serial_rts'] = bool(form.get('rts'))
    new['parm_serial_xonxoff'] = bool(form.get('xonxoff'))
    new['parm_axip_Multicast'] = bool(form.get('mcast'))

    # Multiport: the port takes the type of its master port
    master_id = parse_multiport(choice)
    if kind in ('master', 'slave') and master_id is not None:
        new['parm_kiss_multi_master'] = master_id
        master_cfg = port_cfg_of(master_id) if port_cfg_of else {}
        new['parm_PortTyp'] = (master_cfg or {}).get('parm_PortTyp', '')
        master_parm = tuple((master_cfg or {}).get('parm_PortParm', ()) or ())
        if len(master_parm) == 2 and master_parm[0]:
            # A slave uses the master's device. The old GUI saved ('', 0): a KISSSER slave then failed in
            # its own init() and closed the master's device on the next start (see DEV-Telnet T1, r3).
            new['parm_PortParm'] = master_parm
    else:
        new['parm_kiss_multi_master'] = -1
    new['parm_kiss_is_on'] = new['parm_PortTyp'] in KISSDEVICES or new['parm_PortTyp'] in TNC_EMU_TYPES

    if form.get('station_list', True):
        checked = set(form.get('stations', []))
        new['parm_StationCalls'] = [call for call in station_keys if call in checked]
        # calls put on this port meanwhile by another tab of the same window (TNC2-EMU creates its stations
        # on the radio port): this tab did not show them, so the user cannot have unchecked them
        live = (port_cfg_of(cfg.get('parm_PortNr', -1)) or {}) if port_cfg_of else {}
        known = set(station_keys) | set(cfg.get('parm_StationCalls', []))
        new['parm_StationCalls'] += [call for call in live.get('parm_StationCalls', [])
                                     if call not in known and call not in new['parm_StationCalls']]
    else:
        new['parm_StationCalls'] = []

    if kind != 'telnet' and cfg.get('parm_PortTyp', '') == TELNET_TYPE:
        # leaving a saved Telnet port: fixed values without a form field back to the defaults (T10)
        defaults = _port_defaults()
        form_keys = {key for _field, key, _conv in _FIXED_FORM_FIELDS}
        for key in FIXED_PORT_PARAMS:
            if key not in form_keys and key not in ('parm_kiss_is_on', 'parm_axip_Multicast',
                                                    'parm_kiss_multi_master'):
                new[key] = defaults.get(key, new.get(key))
    if kind == 'telnet':
        telnet_cfg, telnet_errors = telnet_collect(form.get('telnet', {}))
        telnet_cfg = telnet_keep_masked(telnet_cfg, cfg.get('parm_telnet', {}))
        if telnet_cfg['station'] == REDACTED:          # F1: the station's own value, masked - not empty
            telnet_errors = [e for e in telnet_errors if e[0] != 'station']
        errors += telnet_errors
        new['parm_telnet'] = telnet_cfg
        new.update(FIXED_PORT_PARAMS)
        if telnet_cfg['station'] == REDACTED:          # F1: masked - the station's calls stay as they came
            new['parm_StationCalls'] = list(cfg.get('parm_StationCalls', []) or [])
        else:
            new['parm_StationCalls'] = [telnet_cfg['station']] if telnet_cfg['station'] else []
    if agw_model.shows(choice):
        agw_model.apply_to_cfg(new, form.get('agw', {}), errors)
    device_model.apply_to_cfg(new, cfg, form.get('device', device_model.form_of(cfg)), errors, choice)
    link_model.apply_to_cfg(new, cfg, form.get('link', link_model.form_of(cfg)), choice, errors)
    axip_block_model.apply_to_cfg(new, cfg, form.get('axip_block', axip_block_model.form_of(cfg)),
                                  link_model.groups(choice), errors)     # R46 AXIP block
    if protocol_model.shows(groups_of(choice)):      # R35: EAX.25, DAMA
        protocol_model.apply_to_cfg(new, cfg, form.get('protocol', protocol_model.form_of(cfg)), errors)
        protocol_model.apply_ptt(new, cfg, form.get('protocol', protocol_model.form_of(cfg)))     # R79 S2
    if kind in mesh_model.KINDS:
        mesh_model.apply_to_cfg(new, form, errors, kind)
    if kind == direwolf_model.KIND:
        direwolf_model.apply_to_cfg(new, form, errors)
        _collect_tx_confirm(cfg, form, new)
    elif 'parm_ext_instance' in new or 'parm_ext_instance' in cfg:
        direwolf_model.leave(new)
    if kind == 'intern':
        # T11: param1 = port number of the other side of the pair; no address, no KISS
        peer = _int(param1)
        if peer is None or peer < 0 or peer == cfg.get('parm_PortNr', -1):
            errors.append(('param1', 't2e_intern_err_peer', ()))
        new['parm_intern_peer'] = peer if peer is not None else -1
        new['parm_PortParm'] = ('', 0)
        new['parm_kiss_is_on'] = False
    if kind == 'tnc2emu':
        tnc_cfg, tnc_errors = tnc2emu_model.collect(form.get('tnc2emu', {}), own_id=cfg.get('parm_PortNr', -1))
        errors += tnc_errors
        new['parm_tnc2emu'] = tnc_cfg
        new['parm_PortParm'] = ('', 0)
        new['parm_kiss_is_on'] = False
    port_kind = normalize_port_kind(form.get('port_kind', KIND_AUTO))
    if port_kind != KIND_AUTO or PORT_KIND_KEY in cfg:      # an old config without the key stays as it was
        new[PORT_KIND_KEY] = port_kind
    return new, errors


def needs_reinit(old: dict, new: dict) -> bool:
    return any(old.get(key, None) != value for key, value in new.items() if key not in STATS_ONLY_KEYS)


# ------------------------------------------------------------------ telnet
LIMIT_KEYS = tuple(TELNET_LIMITS)
LIMIT_UNITS = dict(login_timeout='tn_unit_s', idle_timeout='tn_unit_s', fail_lock_window='tn_unit_s',
                   fail_lock_time='tn_unit_s', log_retention='tn_unit_days')
TELNET_FLAGS = ('echo_off', 'guest_login', 'takeover_same_ip', 'show_monitor')
# N203: the core cuts the greeting here (ax25/ax25_ports/telnet/config.normalize_telnet_cfg, banner[:2000]);
# the page counts against it, tests/test_gui_telnet_banner_count_n203 checks both stay the same
BANNER_MAX = 2000


def banner_count(text: str) -> tuple:
    """ (characters, over the core's limit?) of the greeting before the login """
    n = len(str(text or ''))
    return n, n > BANNER_MAX


def telnet_form(parm_telnet) -> dict:
    cfg = normalize_telnet_cfg(parm_telnet)
    form = {key: str(cfg[key]) for key in LIMIT_KEYS}
    form.update({key: bool(cfg[key]) for key in TELNET_FLAGS})
    form['station'] = cfg['station']
    form['banner'] = cfg['banner']
    form['link_all'] = cfg['link_ports'] == 'all'
    form['link_ports'] = [] if cfg['link_ports'] == 'all' else list(cfg['link_ports'])
    form['guest_all'] = cfg['guest_link_ports'] == 'all'
    form['guest_ports'] = [] if cfg['guest_link_ports'] == 'all' else list(cfg['guest_link_ports'])
    return form


def telnet_keep_masked(telnet_cfg: dict, stored) -> dict:
    """ KOORDINATION F1 (R82): the remote GUI gets parm_telnet masked by the core (leaks.redact_result: the whole
        dict '***' - key 'parm_telnet' names an address - or single values '***'). telnet_form shows the defaults
        there; a value the user left as shown goes back as the mark, so cfg.set from the net keeps the station's
        value (cfg_port._keep_redacted, per key; a mark without a value there: refused, nothing written) - never
        the defaults over the station's settings. A value the user changed is taken. Local: unchanged """
    if stored == REDACTED:
        masked = set(telnet_cfg)
    elif isinstance(stored, dict):
        masked = {key for key, value in stored.items() if value == REDACTED}
    else:
        return telnet_cfg
    if not masked:
        return telnet_cfg
    shown, _errors = telnet_collect(telnet_form(stored))
    out = dict(telnet_cfg)
    for key in masked & set(out):
        if out[key] == shown.get(key):
            out[key] = REDACTED
    return out


def telnet_collect(form: dict):
    """ -> (normalized parm_telnet, errors [(field, key, args)]). """
    raw = {key: str(form.get(key, '')).strip() for key in LIMIT_KEYS}
    raw['station'] = str(form.get('station', '') or '').strip().upper()
    errors = []
    for key, error in validate_telnet_cfg(raw):
        args = TELNET_LIMITS[key][1:] if error == 'tn_err_range' else ()
        errors.append((key, error, args))
    cfg = dict(raw)
    cfg['banner'] = str(form.get('banner', '') or '').rstrip('\n')
    cfg.update({key: bool(form.get(key)) for key in TELNET_FLAGS})
    cfg['link_ports'] = 'all' if form.get('link_all', True) else list(form.get('link_ports', []))
    cfg['guest_link_ports'] = list(form.get('guest_ports', []))
    return normalize_telnet_cfg(cfg), errors


def guest_ports_effective(form: dict) -> list:
    """ Radio ports guests / access mode 'call' really get (T6): guest ports also allowed for all users. """
    guests = list(form.get('guest_ports', []))
    if form.get('link_all', True):
        return sorted(guests)
    allowed = set(form.get('link_ports', []))
    return sorted(port_id for port_id in guests if port_id in allowed)


def guest_hint(form: dict):
    """ (state tag, text key, args) under the port list: warning as soon as guests get a radio port. """
    ports = guest_ports_effective(form)
    if not ports:
        return 'off', 'tn_guest_hint_none', ()
    return 'wait', 'tn_guest_hint_some', (', '.join(str(port_id) for port_id in ports),)


def node_stations(stat_cfgs: dict) -> list:
    return sorted(call for call, cfg in stat_cfgs.items() if (cfg or {}).get('stat_parm_cli', '') == CLI_TYP_NODE)


def link_port_choices(port_cfgs: dict, own_id: int) -> list:
    """ [(port id, label)] of the ports telnet users may connect out on: never a telnet port. """
    result = []
    for port_id in sorted(port_cfgs):
        cfg = port_cfgs[port_id] or {}
        if port_id == own_id or cfg.get('parm_PortTyp', '') == TELNET_TYPE:
            continue
        name = str(cfg.get('parm_PortName', '') or '').strip()
        typ = cfg.get('parm_PortTyp', '')
        result.append((port_id, f"{port_id}  {name} ({typ})" if name else f"{port_id}  ({typ})"))
    return result


def bind_hint(bind: str):
    """ (state tag, text key) under the bind address (decision 6: 0.0.0.0 + hint). """
    bind = str(bind or '').strip()
    if bind in ('', '0.0.0.0', '::', '*'):
        return 'wait', 'tn_hint_bind_all'
    if bind in ('127.0.0.1', 'localhost', '::1') or bind.startswith('127.'):
        return 'up', 'tn_hint_bind_local'
    return 'off', 'tn_hint_bind_addr'


def port_state(port, is_new: bool = False, unknown: bool = False):
    """ (state tag, text key) of the port in the header. unknown: the core gave no answer (GCV-11) - not 'not set
    up', which reads like a fault of the port; 'wait' asks again """
    if is_new:
        return 'off', 'pset_state_new'
    if port is None and unknown:
        return 'wait', 'pset_state_unknown'
    if port is None:
        return 'down', 'pset_state_not_init'
    if getattr(port, 'device_is_running', False):
        return 'up', 'pset_state_running'
    if getattr(port, 'device_state', '') == 'reconnecting':
        return 'wait', 't2e_dev_state_reconnecting'     # U2c B1 (DEV-TNC): device restart with backoff
    return 'down', 'pset_state_not_running'


def port_state_args(port) -> tuple:
    """ format args of the port_state text (U2c B1: attempt number while reconnecting) """
    if port is not None and getattr(port, 'device_state', '') == 'reconnecting':
        status = getattr(port, 'device_status', None)
        retries = status().get('retries', 0) if callable(status) else 0
        return (int(retries or 0) + 1,)
    return ()


def fmt_duration(seconds) -> str:
    try:
        seconds = max(0, int(seconds))
    except (TypeError, ValueError):
        return '?'
    hours, rest = divmod(seconds, 3600)
    minutes, secs = divmod(rest, 60)
    return f'{hours}:{minutes:02d}:{secs:02d}'


def session_rows(sessions, now: float = None) -> list:
    now = time.time() if now is None else now
    rows = []
    for sess in sorted(sessions or [], key=lambda s: str(s.get('call', ''))):
        since = float(sess.get('since', 0) or 0)
        rows.append((str(sess.get('call', '')), str(sess.get('ip', '')),
                     time.strftime('%H:%M:%S', time.localtime(since)) if since else '-',
                     fmt_duration(now - since) if since else '-',
                     int(sess.get('rx', 0) or 0), int(sess.get('tx', 0) or 0)))
    return rows


EVENT_KEYS = dict(connect='tn_ev_connect', rejected='tn_ev_rejected', login_ok='tn_ev_login_ok',
                  login_fail='tn_ev_login_fail', logout='tn_ev_logout')
REASON_KEYS = dict(bad_pw='tn_rs_bad_pw', unknown='tn_rs_unknown', blocked='tn_rs_blocked',
                   call_blocked='tn_rs_call_blocked', off='tn_rs_off', busy='tn_rs_busy', no_node='tn_rs_no_node',
                   timeout='tn_rs_timeout', limit='tn_rs_limit', limit_ip='tn_rs_limit_ip', banned='tn_rs_banned',
                   locked='tn_rs_locked', limit_log='tn_rs_limit_log')
MODE_KEYS = dict(password='tn_mode_password', call='tn_mode_call')
FAIL_KINDS = ('login_fail', 'rejected')


def event_detail(get, entry: dict) -> str:
    kind = entry.get('k', '')
    detail = entry.get('d') or {}
    if kind == 'logout':
        return get('tn_log_logout').format(fmt_duration(detail.get('dur', 0)), detail.get('rx', 0),
                                           detail.get('tx', 0))
    if kind in FAIL_KINDS:
        reason = str(detail.get('reason', ''))
        if reason.startswith('probe:'):
            return get('tn_rs_probe').format(reason[6:])
        return get(REASON_KEYS[reason]) if reason in REASON_KEYS else reason
    if kind == 'login_ok':
        mode = str(detail.get('mode', ''))
        return get(MODE_KEYS[mode]) if mode in MODE_KEYS else mode
    return ''


def log_rows(get, entries, limit: int = 1000) -> list:
    """ Newest first: (time, event, call, ip, detail, state tag). """
    rows = []
    for entry in list(entries or [])[-limit:][::-1]:
        kind = entry.get('k', '')
        tag = 'down' if kind in FAIL_KINDS else ('up' if kind == 'login_ok' else 'off')
        rows.append((date_fmt.strftime('%d.%m.%y %H:%M:%S', time.localtime(entry.get('t', 0))),
                     get(EVENT_KEYS[kind]) if kind in EVENT_KEYS else kind,
                     str(entry.get('c') or '-'), str(entry.get('ip') or '-'), event_detail(get, entry), tag))
    return rows


def _same(a, b) -> bool:
    """ equal also when one side is a tuple and the other a list (JSON) """
    if isinstance(a, (list, tuple)) and isinstance(b, (list, tuple)):
        return len(a) == len(b) and all(_same(x, y) for x, y in zip(a, b))
    if isinstance(a, dict) and isinstance(b, dict):
        return a.keys() == b.keys() and all(_same(a[k], b[k]) for k in a)
    return a == b


def mask_changes(base: dict, new: dict) -> dict:
    """ PRIO 17 P1b: {key: value} of new that differ from base. base = collect() of the unchanged form, so
    defaults collect() fills in (keys the stored config lacks, tuple vs list) are no change. """
    return {key: value for key, value in new.items() if key not in base or not _same(base[key], value)}


def keys_of_groups(groups) -> set:
    """ PRIO 17 P1b: config keys the field groups of device_model/agw_model write (R34, 45a, G6). The PRP
    admin form refuses changes of these keys when their group is not shown remotely (local device matters
    such as the TNC probe). """
    keys = set()
    keys |= device_model.group_keys(groups)
    if agw_model.GROUP in groups:
        keys |= set(agw_model.DEFAULTS)
    return keys
