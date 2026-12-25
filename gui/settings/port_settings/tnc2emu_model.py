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
    CALL_MAX, SER_BAUDS, NOT_RADIO_TYPES, tf_default_value,
)
from ax25.ax25_ports.tnc_emu.emu_const import (     # R60: without the emulator classes
    TF_DEFAULTS, LOCAL_BINDS, parse_ser_format, norm_bind, pty_available,
)
from ax25.ax25_ports.tnc_emu.setup import (  # noqa: F401  (moved to the core for console and wizard, R43 E5/E6)
    INTERN_RADIO, INTERN_TYPE, INTERN_CALL, INTERN_BAUD, clash_errors, pty_link_problem, plan_mycalls,
    tnc_station_cfg, apply_mycalls, plan_intern_pair, intern_pair_cfgs, create_intern_pair, port_label,
)
TCP_PORT_RANGE = (1, 65535)
RESYNC_RANGE = (0, 3600)

INTERN_PREFIX = 'INTERN: '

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


# R58 (CONFIG-87 C4): what the port tab knows of the core and the config (port.tnc_env + the ports of the
# window's mirror), put into the TNC form under this key; collect() and the views take it from there
CORE_KEY = '_core'


def core_env(form: dict) -> dict:
    env = form.get(CORE_KEY) if isinstance(form, dict) else None
    return env if isinstance(env, dict) else {}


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
    whitelist_active None: the core's answer in the form (CORE_KEY), else asked here (transport.whitelist_active).
    port_cfgs None: the ports in the form (CORE_KEY: the window's mirror), for the clash check (E2); without
    them no clash check (a caller without a window). """
    env = core_env(form)
    if whitelist_active is None and 'whitelist_active' in env:
        whitelist_active = bool(env['whitelist_active'])
    if port_cfgs is None:
        port_cfgs = env.get('port_cfgs') or {}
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
        errors += clash_errors(cfg, port_cfgs, own_id)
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
def match_choice(text, choices) -> str:
    """ Saved radio port '3' -> the choice '3: name' of the list (names can change). """
    port_id = parse_radio_choice(text)
    for choice in choices:
        if parse_radio_choice(choice) == port_id:
            return choice
    return str(text or '')
