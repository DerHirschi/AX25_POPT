"""
Configuration of a Meshtastic port (port type 'MESHTASTIC'): port config key 'parm_meshtastic' (dict)
next to the normal port keys.

    parm_PortParm = (host, tcp port)      for conn='tcp'     (API port of the device, default 4403)
    parm_PortParm = (serial device, 0)    for conn='serial'

Nothing is hard coded: no host, device path or node id has a default. normalize_mesh_cfg() never raises
and clamps to the allowed ranges; validate_mesh_cfg() reports out-of-range values for the GUI.
Channel keys (PSKs) are never stored in PoPT: the device holds them.
"""
import re

from ax25.ax25_ports.mesh.codec import max_info_len

# an AX.25 call with optional SSID in mesh text (moved from text_bridge, R61: the mesh page needs it)
_CALL_RE = re.compile(r'[A-Z0-9]{1,3}[0-9][A-Z0-9]{0,3}[A-Z](-([0-9]|1[0-5]))?')    # fullmatch (R73 RE-DOLLAR)


def looks_like_call(text: str) -> bool:
    return bool(_CALL_RE.fullmatch(str(text or '').upper()))


PORT_TYPE = 'MESHTASTIC'
DEFAULT_TCP_PORT = 4403         # meshtastic API port of a WiFi/ethernet node

# second backend (ax25Port_MeshCore.py): MeshCore companion firmware, WiFi companion TCP port
MESHCORE_PORT_TYPE = 'MESHCORE'
MESHCORE_CFG_KEY = 'parm_meshcore'
MESHCORE_TCP_PORT = 5000
MESHCORE_MAX_PAYLOAD = 165 - 1  # CMD_SEND_CHANNEL_DATA payload minus 1 sequence byte (see meshcore_driver.py)

# placeholder of a sender without node id (MeshCore channel datagrams, anonymous channel text):
# never mapped to a callsign, never in bridge_nodes
UNKNOWN_NODE = '!00000000'

CONN_TCP = 'tcp'
CONN_SERIAL = 'serial'
CONN_TYPES = (CONN_TCP, CONN_SERIAL)

# Meshtastic port numbers (portnums.proto); ints, so nothing needs the optional library
PORTNUM_TEXT = 1                # TEXT_MESSAGE_APP: chat of the phone apps (text bridge)
PORTNUM_PRIVATE = 256           # PRIVATE_APP: AX.25 frames (default, keeps the chat clean)
PORTNUM_NAMES = {
    'TEXT_MESSAGE_APP': PORTNUM_TEXT,
    'PRIVATE_APP': PORTNUM_PRIVATE,
}
AX25_PORTNUM = {'private': PORTNUM_PRIVATE, 'text': PORTNUM_TEXT}
DRIVER_LIBRARY = 'library'       # optional python package 'meshtastic' (GPL-3.0, not bundled)
DRIVER_BUILTIN = 'builtin'       # PoPT's own client API code (mesh/meshtastic_stream.py, no extra package)
DRIVERS = (DRIVER_LIBRARY, DRIVER_BUILTIN)
DRIVER_DEFAULT = DRIVER_LIBRARY  # MS3a: selectable; MS3b ('builtin' as default) postponed until device reports

BROADCAST_ID = '^all'           # destinationId of a channel broadcast in the library
BROADCAST_NUM = 0xFFFFFFFF

MODE_UI = 'ui'                  # phase 1: UI/unproto only, connected frames are refused
MODES = (MODE_UI,)

# AX.25 parameters of a mesh port (no KISS, one frame per mesh packet). PacLen is the info field that fits
# one mesh packet without digis (codec.max_info_len); a longer frame (or one with digis) is refused at TX
# with a warning and counted (tx_too_long). Meshtastic: 233 byte payload -> 215, PacLen 180 keeps headroom.
FIXED_PORT_PARAMS = dict(
    parm_PacLen=180,
    parm_MaxFrame=1,
    parm_MaxFrameAuto=False,
    parm_kiss_is_on=False,
    parm_kiss_TXD=0,
    parm_kiss_Tail=0,
    parm_axip_Multicast=False,
    parm_kiss_multi_master=-1,
)
# MeshCore: 164 byte envelope -> 146 byte info without digis (R18 S4)
MESHCORE_FIXED_PORT_PARAMS = dict(FIXED_PORT_PARAMS, parm_PacLen=max_info_len(0, MESHCORE_MAX_PAYLOAD))

# key: (default, min, max)
MESH_LIMITS = dict(
    channel_index=(0, 0, 7),            # mesh channel for AX.25 and the text bridge
    hop_limit=(3, 1, 7),
    tx_queue=(16, 1, 64),               # packets waiting for the device (firmware queue is ~16)
    rx_queue=(64, 4, 1024),
    tx_gap=(2.0, 1.0, 60.0),            # seconds between two packets to the device (airtime; floor: R18 S3)
    tx_budget_hour=(120, 1, 3600),      # packets per hour at most (protects the shared mesh against flooding)
    reconnect_min=(2.0, 1.0, 60.0),     # backoff of the link thread, seconds
    reconnect_max=(60.0, 5.0, 3600.0),
    connect_timeout=(30.0, 5.0, 300.0),
    # text bridge (step M5)
    bridge_rate_lines=(3, 1, 100),      # lines per sender ...
    bridge_rate_window=(60, 5, 3600),   # ... in seconds
    bridge_total_lines=(20, 1, 1000),   # lines of all senders in the same window
    bridge_idle_logout=(1800, 60, 86400),
    converse_channel=(0, 0, 32767),
)
FLOAT_KEYS = ('tx_gap', 'reconnect_min', 'reconnect_max', 'connect_timeout')
_FLOAT_KEYS = FLOAT_KEYS


def getNew_mesh_cfg() -> dict:
    cfg = {key: spec[0] for key, spec in MESH_LIMITS.items()}
    cfg.update(dict(
        conn=CONN_TCP,
        mode=MODE_UI,
        ax25_portnum='private',         # 'private' (PRIVATE_APP) or 'text' (TEXT_MESSAGE_APP with envelope)
        driver=DRIVER_DEFAULT,          # Meshtastic: 'library' or 'builtin' (MeshCore always uses its own code)
        show_monitor=True,              # AX.25 frames of this port in the monitor
        bridge_console=False,           # text bridge to the local console (off by default)
        bridge_converse=False,          # text bridge to a converse channel (off by default)
        bridge_nodes={},                # manual node -> callsign table of the text bridge {'!0000abcd': 'MD1ABC'}
    ))
    return cfg


def _num(value, default, low, high, as_float: bool):
    try:
        value = float(value) if as_float else int(value)
    except (TypeError, ValueError):
        return default
    if as_float and value != value:      # NaN
        return default
    return max(low, min(high, value))


def normalize_mesh_cfg(cfg) -> dict:
    result = getNew_mesh_cfg()
    if not isinstance(cfg, dict):
        return result
    for key, (default, low, high) in MESH_LIMITS.items():
        result[key] = _num(cfg.get(key, default), default, low, high, key in _FLOAT_KEYS)
    if result['reconnect_max'] < result['reconnect_min']:
        result['reconnect_max'] = result['reconnect_min']
    conn = str(cfg.get('conn', CONN_TCP) or '').lower()
    result['conn'] = conn if conn in CONN_TYPES else CONN_TCP
    mode = str(cfg.get('mode', MODE_UI) or '').lower()
    result['mode'] = mode if mode in MODES else MODE_UI
    portnum = str(cfg.get('ax25_portnum', 'private') or '').lower()
    result['ax25_portnum'] = portnum if portnum in AX25_PORTNUM else 'private'
    driver = str(cfg.get('driver', DRIVER_DEFAULT) or '').lower()
    result['driver'] = driver if driver in DRIVERS else DRIVER_DEFAULT
    for key in ('show_monitor', 'bridge_console', 'bridge_converse'):
        result[key] = bool(cfg.get(key, result[key]))
    result['bridge_nodes'] = _norm_nodes(cfg.get('bridge_nodes', {}))
    return result


def normalize_meshcore_cfg(cfg) -> dict:
    """ MeshCore: AX.25 always as channel datagram; no Converse bridge (it needs direct messages). """
    result = normalize_mesh_cfg(cfg)
    result['ax25_portnum'] = 'private'
    result['bridge_converse'] = False
    return result


BRIDGE_NODES_MAX = 256


_HEX = frozenset('0123456789abcdef')
BROADCAST_NODE = '!ffffffff'        # node number 0xFFFFFFFF = channel broadcast, never one node


def is_node_id(text) -> bool:
    """ '!' + exactly 8 hex digits of ONE node: not the placeholder of anonymous senders, not the broadcast
    number (review R20b: int('-0000001', 16) would have made '!-0000001' a broadcast). """
    text = str(text or '').lower()
    return (len(text) == 9 and text[0] == '!' and set(text[1:]) <= _HEX
            and text not in (UNKNOWN_NODE, BROADCAST_NODE))


def _norm_nodes(value) -> dict:
    """ {'!0000abcd': 'MD1ABC'}: node ids '!' + 8 hex digits (lower case), calls upper case; rest dropped. """
    result = {}
    if not isinstance(value, dict):
        return result
    for node, call in value.items():
        node = str(node or '').strip().lower()
        call = str(call or '').strip().upper()
        if not is_node_id(node) or not call or len(call) > 9:
            continue
        result[node] = call
        if len(result) >= BRIDGE_NODES_MAX:
            break
    return result


def validate_mesh_cfg(cfg: dict, port_parm=None) -> list:
    """ [(key, error_key)] for the GUI; empty list = ok. """
    errors = []
    for key, (_default, low, high) in MESH_LIMITS.items():
        try:
            value = float(cfg.get(key)) if key in _FLOAT_KEYS else int(cfg.get(key))
        except (TypeError, ValueError):
            errors.append((key, 'mesh_err_number'))
            continue
        if not low <= value <= high:
            errors.append((key, 'mesh_err_range'))
    if cfg.get('conn') not in CONN_TYPES:
        errors.append(('conn', 'mesh_err_conn'))
    if port_parm is not None:
        target = str((port_parm or ('',))[0] or '').strip()
        if not target:
            errors.append(('parm_PortParm', 'mesh_err_target'))
        elif cfg.get('conn') == CONN_TCP:
            try:
                tcp_port = int(port_parm[1])
            except (TypeError, ValueError, IndexError):
                tcp_port = -1
            if not 1 <= tcp_port <= 65535:
                errors.append(('parm_PortParm', 'mesh_err_tcp_port'))
    return errors


def link_target(cfg: dict, port_parm, default_port: int = DEFAULT_TCP_PORT) -> dict:
    """ What the link opens: {'conn': 'tcp', 'host': .., 'port': ..} or {'conn': 'serial', 'device': ..}.
    Empty dict if the port parameter is not usable. """
    try:
        first = str(port_parm[0] or '').strip()
    except (TypeError, IndexError):
        return {}
    if not first:
        return {}
    if cfg.get('conn') == CONN_SERIAL:
        return dict(conn=CONN_SERIAL, device=first)
    try:
        tcp_port = int(port_parm[1]) or default_port
    except (TypeError, ValueError, IndexError):
        tcp_port = default_port
    return dict(conn=CONN_TCP, host=first, port=tcp_port)


MESH_PORT_TYPES = (PORT_TYPE, MESHCORE_PORT_TYPE)
DEFAULT_TCP_PORTS = {PORT_TYPE: DEFAULT_TCP_PORT, MESHCORE_PORT_TYPE: MESHCORE_TCP_PORT}


def is_serial_device(target) -> bool:
    """ '/dev/ttyACM0' or 'COM3' (a serial device), anything else is a host name or address. """
    text = str(target or '').strip()
    return text.startswith('/') or (text[:3].upper() == 'COM' and text[3:].isdigit())


def new_port_parts(port_type: str, target: str, tcp_port=0) -> dict:
    """ Mesh keys of a NEW port of type MESHTASTIC or MESHCORE (headless --add-port, port wizard): the backend
    config with factory values (text bridge off: no guest access), parm_PortParm and the fixed AX.25 values.
    target: host / address of a WiFi or LAN node, or a serial device (then tcp_port is not used, 0 = default).
    Everything else is set in the port settings (GUI). """
    meshcore = port_type == MESHCORE_PORT_TYPE
    target = str(target or '').strip()
    serial = is_serial_device(target)
    mesh_cfg = getNew_mesh_cfg()
    mesh_cfg['conn'] = CONN_SERIAL if serial else CONN_TCP
    mesh_cfg = normalize_meshcore_cfg(mesh_cfg) if meshcore else normalize_mesh_cfg(mesh_cfg)
    try:
        tcp_port = int(tcp_port or 0)
    except (TypeError, ValueError):
        tcp_port = 0
    parts = dict(MESHCORE_FIXED_PORT_PARAMS if meshcore else FIXED_PORT_PARAMS)
    parts[MESHCORE_CFG_KEY if meshcore else 'parm_meshtastic'] = mesh_cfg
    parts['parm_PortParm'] = (target, 0) if serial else (target, tcp_port or DEFAULT_TCP_PORTS[port_type])
    return parts


def portnum_of(value) -> int:
    """ Port number of a library packet ('TEXT_MESSAGE_APP' or 1) -> int, -1 if unknown. """
    if isinstance(value, int):
        return value
    if isinstance(value, str):
        if value.isdigit():
            return int(value)
        return PORTNUM_NAMES.get(value, -1)
    return -1
