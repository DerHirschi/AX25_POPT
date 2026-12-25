"""
Multi channel TNC (ax25/ax25_ports/ax25Port_MultiCH_TNC.py) without its port classes (R60): what the KISS settings
need from the configuration alone. ax25Port_MultiCH_TNC keeps the name used_channels (the same function).
A pure function of the port configs: no state, no import of PoPT modules.
"""


def used_channels(port_cfgs: dict, master_id, exclude_port=None) -> dict:
    """ L10: TNC channels taken at multi channel master master_id -> port id (the master's own channel and
        those of its slaves; exclude_port is left out, e.g. the port being edited). Tk-free, from configs """
    used = {}
    for pid, cfg in (port_cfgs or {}).items():
        if pid == exclude_port or not isinstance(cfg, dict):
            continue
        is_master = pid == master_id
        is_slave = (cfg.get('parm_kiss_multi_ch', False) and pid != master_id
                    and cfg.get('parm_kiss_multi_master', -1) == master_id)
        if is_master or is_slave:
            try:
                used.setdefault(int(cfg.get('parm_kiss_channel', 0) or 0), pid)
            except (TypeError, ValueError):
                continue
    return used
