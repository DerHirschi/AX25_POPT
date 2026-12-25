"""Port selection lists for radio functions (beacons, pipes, APRS, new connection, ...).

Virtual ports (Telnet) have no radio: they are left out of these lists.
A port is virtual if its configured type is in VIRTUAL_PORT_TYPES or the running
port object carries ``is_virtual_port``. Without such ports nothing changes.
No Tk, no config singleton: callers pass the dicts they already use.
"""

VIRTUAL_PORT_TYPES = ('TELNET', 'TNC2-EMU', 'INTERN')


def is_virtual_port(port=None, cfg=None) -> bool:
    """True for a port without a radio (running port object and/or its config dict)."""
    if port is not None and getattr(port, 'is_virtual_port', False):
        return True
    return str((cfg or {}).get('parm_PortTyp', '')).upper() in VIRTUAL_PORT_TYPES


def radio_ports(ports) -> dict:
    """Running ports {port_id: port} without the virtual ones (order kept)."""
    return {port_id: port for port_id, port in dict(ports or {}).items()
            if not is_virtual_port(port=port)}


def radio_port_ids(ports) -> list:
    """IDs of the running radio ports (order kept)."""
    return list(radio_ports(ports).keys())


def radio_cfg_ids(port_cfgs) -> list:
    """IDs of the configured radio ports from {port_id: port_cfg} (order kept)."""
    return [port_id for port_id, cfg in dict(port_cfgs or {}).items()
            if not is_virtual_port(cfg=cfg)]


def radio_row_ids(rows) -> list:
    """IDs of the radio ports from the rows of the core's 'ports' snapshot {port_id: row} (row 'virtual':
    Telnet, TNC2 emulation, internal), sorted; keys may be str after JSON."""
    ids = []
    for key, row in dict(rows or {}).items():
        try:
            port_id = int(key)
        except (TypeError, ValueError):
            continue
        if isinstance(row, dict) and not row.get('virtual'):
            ids.append(port_id)
    return sorted(ids)
