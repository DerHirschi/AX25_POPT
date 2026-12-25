"""
Port settings of a MESHTASTIC or MESHCORE port – Tk-free model (DEV-Meshtastic M6, pattern of the telnet parts
in model.py). Both types share the view; kind 'meshcore' hides what MeshCore does not have (AX.25 port number,
hop limit, Converse bridge).

form['mesh'] is a plain dict of what the widgets hold (strings and bools):
    conn ('tcp'|'serial'), driver ('library'|'builtin'), ax25_portnum ('private'|'text'), every key of
    MESH_LIMITS (str),
    show_monitor, bridge_console, bridge_converse (bool), bridge_nodes (text, one '!0000abcd MD1ABC' per line)
"""
from ax25.ax25_ports.mesh.config import (
    is_node_id, DRIVER_DEFAULT, DRIVER_LIBRARY, MESH_LIMITS, DEFAULT_TCP_PORT, CONN_TCP, CONN_SERIAL, FIXED_PORT_PARAMS, PORT_TYPE,
    MESHCORE_PORT_TYPE, MESHCORE_CFG_KEY, MESHCORE_TCP_PORT, MESHCORE_FIXED_PORT_PARAMS,
    normalize_mesh_cfg, normalize_meshcore_cfg, validate_mesh_cfg, FLOAT_KEYS,
    looks_like_call,    # R61: moved from mesh.text_bridge (pure)
)

KIND = 'mesh'
KIND_MESHCORE = 'meshcore'
KINDS = (KIND, KIND_MESHCORE)
CFG_KEY = 'parm_meshtastic'
KIND_BY_TYPE = {PORT_TYPE: KIND, MESHCORE_PORT_TYPE: KIND_MESHCORE}
TYPE_OF_KIND = {KIND: PORT_TYPE, KIND_MESHCORE: MESHCORE_PORT_TYPE}
CFG_KEYS = {KIND: CFG_KEY, KIND_MESHCORE: MESHCORE_CFG_KEY}
DEFAULT_PORTS = {KIND: DEFAULT_TCP_PORT, KIND_MESHCORE: MESHCORE_TCP_PORT}
NORMALIZE = {KIND: normalize_mesh_cfg, KIND_MESHCORE: normalize_meshcore_cfg}
FIXED_BY_KIND = {KIND: FIXED_PORT_PARAMS, KIND_MESHCORE: MESHCORE_FIXED_PORT_PARAMS}
# keys a MeshCore port does not use (hidden in the view)
MESHCORE_HIDDEN = ('driver', 'ax25_portnum', 'hop_limit', 'bridge_converse', 'converse_channel', 'bridge_idle_logout')
GROUPS = {'conn', 'param2', 'mesh', 'stations', 'colors'}
PARAM_LABELS = ('mesh_target', 'pset_tcp_port')
FLAGS = ('show_monitor', 'bridge_console', 'bridge_converse')
LIMIT_KEYS = tuple(MESH_LIMITS)
FIELD_LABELS = {key: f'mesh_{key}' for key in LIMIT_KEYS}
FIELD_LABELS.update(bridge_nodes='mesh_bridge_nodes', param1='mesh_target')

# field groups of the view (which limit keys go where)
DEVICE_KEYS = ('tx_queue', 'rx_queue', 'reconnect_min', 'reconnect_max', 'connect_timeout')
MESH_KEYS = ('channel_index', 'hop_limit', 'tx_gap', 'tx_budget_hour')
BRIDGE_KEYS = ('converse_channel', 'bridge_rate_lines', 'bridge_rate_window', 'bridge_total_lines',
               'bridge_idle_logout')


def _fmt(value) -> str:
    if isinstance(value, float):
        return f'{value:g}'
    return str(value)


def nodes_text(nodes: dict) -> str:
    return '\n'.join(f'{node} {call}' for node, call in sorted((nodes or {}).items()))


def parse_nodes(text: str):
    """ -> ({node: call}, [bad line numbers]) """
    nodes, bad = {}, []
    for number, line in enumerate(str(text or '').splitlines(), start=1):
        line = line.strip()
        if not line or line.startswith('#'):
            continue
        parts = line.replace('=', ' ').split()
        if len(parts) != 2:
            bad.append(number)
            continue
        node, call = parts[0].lower(), parts[1].upper()
        # a callsign as in the UserDB (MD1ABC, MD1ABC-7): anything else was stored and then refused by the
        # bridge without a word (Lückenprüfung Meshtastic L3)
        if not is_node_id(node) or len(call) > 9 or not looks_like_call(call):
            bad.append(number)
            continue
        nodes[node] = call
    return nodes, bad


def mesh_form(parm, kind: str = KIND) -> dict:
    cfg = NORMALIZE.get(kind, normalize_mesh_cfg)(parm)
    form = {key: _fmt(cfg[key]) for key in LIMIT_KEYS}
    form.update({key: bool(cfg[key]) for key in FLAGS})
    form.update(conn=cfg['conn'], driver=cfg['driver'], ax25_portnum=cfg['ax25_portnum'],
                bridge_nodes=nodes_text(cfg['bridge_nodes']))
    return form


def mesh_form_of(cfg: dict) -> dict:
    """ form['mesh'] of a saved port config (MeshCore values if it is a MESHCORE port). """
    kind = KIND_BY_TYPE.get(cfg.get('parm_PortTyp', ''), KIND)
    return mesh_form(cfg.get(CFG_KEYS[kind], {}), kind)


def connection_values(cfg: dict, kind: str = KIND):
    """ (param1, param2) shown when the type MESHTASTIC / MESHCORE (kind) is chosen. """
    parm = tuple(cfg.get('parm_PortParm', ('', 0)) or ('', 0)) + ('', 0)
    same = cfg.get('parm_PortTyp', '') == TYPE_OF_KIND.get(kind, PORT_TYPE)
    host = parm[0] if same else ''
    port = parm[1] if same and parm[1] else DEFAULT_PORTS.get(kind, DEFAULT_TCP_PORT)
    return host, str(port)


def mesh_collect(form: dict, param1: str, param2: str, kind: str = KIND):
    """ form['mesh'] + connection fields -> (mesh cfg, parm_PortParm, errors [(field, key, args)]). """
    errors = []
    raw = dict(form or {})
    conn = raw.get('conn') if raw.get('conn') in (CONN_TCP, CONN_SERIAL) else CONN_TCP
    cfg = dict(conn=conn, driver=raw.get('driver', DRIVER_DEFAULT), ax25_portnum=raw.get('ax25_portnum', 'private'))
    for key in LIMIT_KEYS:
        default, low, high = MESH_LIMITS[key]
        text = str(raw.get(key, default)).strip().replace(',', '.')
        try:
            value = float(text) if key in FLOAT_KEYS else int(text)
        except (TypeError, ValueError):
            errors.append((key, 'mesh_err_number', ()))
            continue
        if not low <= value <= high:
            errors.append((key, 'mesh_err_range', (_fmt(low), _fmt(high))))
            continue
        cfg[key] = value
    cfg.update({key: bool(raw.get(key)) for key in FLAGS})
    nodes, bad = parse_nodes(raw.get('bridge_nodes', ''))
    for number in bad[:3]:
        errors.append(('bridge_nodes', 'mesh_err_nodes', (number,)))
    cfg['bridge_nodes'] = nodes
    param1 = str(param1 or '').strip()
    if conn == CONN_SERIAL:
        port_parm = (param1, 0)
    else:
        try:
            port_parm = (param1, int(str(param2 or DEFAULT_PORTS.get(kind, DEFAULT_TCP_PORT)).strip()))
        except ValueError:
            port_parm = (param1, -1)
    full = NORMALIZE.get(kind, normalize_mesh_cfg)(cfg)
    for key, error in validate_mesh_cfg(full, port_parm):
        if key == 'parm_PortParm':
            errors.append(('param2' if error == 'mesh_err_tcp_port' else 'param1', error, ()))
    return full, port_parm, errors


def apply_to_cfg(new: dict, form: dict, errors: list, kind: str = KIND) -> dict:
    """ collect() hook of model.py: writes the mesh parts into the new port config. """
    mesh_cfg, port_parm, mesh_errors = mesh_collect(form.get('mesh', {}), form.get('param1', ''),
                                                   form.get('param2', ''), kind)
    # the generic param2 check of model.collect() does not know serial devices: drop its error for 'param2'
    errors[:] = [e for e in errors if e[0] != 'param2'] + mesh_errors
    new[CFG_KEYS.get(kind, CFG_KEY)] = mesh_cfg
    new['parm_PortParm'] = port_parm
    new.update(FIXED_BY_KIND.get(kind, FIXED_PORT_PARAMS))
    return new


def fixed_hint(kind: str = KIND) -> str:
    fixed = FIXED_BY_KIND.get(kind, FIXED_PORT_PARAMS)
    return ', '.join(f"{key.replace('parm_', '')} {fixed[key]}" for key in ('parm_PacLen', 'parm_MaxFrame'))


def status_values(port) -> tuple:
    """ Values for 'mesh_status' of a running port, None if not running / not a mesh port. """
    status_fn = getattr(port, 'mesh_status', None)
    if status_fn is None:
        return None
    try:
        status = status_fn()
    except Exception:
        return None
    return (status.get('state', '?'), status.get('my_id') or '-', status.get('rx_ax25', 0) + status.get('rx_text', 0),
            status.get('tx', 0), status.get('rx_drop', 0), status.get('tx_drop', 0) + status.get('tx_dropped', 0))


def library_hint_needed(kind: str, driver: str, library_ok: bool) -> bool:
    """ The hint 'install the meshtastic package' only for a Meshtastic port that uses the library driver. """
    return kind == KIND and driver == DRIVER_LIBRARY and not library_ok
