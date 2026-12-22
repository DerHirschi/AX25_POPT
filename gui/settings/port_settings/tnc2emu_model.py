"""
Port settings, TNC2 emulator (port type TNC2-EMU, DEV-TNC T8) - Tk-free model.

The form is a plain dict of widget values (strings and bools), see tnc2emu_form(). collect() turns it
into parm_tnc2emu (ax25/ax25_ports/tnc_emu/config.py) plus errors as (field, text key, format args) like
gui/settings/port_settings/model.py. Text keys: cfg/string_tab_tnc2emu.py (prefix t2e_).

Calls (spec §2, F-3): the client's callsigns (mycalls) are PoPT stations with the CLI type 'TNC' on the
radio port. plan_mycalls() says which stations to create and which calls the radio port gets; a call that
is already a PoPT station of another CLI type is an error (no second L2 on the same call).
"""
from ax25.ax25_ports.tnc_emu.config import (
    normalize_tnc2emu_cfg, TRANSPORTS, START_MODES, RADIO_PARAMS, KISS_MODES, CHANNELS_MIN, CHANNELS_MAX,
    CALL_MAX, SER_BAUDS, PORT_TYPE, NOT_RADIO_TYPES, tf_default_value,
)
from ax25.ax25_ports.tnc_emu.commands import TF_DEFAULTS
from ax25.ax25_ports.tnc_emu.transport import LOCAL_BINDS, parse_ser_format, norm_bind, pty_available
import os

from cfg.constant import CLI_TYP_TNC

TCP_PORT_RANGE = (1, 65535)
RESYNC_RANGE = (0, 3600)

INTERN_RADIO = -2                   # form/parm value 'internal (no radio)' until the pair exists (T11)
INTERN_PREFIX = 'INTERN: '
INTERN_TYPE = 'INTERN'
INTERN_CALL = 'TNC2'                # default client call behind the internal pair
INTERN_BAUD = 19200                 # L2 timers of the pair (memory link): 1200 delayed the first data ~10 s

FORM_TEXT = ('transport', 'tcp_bind', 'tcp_port', 'pty_link', 'ser_dev', 'ser_baud', 'ser_format',
             'radio_port', 'channels', 'mycalls', 'start_mode', 'radio_params', 'kiss_mode', 'resync_timeout',
             'tf_text')
FORM_BOOL = ('ser_rtscts',)


# ------------------------------------------------------------------ choices
def radio_port_choice(port_id: int, cfg: dict) -> str:
    name = str((cfg or {}).get('parm_PortName', '') or '')
    return f'{port_id}: {name}' if name else str(port_id)


def radio_port_choices(port_cfgs: dict, own_id: int, intern_label: str = '') -> list:
    """ Ports the emulator can serve: every port except itself, virtual ports and mesh ports.
    intern_label: last choice 'internal (no radio)' (T11): saving creates an INTERN port pair. """
    out = []
    for port_id in sorted(port_cfgs or {}):
        cfg = port_cfgs[port_id] or {}
        if port_id == own_id or cfg.get('parm_PortTyp', '') in NOT_RADIO_TYPES:
            continue
        out.append(radio_port_choice(port_id, cfg))
    if intern_label:
        out.append(INTERN_PREFIX + intern_label)
    return out


def real_radio_choices(radio_choices) -> list:
    return [choice for choice in radio_choices or () if parse_radio_choice(choice) != INTERN_RADIO]


def parse_radio_choice(text):
    if str(text or '').startswith(INTERN_PREFIX):
        return INTERN_RADIO
    try:
        return int(str(text).split(':', 1)[0].strip())
    except (TypeError, ValueError):
        return None


# ------------------------------------------------------------------ TF start values (E1)
def tf_text(values) -> str:
    """ tf_defaults -> 'T 30  W 10  @T3 30000' in the order of the TF table """
    values = dict(values or {})
    order = [key for key in TF_DEFAULTS if key in values] + (['Y'] if 'Y' in values else [])
    return '  '.join(f'{key} {values[key]}' if str(values[key]) != '' else f'{key} -' for key in order)


def parse_tf_text(text, channels=CHANNELS_MAX):
    """ 'T 30, W=10 @t3 30000' -> (tf_defaults, refused parts). Pairs of TF command and value; ',', ';'
    and '=' count as spaces. 'M -' sets no monitor flags. """
    words = str(text or '').replace(',', ' ').replace(';', ' ').replace('=', ' ').split()
    values, bad = {}, []
    pos = 0
    while pos < len(words):
        key = words[pos].upper()
        if pos + 1 >= len(words):
            bad.append(words[pos])
            break
        value = words[pos + 1]
        checked = tf_default_value(key, '' if key == 'M' and value == '-' else value, channels)
        if checked is None:
            bad.append(f'{words[pos]} {value}')
        else:
            values[key] = checked
        pos += 2
    return values, bad


# ------------------------------------------------------------------ clashes with other ports (E2)
WILD_BINDS = ('', '0.0.0.0', '::')
TCP_SERVER_TYPES = ('TELNET', 'TNC-EMU-TCP-SRV')     # other PoPT ports that listen on (bind, TCP port)
SERIAL_TYPES = ('KISSSER',)                          # other PoPT ports that open parm_PortParm[0]


def _port_parm(cfg: dict) -> tuple:
    return tuple(cfg.get('parm_PortParm', ('', 0)) or ('', 0)) + ('', 0)


def _binds_overlap(a, b) -> bool:
    a, b = str(a or '').strip(), str(b or '').strip()
    return a == b or a in WILD_BINDS or b in WILD_BINDS


def _same_path(a, b) -> bool:
    a, b = str(a or '').strip(), str(b or '').strip()
    if not a or not b:
        return False
    return os.path.normpath(a) == os.path.normpath(b) or os.path.realpath(a) == os.path.realpath(b)


def clash_errors(cfg: dict, port_cfgs: dict, own_id: int = -1) -> list:
    """ Another port already uses what this emulator wants (E2): TCP port (Telnet, KISS TCP server, other
    emulator), PTY link (other emulator) or serial device (KISS serial port, other emulator).
    [(field, text key, (port label,))] """
    errors = []
    transport = cfg.get('transport')
    for port_id in sorted(port_cfgs or {}):
        other = port_cfgs[port_id] or {}
        if port_id == own_id or not other:
            continue
        typ = other.get('parm_PortTyp', '')
        parm = _port_parm(other)
        emu = normalize_tnc2emu_cfg(other.get('parm_tnc2emu')) if typ == PORT_TYPE else None
        label = radio_port_choice(port_id, other)
        if transport == 'tcp':
            listen = None
            if typ in TCP_SERVER_TYPES:
                listen = (parm[0], _int(parm[1]))
            elif emu and emu['transport'] == 'tcp':
                listen = (emu['tcp_bind'], emu['tcp_port'])
            if listen and listen[1] == cfg.get('tcp_port') and _binds_overlap(listen[0], cfg.get('tcp_bind')):
                errors.append(('tcp_port', 't2e_err_clash', (label,)))
        elif transport == 'pty' and emu and emu['transport'] == 'pty':
            if _same_path(emu['pty_link'], cfg.get('pty_link')):
                errors.append(('pty_link', 't2e_err_clash', (label,)))
        elif transport == 'serial':
            device = parm[0] if typ in SERIAL_TYPES else (emu['ser_dev'] if emu and emu['transport'] == 'serial'
                                                         else '')
            if _same_path(device, cfg.get('ser_dev')):
                errors.append(('ser_dev', 't2e_err_clash', (label,)))
    return errors


def pty_link_problem(link: str):
    """ E3: what would keep the PTY transport from making the link (transport.PtyTransport._make_link)?
    Text key or None. An existing link is replaced at start; missing folders are created. """
    link = str(link or '').strip()
    if not link:
        return None
    if os.path.lexists(link) and not os.path.islink(link):
        return 't2e_err_pty_exists'
    folder = os.path.dirname(os.path.abspath(link))
    while folder and not os.path.exists(folder):
        parent = os.path.dirname(folder)
        if parent == folder:
            break
        folder = parent
    if not os.path.isdir(folder) or not os.access(folder, os.W_OK | os.X_OK):
        return 't2e_err_pty_folder'
    return None


def _saved_port_cfgs() -> dict:
    try:
        from cfg.popt_config import POPT_CFG
        return POPT_CFG.get_port_CFGs()
    except Exception:              # no main config (tools, tests): nothing to compare with
        return {}


def parse_calls(text) -> list:
    """ 'md1abc, MD1ABC-1 md1abc' -> ['MD1ABC', 'MD1ABC-1'] (order kept, no doubles). """
    out = []
    for call in str(text or '').replace(',', ' ').replace(';', ' ').split():
        call = call.upper()
        if call not in out:
            out.append(call)
    return out


def valid_call(call: str) -> bool:
    base, _sep, ssid = call.partition('-')
    if not 3 <= len(base) <= 6 or not base.isalnum() or not any(c.isdigit() for c in base):
        return False
    if _sep and not (ssid.isdigit() and 0 <= int(ssid) <= 15 and str(int(ssid)) == ssid):
        return False
    return len(call) <= CALL_MAX


# ------------------------------------------------------------------ form
def tnc2emu_form(parm, port_cfgs=None) -> dict:
    cfg = normalize_tnc2emu_cfg(parm)
    radio = cfg['radio_port']
    radio_text = radio_port_choice(radio, (port_cfgs or {}).get(radio, {})) if radio >= 0 else ''
    return dict(
        transport=cfg['transport'], tcp_bind=cfg['tcp_bind'], tcp_port=str(cfg['tcp_port']),
        pty_link=cfg['pty_link'], ser_dev=cfg['ser_dev'], ser_baud=str(cfg['ser_baud']),
        ser_format=cfg['ser_format'], ser_rtscts=bool(cfg['ser_rtscts']), radio_port=radio_text,
        channels=str(cfg['channels']), mycalls=' '.join(cfg['mycalls']), start_mode=cfg['start_mode'],
        radio_params=cfg['radio_params'], kiss_mode=cfg['kiss_mode'],
        resync_timeout=str(cfg['resync_timeout']), tf_defaults=dict(cfg['tf_defaults']),
        tf_text=tf_text(cfg['tf_defaults']),
    )


def _int(text):
    try:
        return int(str(text).strip())
    except (TypeError, ValueError):
        return None


def collect(form: dict, port_ids=(), own_id: int = -1, whitelist_active=None, port_cfgs=None):
    """ Form -> (parm_tnc2emu, errors [(field, text key, args)]).
    whitelist_active None: asked from the security system (transport.whitelist_active).
    port_cfgs None: the saved ports of the main config, for the clash check (E2). """
    if whitelist_active is None:
        from ax25.ax25_ports.tnc_emu.transport import whitelist_active as _wl
        try:
            whitelist_active = _wl()
        except Exception:
            whitelist_active = False
    errors = []
    raw = {}
    raw['transport'] = form.get('transport') if form.get('transport') in TRANSPORTS else 'tcp'
    raw['tcp_bind'] = norm_bind(form.get('tcp_bind'))
    raw['pty_link'] = str(form.get('pty_link', '') or '').strip()
    raw['ser_dev'] = str(form.get('ser_dev', '') or '').strip()
    raw['ser_format'] = str(form.get('ser_format', '') or '').strip().upper() or '8N1'
    raw['ser_rtscts'] = bool(form.get('ser_rtscts'))
    for key, choices in (('start_mode', START_MODES), ('radio_params', RADIO_PARAMS), ('kiss_mode', KISS_MODES)):
        raw[key] = form.get(key) if form.get(key) in choices else choices[0]
    raw['tf_defaults'] = dict(form.get('tf_defaults') or {})

    transport = raw['transport']
    port = _int(form.get('tcp_port'))
    if transport == 'tcp':
        if port is None:
            errors.append(('tcp_port', 't2e_err_number', ()))
        elif not TCP_PORT_RANGE[0] <= port <= TCP_PORT_RANGE[1]:
            errors.append(('tcp_port', 't2e_err_range', TCP_PORT_RANGE))
        if raw['tcp_bind'] not in LOCAL_BINDS and not whitelist_active:
            errors.append(('tcp_bind', 't2e_err_bind', ()))
    raw['tcp_port'] = port if port is not None else 0
    if transport == 'pty' and raw['pty_link'] and not raw['pty_link'].startswith('/'):
        errors.append(('pty_link', 't2e_err_pty_link', ()))
    elif transport == 'pty' and pty_link_problem(raw['pty_link']):
        errors.append(('pty_link', pty_link_problem(raw['pty_link']), (raw['pty_link'],)))
    baud = _int(form.get('ser_baud'))
    if transport == 'serial':
        if not raw['ser_dev']:
            errors.append(('ser_dev', 't2e_err_ser_dev', ()))
        if baud not in SER_BAUDS:
            errors.append(('ser_baud', 't2e_err_baud', ()))
        try:
            parse_ser_format(raw['ser_format'])
        except ValueError:
            errors.append(('ser_format', 't2e_err_ser_format', ()))
    raw['ser_baud'] = baud if baud in SER_BAUDS else 9600

    radio = parse_radio_choice(form.get('radio_port'))
    if radio != INTERN_RADIO and (radio is None or radio == own_id or (port_ids and radio not in port_ids)):
        errors.append(('radio_port', 't2e_err_radio', ()))
    raw['radio_port'] = radio if radio is not None else -1

    channels = _int(form.get('channels'))
    if channels is None or not CHANNELS_MIN <= channels <= CHANNELS_MAX:
        errors.append(('channels', 't2e_err_range', (CHANNELS_MIN, CHANNELS_MAX)))
    raw['channels'] = channels

    calls = parse_calls(form.get('mycalls'))
    if radio == INTERN_RADIO and not calls:
        calls = [INTERN_CALL]               # T11: the client station 'TNC2' behind the internal pair
    bad = [call for call in calls if not valid_call(call)]
    if bad:
        errors.append(('mycalls', 't2e_err_call', (', '.join(bad),)))
    elif not calls:
        errors.append(('mycalls', 't2e_err_no_call', ()))
    raw['mycalls'] = calls

    resync = _int(form.get('resync_timeout'))
    if resync is None or not RESYNC_RANGE[0] <= resync <= RESYNC_RANGE[1]:
        errors.append(('resync_timeout', 't2e_err_range', RESYNC_RANGE))
    raw['resync_timeout'] = resync or 0

    if 'tf_text' in form:
        tf_channels = channels if channels is not None and CHANNELS_MIN <= channels <= CHANNELS_MAX else CHANNELS_MAX
        raw['tf_defaults'], bad = parse_tf_text(form.get('tf_text'), tf_channels)
        if bad:
            errors.append(('tf_text', 't2e_err_tf', ('; '.join(bad),)))
    cfg = normalize_tnc2emu_cfg(raw)
    if not any(field in ('tcp_port', 'pty_link', 'ser_dev') for field, _key, _args in errors):
        errors += clash_errors(cfg, _saved_port_cfgs() if port_cfgs is None else port_cfgs, own_id)
    if radio == INTERN_RADIO:
        cfg['radio_port'] = INTERN_RADIO    # only until saving: create_intern_pair() puts the real port in
    return cfg, errors


# ------------------------------------------------------------------ hints
def transport_hint(form: dict):
    """ (state, text key) under the transport fields (review R19f TNC-S4). """
    transport = form.get('transport')
    if transport == 'tcp':
        if norm_bind(form.get('tcp_bind')) in LOCAL_BINDS:
            return 'wait', 't2e_hint_tcp_local'
        return 'wait', 't2e_hint_tcp_net'
    if transport == 'pty':
        return 'up', 't2e_hint_pty'
    return 'up', 't2e_hint_serial'


def transports_offered(current=None, has_pty=None) -> tuple:
    """ P14 (platform audit r42 part 3): the client transports for the box; 'pty' only where a pseudo terminal
        exists (not on Windows) - unless it is the saved value, the user must see what is set """
    if has_pty is None:
        has_pty = pty_available()
    return tuple(t for t in TRANSPORTS if t != 'pty' or has_pty or current == 'pty')


def live_device(port) -> tuple:
    """ L15 (gap audit r42 part 2): (device the client opens, what is wrong) of the running port; ('', '') none.
        Tk-free. The pty name /dev/pts/N changes with every start and stood only in the log. """
    transport = getattr(port, 'transport', None)
    if transport is None:
        return '', ''
    try:
        return str(transport.device_name() or ''), str(getattr(transport, 'problem', '') or '')
    except Exception:      # a half torn down transport: show nothing, the settings window must open
        return '', ''


def kiss_hint(form: dict):
    return ('wait', 't2e_hint_bridge') if form.get('kiss_mode') == 'bridge' else ('up', 't2e_hint_virtual')


def radio_hint(radio_choices, selected='') -> tuple:
    """ (state, text key) under the radio port box (user report 21.12.: 'virtual' read as 'no radio port needed').
        No port to choose: say so instead of an empty list. 'internal' chosen: say what saving creates. """
    if parse_radio_choice(selected) == INTERN_RADIO:
        return 'up', 't2e_hint_intern'
    if not real_radio_choices(radio_choices):
        return 'down', 't2e_hint_no_radio'
    return 'up', 't2e_hint_radio'


def radio_error_key(radio_choices) -> str:
    """ Text key of the 'radio port' error: none chosen, or none there to choose """
    return 't2e_err_radio' if real_radio_choices(radio_choices) else 't2e_err_no_radio'


# ------------------------------------------------------------------ callsigns -> PoPT stations
def plan_mycalls(mycalls, stat_cfgs: dict, radio_station_calls=()):
    """ -> (stations to create [call], StationCalls of the radio port, errors [(field, key, args)]).
    A call that is a station of another CLI type is refused (no second L2 on the same call). """
    errors = []
    create = []
    radio_calls = list(radio_station_calls or [])
    for call in mycalls:
        stat = (stat_cfgs or {}).get(call)
        if stat is None:
            create.append(call)
        elif stat.get('stat_parm_cli', '') != CLI_TYP_TNC:
            errors.append(('mycalls', 't2e_err_call_used', (call, stat.get('stat_parm_cli', ''))))
            continue
        if call not in radio_calls:
            radio_calls.append(call)
    return create, radio_calls, errors


def tnc_station_cfg(call: str, base: dict) -> dict:
    """ base: getNew_station_cfg() """
    cfg = dict(base)
    cfg.update(stat_parm_Call=call, stat_parm_Name='TNC2-EMU', stat_parm_cli=CLI_TYP_TNC)
    return cfg


def apply_mycalls(store, parm: dict, new_station_cfg, dry_run: bool = False) -> list:
    """ Creates the missing TNC stations and puts the calls on the radio port (store: POPT_CFG).
    dry_run: only the errors (before the port is saved). Calls removed from mycalls keep their stations
    (they may carry user settings); the user deletes them in the station settings. """
    radio = parm.get('radio_port', -1)
    if radio == INTERN_RADIO:
        # T11: the pair is created by create_intern_pair() before the real run; here only the check
        if not dry_run:
            return [('radio_port', 't2e_err_radio', ())]
        if plan_intern_pair(store.get_port_CFGs()) is None:
            return [('radio_port', 't2e_err_no_free_port', ())]
        return plan_mycalls(parm.get('mycalls', []), store.get_stat_CFGs())[2]
    radio_cfg = store.get_port_CFG_fm_id(radio) if radio is not None and radio >= 0 else {}
    if not radio_cfg:
        return [('radio_port', 't2e_err_radio', ())]
    create, radio_calls, errors = plan_mycalls(parm.get('mycalls', []), store.get_stat_CFGs(),
                                               radio_cfg.get('parm_StationCalls', []))
    if errors or dry_run:
        return errors
    for call in create:
        store.set_stat_CFG_fm_conf(tnc_station_cfg(call, new_station_cfg()))
    if radio_calls != list(radio_cfg.get('parm_StationCalls', [])):
        radio_cfg = dict(radio_cfg)
        radio_cfg['parm_StationCalls'] = radio_calls
        store.set_port_CFG_fm_id(radio, radio_cfg)
    return []


# ------------------------------------------------------------------ T11: internal port pair
def plan_intern_pair(port_cfgs: dict, max_ports: int = None):
    """ Two free port numbers (A = PoPT side, B = radio port of the emulator), or None """
    if max_ports is None:
        from cfg.constant import MAX_PORTS as max_ports
    free = [port_id for port_id in range(max_ports) if port_id not in (port_cfgs or {})]
    return (free[0], free[1]) if len(free) >= 2 else None


def intern_pair_cfgs(ids, emu_id: int, new_port_cfg, stat_cfgs: dict, names=('', '')) -> dict:
    """ {port_id: config} of a new INTERN pair. A carries the PoPT stations (not the TNC ones),
    B gets the client calls later (apply_mycalls). new_port_cfg: getNew_port_cfg """
    a_id, b_id = ids
    popt_calls = [call for call, cfg in sorted((stat_cfgs or {}).items())
                  if (cfg or {}).get('stat_parm_cli', '') != CLI_TYP_TNC]
    out = {}
    for port_id, peer, name, calls in ((a_id, b_id, names[0], popt_calls), (b_id, a_id, names[1], [])):
        cfg = dict(new_port_cfg())
        cfg.update(parm_PortNr=port_id, parm_PortTyp=INTERN_TYPE, parm_PortName=name or f'TNC {emu_id} intern',
                   parm_PortParm=('', 0), parm_intern_peer=peer, parm_StationCalls=list(calls),
                   parm_kiss_is_on=False, parm_baud=INTERN_BAUD)
        out[port_id] = cfg
    return out


def create_intern_pair(store, parm: dict, emu_id: int, new_port_cfg, names=('', '')):
    """ Saves a new INTERN pair and makes B the radio port of parm (parm_tnc2emu, changed in place).
    -> (a_id, b_id) or None when there are no two free port numbers. """
    ids = plan_intern_pair(store.get_port_CFGs())
    if ids is None:
        return None
    for port_id, cfg in intern_pair_cfgs(ids, emu_id, new_port_cfg, store.get_stat_CFGs(), names).items():
        store.set_port_CFG_fm_id(port_id, cfg)
    parm['radio_port'] = ids[1]
    return ids


def match_choice(text, choices) -> str:
    """ Saved radio port '3' -> the choice '3: name' of the list (names can change). """
    port_id = parse_radio_choice(text)
    for choice in choices:
        if parse_radio_choice(choice) == port_id:
            return choice
    return str(text or '')
