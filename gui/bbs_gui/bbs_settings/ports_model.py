"""
BBS settings, tab "Ports" (BS1): Tk-free model of pms_cfg['fwd_port_cfg'] (block_time, send_limit, conn_limit).

Only radio ports are shown (virtual ports: Telnet, INTERN, TNC emulators); entries of hidden ports stay in the
config unchanged. form_from_cfg(pms_cfg, port_types) -> {port_id: {field: str}};
collect(pms_cfg, form) -> (new_cfg, errors) with errors [(f'{port_id}.{field}', key, value)].
"""
import copy

from bbs import bbs_cfg_check as chk
from cfg.default_config import getNew_BBS_Port_cfg

HIDDEN_PORT_TYPES = ('TELNET', 'INTERN', 'TNC2-EMU', 'TNC-EMU-TCP-SRV', 'TNC-EMU-TCP-CL')
FIELDS = tuple(chk.PORT_RANGES)


def visible_ports(port_types: dict) -> list:
    """ port ids in order, without virtual ports. port_types: {port_id: parm_PortTyp} """
    return sorted(pid for pid, typ in (port_types or {}).items() if str(typ).upper() not in HIDDEN_PORT_TYPES)


def form_from_cfg(pms_cfg: dict, port_types: dict) -> dict:
    ports = (pms_cfg or {}).get('fwd_port_cfg') or {}
    form = {}
    for pid in visible_ports(port_types):
        entry = dict(getNew_BBS_Port_cfg())
        entry.update(ports.get(pid) or {})
        form[pid] = {k: str(entry.get(k, '')) for k in FIELDS}
    return form


def collect(pms_cfg: dict, form: dict) -> tuple:
    new = copy.deepcopy(pms_cfg or {})
    ports = new.setdefault('fwd_port_cfg', {})
    errors = []
    for pid, fields in (form or {}).items():
        entry = dict(getNew_BBS_Port_cfg())
        entry.update(ports.get(pid) or {})        # unknown keys of the entry stay
        for key in FIELDS:
            if key not in fields:
                continue
            value, err = chk.check_int(fields[key], *chk.PORT_RANGES[key])
            if err:
                errors.append((f'{pid}.{key}', err, fields[key]))
            else:
                entry[key] = value
        ports[pid] = entry
    return new, errors
