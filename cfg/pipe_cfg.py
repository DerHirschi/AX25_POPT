"""
Field contract of a pipe (config key 'pipe_cfgs', {'<port>-<call>': cfg}; PRIO 60 S8 = P4,
planung/PIPE/STUFEN_R39.md, field list CORE>CONFIG-11). Tk-free, imports nothing from core/ax25/gui
(cfg.popt_config and the schema load it). Defaults: cfg/default_config.getNew_pipe_cfg.

The limits and choices here are the one source for the schema (cfg/schema/pipe.py), the runtime
(core/pipe, DEV-Core) and the settings page (DEV-GUI).
"""
BACKENDS = ('file', 'tcp-server', 'tcp-client', 'serial')
LINE_MODES = ('raw', 'text')        # text: line ends \n <-> \r at the AX.25 edge (DEV-Core)

LIMITS = {
    'pipe_parm_PacLen':          (0, 256),       # 0 = value of the port
    'pipe_parm_MaxFrame':        (0, 7),         # 0 = value of the port
    'pipe_parm_pid':             (0, 255),
    'pipe_parm_MaxPacDelay':     (1, 3600),      # s
    'pipe_parm_pipe_loop_timer': (1, 3600),      # s, file poll
    'pipe_be_queue_kib':         (4, 1024),      # KiB per direction and pipe (SKIZZE_P3b §11)
    'pipe_parm_rx_max_kib':      (1, 1048576),   # KiB, size limit of the receive file (S9, SECURITY>CORE-3)
}
ADDRESS_STR_MAX = 120               # 'DEST VIA1 VIA2 ...'
C_TEXT_MAX = 1024
SEND_AT_INIT_MAX = 1024


_TEXT_MAX = {'pipe_parm_address_str': ADDRESS_STR_MAX, 'pipe_parm_c_text': C_TEXT_MAX,
             'pipe_be_send_at_init': SEND_AT_INIT_MAX}


def limit_problems(cfg) -> list:
    """ E13.102 (pipe.md 2/3.1): [(field, reason)] of the numbers outside LIMITS (an int, no bool) and the texts
    over their length - checked when a pipe is stored (cfg.set/patch/set_many, --set-cfg, PRP SET_CONFIG,
    pipe.save, the dialog), not only clamped at run time. A field left out takes its default: no problem.
    Pure, never raises. """
    out = []
    cfg = cfg if isinstance(cfg, dict) else {}
    for key, (low, high) in LIMITS.items():
        if key not in cfg:
            continue
        value = cfg[key]
        if isinstance(value, bool) or not isinstance(value, int):
            out.append((key, 'no whole number'))
        elif not low <= value <= high:
            out.append((key, f'outside {low}..{high}'))
    for key, most in _TEXT_MAX.items():
        value = cfg.get(key, '')
        if value is None:
            continue
        if not isinstance(value, str):
            out.append((key, 'no text'))
        elif len(value) > most:
            out.append((key, f'longer than {most}'))
    return out


def within_pipe_limits(cfg: dict) -> dict:
    """ E13.102: the station settings' pipe within LIMITS before it is stored - numbers clamped (what the run time
    did with them before), a value that is no whole number takes its default, texts cut to their length; in
    place, returned. The core refuses anything else (limit_problems). """
    from cfg.default_config import getNew_pipe_cfg
    default = getNew_pipe_cfg()
    for key, (low, high) in LIMITS.items():
        if key not in cfg:
            continue
        value = cfg[key]
        if isinstance(value, bool) or not isinstance(value, int):
            try:
                value = int(value)
            except (TypeError, ValueError):
                value = default.get(key, low)
        cfg[key] = max(low, min(high, value))
    for key, most in _TEXT_MAX.items():
        if isinstance(cfg.get(key), str):
            cfg[key] = cfg[key][:most]
    return cfg


def fill_pipe_cfg(cfg: dict, defaults: dict) -> dict:
    """ cfg with every key of defaults it misses (old configs); existing values stay as they are """
    for key, value in defaults.items():
        if key not in cfg:
            cfg[key] = value
    return cfg
