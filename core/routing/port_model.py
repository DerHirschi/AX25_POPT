"""Ports of the routing (core and GUI) without Tk and without the config singleton: which configured
ports can carry routing (links, autorouting, IP/ARP). Virtual ports (Telnet, no radio)
are left out - by the port type in the configuration or by the running port object."""

VIRTUAL_PORT_TYPES = ('TELNET', 'TNC2-EMU', 'INTERN')


def is_virtual_port(cfg: dict, port=None) -> bool:
    """True for a port without a radio. Without such ports (no feature/telnet) always False."""
    if str((cfg or {}).get('parm_PortTyp', '')).upper() in VIRTUAL_PORT_TYPES:
        return True
    return bool(getattr(port, 'is_virtual_port', False)) if port is not None else False


def running_ports(popt) -> dict:
    """{port_id: port} of the running ports (read only), {} when not reachable."""
    try:
        return dict(getattr(getattr(popt, 'port_manager', None), 'ax25_ports', None) or {})
    except (TypeError, ValueError, RuntimeError):
        return {}


def routing_ports(port_cfgs: dict, running=None) -> dict:
    """{port_id: (name, type)} of the configured ports without the virtual ones."""
    running = running or {}
    result = {}
    for port_id, cfg in dict(port_cfgs or {}).items():
        if cfg and not is_virtual_port(cfg, running.get(int(port_id))):
            result[int(port_id)] = (cfg.get('parm_PortName', ''), cfg.get('parm_PortTyp', ''))
    return result
