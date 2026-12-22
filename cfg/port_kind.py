"""
Port kind: does a port go on the air (radio) or is it an IP/virtual link (PRIO 43, DEV-Config).
Tk-free core module, read by the monthly report (core/statistics/port_provider.py, table port_kinds) and, since
R43, by the BBS for the factory forward limits of a port without a stored entry (bbs/bbs_main._port_cfg, BBS
ports tab; cfg/default_config.getNew_BBS_Port_cfg(kind)).

Port config key PORT_KIND_KEY ('parm_port_kind'):
    'auto'   (default) derived from the port type, follows a later type change
    'radio'  counted as radio port
    'ip'     counted as IP port (e.g. a KISS-TCP or kernel port that is in fact a node link over IP)

The value decides the counting and the BBS factory send limit (radio 3 min / 1 kB / 1 connect, ip 3 min / no
limit / 2 connects); a stored BBS port entry wins. Nothing else on air depends on it.
"""

PORT_KIND_KEY = 'parm_port_kind'
KIND_AUTO, KIND_RADIO, KIND_IP = 'auto', 'radio', 'ip'
PORT_KINDS = (KIND_AUTO, KIND_RADIO, KIND_IP)

# port types that go on the air; every other or unknown type counts as IP (safe side: the monthly report shows
# no IP port as radio, KOORDINATION B-0322). Names as in ax25/ax25_ports AX25DeviceTAB.
# KISSTCP includes Direwolf; TNC-EMU-TCP-SRV/-CL are IP (DEV-AX25, Re STATISTIK>AX25-5).
RADIO_PORT_TYPES = frozenset(('KISSSER', 'KISSTCP', '6PACK', 'AX25KERNEL', 'AGWPE-TCP', 'MESHTASTIC', 'MESHCORE'))


def normalize_port_kind(value) -> str:
    """ config value -> one of PORT_KINDS; anything unknown is 'auto' """
    return value if isinstance(value, str) and value in PORT_KINDS else KIND_AUTO


def kind_of_type(port_type) -> str:
    """ 'radio' or 'ip' by the port type alone (the 'auto' rule) """
    return KIND_RADIO if str(port_type or '').upper() in RADIO_PORT_TYPES else KIND_IP


def port_kind(port_cfg) -> str:
    """ 'radio' or 'ip' for a port config: a set value wins, 'auto' follows the port type """
    port_cfg = port_cfg if isinstance(port_cfg, dict) else {}
    kind = normalize_port_kind(port_cfg.get(PORT_KIND_KEY))
    if kind != KIND_AUTO:
        return kind
    return kind_of_type(port_cfg.get('parm_PortTyp', ''))
