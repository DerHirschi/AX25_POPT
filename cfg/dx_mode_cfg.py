"""
Settings of the DX mode (PRIO 53, core/dx_mode.py of DEV-Core; planung/AUTOMATION/SKIZZE_DXMODUS.md section 3.1).
Tk-free core module. Config key 'dx_mode_cfg', local only (cfg/schema LOCAL_ONLY_SECTIONS).

    POPT_CFG.get_dx_mode_cfg() -> normalized copy

ports             [] = port of the DX alarm; else a fixed list (core/dx_mode keeps radio ports only)
auto_on_dx_alarm  start with a DX alarm (X1: default OFF, by hand only)
auto_reasons      X-H: station alarm reasons that start it (with auto_on_dx_alarm); default ['dx'], X10
tail_min          after the DX alarm ends (only when the alarm switched the mode on)
max_min           maximum time, then the mode ends (X7: 2 h)
beacons_off       E2 + E3 (+ APRS beacons X4)
bbs_fwd_off       E4
nodes_factor      E5: 1 = normal, n = full NODES reports to N+ neighbours n times less often (at most 4)
ft_pause          E6
text_variant      E7: station text variant while active ('' = none), a name of cfg/station_text_cfg
port_params       E8: {port_id: {'paclen': .., 'maxframe': .., 'eax_maxframe': ..}} while active

The defaults equal core/dx_mode.DX_DEFAULTS (DEV-Core X-A, aff4be46). Normalizing: unknown keys are dropped,
a value of the wrong type gives the default, numbers are clamped, invalid ports and port parameters dropped.
"""
from cfg.constant import MAX_PORTS
from cfg.station_text_cfg import valid_variant

CFG_KEY = 'dx_mode_cfg'

LIMITS = {
    'tail_min':     (0, 240),
    'max_min':      (5, 480),
    'nodes_factor': (1, 4),     # DEV-NetRom reads 0 as 1 (normal), CORE>CONFIG-10
}
SWITCHES = ('auto_on_dx_alarm', 'beacons_off', 'bbs_fwd_off', 'ft_pause')
# X-H (CORE>CONFIG-19): station alarm reasons of core/station_alarm.REASONS without the flood summary 'more'.
# Written out here (no core import in cfg); tests/test_cfg_dx_mode_reasons.py checks they stay equal.
AUTO_REASONS = ('new', 'back', 'rare', 'dx', 'unknown', 'list')
AUTO_REASONS_DEFAULT = ('dx',)
# overlay values per port: the same limits as the port settings (ax25/ax25_ports/port_limits.PORT_LIMITS,
# ax25/ax25_l3/eax_config.EAX_LIMITS). Written out here: cfg.popt_config imports this module, and importing
# the ax25 package from there is a circular import. tests/test_cfg_dx_mode.py checks they stay equal.
PORT_PARAM_LIMITS = {
    'paclen':       (30, 256),
    'maxframe':     (1, 63),
    'eax_maxframe': (1, 63),
}


def getNew_dx_mode_cfg() -> dict:
    return dict(
        ports=[],
        auto_on_dx_alarm=False,
        auto_reasons=list(AUTO_REASONS_DEFAULT),
        tail_min=10,
        max_min=120,
        beacons_off=True,
        bbs_fwd_off=True,
        nodes_factor=2,
        ft_pause=True,
        text_variant='dx',
        port_params={},
    )


def _is_int(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _port_id(value):
    if isinstance(value, bool):
        return None
    try:
        port = int(value)
    except (TypeError, ValueError):
        return None
    return port if 0 <= port < MAX_PORTS else None


def _port_params(raw) -> dict:
    """ {port_id: {key: int}}; unknown keys and invalid ports dropped, values clamped, empty ports dropped """
    if not isinstance(raw, dict):
        return {}
    result = {}
    for port, params in raw.items():
        port = _port_id(port)
        if port is None or not isinstance(params, dict):
            continue
        clean = {}
        for key, (low, high) in PORT_PARAM_LIMITS.items():
            if _is_int(params.get(key)):
                clean[key] = min(max(params[key], low), high)
        if clean:
            result[port] = clean
    return result


def normalize_auto_reasons(raw) -> list:
    """ list of known reasons in AUTO_REASONS order, no doubles; missing, broken or empty -> the default """
    if not isinstance(raw, (list, tuple)):
        return list(AUTO_REASONS_DEFAULT)
    wanted = {value for value in raw if isinstance(value, str)}
    reasons = [reason for reason in AUTO_REASONS if reason in wanted]
    return reasons or list(AUTO_REASONS_DEFAULT)


def normalize_dx_mode_cfg(raw) -> dict:
    """ Config value -> a new, valid dict with exactly the known keys """
    raw = raw if isinstance(raw, dict) else {}
    result = getNew_dx_mode_cfg()
    for key in SWITCHES:
        if isinstance(raw.get(key), bool):
            result[key] = raw[key]
    for key, (low, high) in LIMITS.items():
        if _is_int(raw.get(key)):
            result[key] = min(max(raw[key], low), high)
    ports = raw.get('ports')
    if isinstance(ports, (list, tuple)):
        result['ports'] = sorted({p for p in (_port_id(v) for v in ports) if p is not None})
    result['auto_reasons'] = normalize_auto_reasons(raw.get('auto_reasons'))
    variant = raw.get('text_variant')
    if variant == '' or valid_variant(variant):
        result['text_variant'] = variant
    if 'port_params' in raw:
        result['port_params'] = _port_params(raw['port_params'])
    return result
