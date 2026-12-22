"""
Configuration of a TNC2-EMU port (spec §2): port config key 'parm_tnc2emu' (dict).

normalize_tnc2emu_cfg() never raises: unknown or bad values fall back to the defaults or are clamped.
validate_tnc2emu_cfg() lists the problems for the GUI (no silent clamping there).
"""
from .channels import ChannelTable
from .commands import TF_DEFAULTS, TFState, TFCommands
from .tf_text import R_OK
from .transport import parse_ser_format, LOCAL_BINDS, norm_bind

PORT_TYPE = 'TNC2-EMU'
# port types the emulator cannot use as its radio port: no AX.25 links behind them (virtual ports;
# the mesh ports carry UI frames only) - review R20a SOLL-2
NOT_RADIO_TYPES = ('TELNET', PORT_TYPE, 'MESHTASTIC', 'MESHCORE')
TRANSPORTS = ('tcp', 'pty', 'serial')
START_MODES = ('terminal', 'host', 'kiss', 'tapr')
RADIO_PARAMS = ('virtual', 'port')
KISS_MODES = ('bridge', 'virtual')
CHANNELS_MIN, CHANNELS_MAX = 1, 27
SER_BAUDS = (1200, 2400, 4800, 9600, 19200, 38400, 57600, 115200)
CALL_MAX = 9                    # CALL-15
MONITOR_FLAGS = 'IUSC'          # 'M': monitor frame types (spec §5)


def getNew_tnc2emu_cfg() -> dict:
    return dict(
        transport='tcp',
        tcp_bind='127.0.0.1',
        tcp_port=10093,
        pty_link='',
        ser_dev='',
        ser_baud=9600,
        ser_format='8N1',
        ser_rtscts=False,
        radio_port=-1,
        channels=10,
        mycalls=[],
        start_mode='terminal',
        radio_params='virtual',
        kiss_mode='bridge',
        resync_timeout=0,
        tf_defaults={},
    )


def _choice(value, choices, default):
    value = str(value or '').lower()
    return value if value in choices else default


def _int(value, default, low, high):
    try:
        return max(low, min(high, int(value)))
    except (TypeError, ValueError):
        return default


def _calls(value) -> list:
    out = []
    if isinstance(value, str):
        value = value.replace(',', ' ').split()
    if not isinstance(value, (list, tuple)):
        return out
    for call in value:
        call = str(call or '').strip().upper()
        if call and len(call) <= CALL_MAX and call not in out:
            out.append(call)
    return out


def tf_default_value(key: str, value, channels: int = CHANNELS_MAX):
    """ One TF start value (E1): the value as the emulator keeps it, or None if the TF command would refuse
    it. The number is set with the command itself, so the limits are the same as for ESC/hostmode. """
    key = str(key or '').strip().upper()
    if key not in TF_DEFAULTS and key != 'Y':
        return None
    text = str(value if value is not None else '').strip()
    if key == 'M':
        flags = text.upper()
        return flags if all(c in MONITOR_FLAGS for c in flags) else None
    if not text.isdigit() or len(text) > 6:
        return None
    number = int(text)
    channels = max(CHANNELS_MIN, min(CHANNELS_MAX, int(channels or CHANNELS_MAX)))
    state = TFState(channels)
    try:
        res = TFCommands(state, ChannelTable(channels), None).execute(0, f'{key} {number}'.encode(), True)
    except Exception:              # a value the command parser chokes on is no start value: refuse it
        return None
    if res.code != R_OK or state.v.get(key) != number:
        return None                 # refused, or a command that keeps no start value (U)
    return number


def _tf_defaults(value, channels: int = CHANNELS_MAX) -> dict:
    out = {}
    if not isinstance(value, dict):
        return out
    for key, val in value.items():
        checked = tf_default_value(key, val, channels)
        if checked is not None:
            out[str(key).strip().upper()] = checked
    return out


def normalize_tnc2emu_cfg(cfg) -> dict:
    result = getNew_tnc2emu_cfg()
    if not isinstance(cfg, dict):
        return result
    result['transport'] = _choice(cfg.get('transport'), TRANSPORTS, 'tcp')
    result['tcp_bind'] = norm_bind(cfg.get('tcp_bind'))
    result['tcp_port'] = _int(cfg.get('tcp_port'), 10093, 0, 65535)     # 0: any free port (tests)
    result['pty_link'] = str(cfg.get('pty_link', '') or '').strip()
    result['ser_dev'] = str(cfg.get('ser_dev', '') or '').strip()
    result['ser_baud'] = _int(cfg.get('ser_baud'), 9600, 50, 4000000)
    try:
        parse_ser_format(cfg.get('ser_format', '8N1'))
        result['ser_format'] = str(cfg.get('ser_format') or '8N1').upper()
    except ValueError:
        result['ser_format'] = '8N1'
    result['ser_rtscts'] = bool(cfg.get('ser_rtscts', False))
    result['radio_port'] = _int(cfg.get('radio_port'), -1, -1, 9999)
    result['channels'] = _int(cfg.get('channels'), 10, CHANNELS_MIN, CHANNELS_MAX)
    result['mycalls'] = _calls(cfg.get('mycalls', []))
    result['start_mode'] = _choice(cfg.get('start_mode'), START_MODES, 'terminal')
    result['radio_params'] = _choice(cfg.get('radio_params'), RADIO_PARAMS, 'virtual')
    result['kiss_mode'] = _choice(cfg.get('kiss_mode'), KISS_MODES, 'bridge')
    result['resync_timeout'] = _int(cfg.get('resync_timeout'), 0, 0, 3600)
    result['tf_defaults'] = _tf_defaults(cfg.get('tf_defaults', {}), result['channels'])
    return result


def validate_tnc2emu_cfg(cfg: dict, port_ids=(), own_port_id: int = -1, whitelist_active=False) -> list:
    """ Problems as (key, text) for the GUI; [] = fine. """
    problems = []
    if not isinstance(cfg, dict):
        return [('cfg', 'no configuration')]
    if cfg.get('transport') not in TRANSPORTS:
        problems.append(('transport', f"unknown transport {cfg.get('transport')!r}"))
    if cfg.get('transport') == 'tcp':
        port = cfg.get('tcp_port')
        if not isinstance(port, int) or not 1 <= port <= 65535:
            problems.append(('tcp_port', f'TCP port {port!r} out of range'))
        if cfg.get('tcp_bind') not in LOCAL_BINDS and not whitelist_active:
            problems.append(('tcp_bind', 'other address than 127.0.0.1 needs the security whitelist "tnc_emu"'))
    if cfg.get('transport') == 'serial':
        if not cfg.get('ser_dev'):
            problems.append(('ser_dev', 'no serial device'))
        try:
            parse_ser_format(cfg.get('ser_format'))
        except ValueError:
            problems.append(('ser_format', f"bad serial format {cfg.get('ser_format')!r}"))
    radio = cfg.get('radio_port', -1)
    if radio == own_port_id or (port_ids and radio not in port_ids):
        problems.append(('radio_port', f'radio port {radio!r} is not a radio port'))
    channels = cfg.get('channels')
    if not isinstance(channels, int) or not CHANNELS_MIN <= channels <= CHANNELS_MAX:
        problems.append(('channels', f'channels {channels!r} not in {CHANNELS_MIN}..{CHANNELS_MAX}'))
    if not cfg.get('mycalls'):
        problems.append(('mycalls', 'no callsign: the client cannot connect (I)'))
    return problems
