"""
S2 facade area 'settings' (Fern-GUI, R56, KOORDINATION>CONFIG-76): what the settings pages read from running parts
and have them take over, so that no page touches the core handler (core/ui_port/REGISTRIEREN.md). All admin and
local only:

    settings.rx_echo          query: {ports: the ports with an RX-Echo slot (running), links: [[src, dst, [calls]]]
                              as they run} (PortManager.rx_echo; an empty call list = every station)
    settings.rx_echo_apply    command: the saved rules (rx_echo_cfg) to the running ports (cfg/rx_echo_cfg.apply_links)

Tk-free (Python >= 3.8).
"""
from core.ui_port.commands import command
from core.ui_port.jobs import JobFailed
from core.ui_port.queries import query


def _cfg():
    from cfg.popt_config import POPT_CFG
    return POPT_CFG


def _manager(core):
    return getattr(core, 'port_manager', None)


@query('settings.rx_echo', role='admin', local_only=True)
def _rx_echo(core):
    """ the RX-Echo rules as they run: ports with an echo slot, links (src, dst, calls) sorted """
    echo = getattr(_manager(core), 'rx_echo', None)
    if not isinstance(echo, dict):
        return {'ports': [], 'links': []}
    links = []
    for dst, echo_vars in list(echo.items()):
        for src, calls in list(dict(getattr(echo_vars, 'rx_ports', None) or {}).items()):
            if src != dst:
                links.append([int(src), int(dst), [str(c) for c in calls or () if c]])
    return {'ports': sorted(int(p) for p in echo), 'links': sorted(links)}


@command('settings.rx_echo_apply', role='admin', local_only=True, key='')
def _rx_echo_apply(core):
    """ the saved RX-Echo rules (rx_echo_cfg) to the running ports; rules of a port that does not run stay saved """
    from cfg.rx_echo_cfg import apply_links
    echo = getattr(_manager(core), 'rx_echo', None)
    if not isinstance(echo, dict):
        raise JobFailed('no port manager')
    apply_links(echo, _cfg().get_rx_echo_links())
