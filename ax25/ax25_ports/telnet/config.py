"""
Configuration of a Telnet port: port config key 'parm_telnet' (dict) next to the normal port
keys; parm_PortParm = (bind address, TCP port). All limits are set in the port settings GUI
(decision 9). normalize_telnet_cfg() never raises and clamps to the allowed ranges;
validate_telnet_cfg() reports out-of-range values for the GUI (no silent clamping there).
"""
PORT_TYPE = 'TELNET'
DEFAULT_BIND = '0.0.0.0'
DEFAULT_TCP_PORT = 4719

# AX.25 parameters of the virtual link (no radio): written into the port config by the GUI model
# and enforced by TelnetPort at start.
FIXED_PORT_PARAMS = dict(
    parm_PacLen=256,
    parm_MaxFrame=7,
    parm_MaxFrameAuto=False,
    parm_TXD=0,
    parm_baud=115200,
    parm_T2_auto=True,
    parm_kiss_is_on=False,
    parm_kiss_TXD=0,
    parm_kiss_Tail=0,
    parm_axip_Multicast=False,
    parm_kiss_multi_master=-1,
)

# key: (default, min, max) for numbers; other types: (default,)
TELNET_LIMITS = dict(
    max_sessions=(10, 1, 100),
    max_per_ip=(3, 1, 100),
    login_timeout=(60, 10, 600),          # seconds
    idle_timeout=(1800, 0, 86400),        # seconds, 0 = never
    max_attempts=(3, 1, 10),              # failed logins per TCP connection
    fail_lock_count=(5, 1, 100),          # own protection without security system:
    fail_lock_window=(600, 10, 86400),    #   n failed logins of one IP in window seconds
    fail_lock_time=(600, 10, 86400),      #   -> IP locked for lock_time seconds (memory only)
    log_retention=(180, 1, 3650),         # access log, days
)


def getNew_telnet_cfg() -> dict:
    cfg = {key: spec[0] for key, spec in TELNET_LIMITS.items()}
    cfg.update(dict(
        station='',             # NODE station the users connect to (decision 1)
        banner='',              # text before the login prompt
        echo_off=False,         # hide the password with IAC WILL ECHO (off: works with nc/scripts)
        guest_login=False,      # unknown calls may log in without password
        show_monitor=False,     # telnet frames in the monitor (decision 7); never in the MH list
        link_ports='all',       # 'all' or list of port ids telnet users may connect to (decision 8)
    ))
    return cfg


def normalize_telnet_cfg(cfg) -> dict:
    result = getNew_telnet_cfg()
    if not isinstance(cfg, dict):
        return result
    for key, (default, low, high) in TELNET_LIMITS.items():
        try:
            result[key] = max(low, min(high, int(cfg.get(key, default))))
        except (TypeError, ValueError):
            result[key] = default
    result['station'] = str(cfg.get('station', '') or '').strip().upper()
    result['banner'] = str(cfg.get('banner', '') or '')[:2000]
    for key in ('echo_off', 'guest_login', 'show_monitor'):
        result[key] = bool(cfg.get(key, result[key]))
    link_ports = cfg.get('link_ports', 'all')
    if isinstance(link_ports, (list, tuple, set)):
        ports = []
        for port_id in link_ports:
            try:
                port_id = int(port_id)
            except (TypeError, ValueError):
                continue
            if port_id not in ports:
                ports.append(port_id)
        result['link_ports'] = sorted(ports)
    else:
        result['link_ports'] = 'all'
    return result


def validate_telnet_cfg(cfg: dict) -> list:
    """ [(key, error_key)] for the GUI; empty list = ok. """
    errors = []
    for key, (_default, low, high) in TELNET_LIMITS.items():
        try:
            value = int(cfg.get(key))
        except (TypeError, ValueError):
            errors.append((key, 'tn_err_number'))
            continue
        if not low <= value <= high:
            errors.append((key, 'tn_err_range'))
    if not str(cfg.get('station', '') or '').strip():
        errors.append(('station', 'tn_err_station'))
    return errors


def link_port_allowed(cfg: dict, port_id: int) -> bool:
    ports = cfg.get('link_ports', 'all')
    if ports == 'all':
        return True
    try:
        return int(port_id) in ports
    except (TypeError, ValueError):
        return False
