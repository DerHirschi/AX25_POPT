"""
BBS settings, tab "Ports" (BS1): Tk-free model of pms_cfg['fwd_port_cfg'] (block_time, send_limit, conn_limit).

Only radio ports are shown (virtual ports: Telnet, INTERN, TNC emulators); entries of hidden ports stay in the
config unchanged. form_from_cfg(pms_cfg, port_types, port_kinds=None) -> {port_id: {field: str}};
collect(pms_cfg, form, port_kinds=None) -> (new_cfg, errors) with errors [(f'{port_id}.{field}', key, value)].
A port without a saved entry shows the factory values of its kind (port_kinds {port_id: 'radio'|'ip'} from
bbs_cfg_check.port_kinds; without it the kind follows the port type).
"""
import copy

import bbs.bbs_cfg_check as chk             # pure (IMPORT_PURE, R62)
from cfg.default_config import getNew_BBS_Port_cfg
from cfg.port_kind import kind_of_type

HIDDEN_PORT_TYPES = ('TELNET', 'INTERN', 'TNC2-EMU', 'TNC-EMU-TCP-SRV', 'TNC-EMU-TCP-CL')
FIELDS = tuple(chk.PORT_RANGES)


def visible_ports(port_types: dict) -> list:
    """ port ids in order, without virtual ports. port_types: {port_id: parm_PortTyp} """
    return sorted(pid for pid, typ in (port_types or {}).items() if str(typ).upper() not in HIDDEN_PORT_TYPES)


def _factory(pid, port_kinds: dict, port_types: dict = None) -> dict:
    kind = (port_kinds or {}).get(pid) or kind_of_type((port_types or {}).get(pid, ''))
    return dict(getNew_BBS_Port_cfg(kind))


def form_from_cfg(pms_cfg: dict, port_types: dict, port_kinds: dict = None) -> dict:
    ports = (pms_cfg or {}).get('fwd_port_cfg') or {}
    form = {}
    for pid in visible_ports(port_types):
        entry = _factory(pid, port_kinds, port_types)
        entry.update(ports.get(pid) or {})
        form[pid] = {k: str(entry.get(k, '')) for k in FIELDS}
    return form


def collect(pms_cfg: dict, form: dict, port_kinds: dict = None) -> tuple:
    new = copy.deepcopy(pms_cfg or {})
    ports = new.setdefault('fwd_port_cfg', {})
    errors = []
    for pid, fields in (form or {}).items():
        entry = _factory(pid, port_kinds)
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
