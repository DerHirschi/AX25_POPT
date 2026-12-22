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


def fill_pipe_cfg(cfg: dict, defaults: dict) -> dict:
    """ cfg with every key of defaults it misses (old configs); existing values stay as they are """
    for key, value in defaults.items():
        if key not in cfg:
            cfg[key] = value
    return cfg
