"""
RX-Echo rules in the config (user decision on question 22, DEV-Config): saved as 'rx_echo_cfg' and applied
when a port starts (core/port_manager.py). Core module, no GUI.

RX-Echo sends frames received on one radio port out again on another one. At runtime the rules live in
PortManager.rx_echo {port_id: RxEchoVars}:
    rx_echo[dst].rx_ports[src] = [calls]   used by PortManager.rx_echo_input (radio path)
    rx_echo[src].tx_ports[dst] = [calls]   mirror for the display
An empty call list means "all stations".

A rule is a link (src, dst, calls): frames received on src (from calls, or from everybody) are sent on dst.
Stored as rx_echo_cfg = {'links': [[src, dst, [calls]], ...]} (lists: survives pickle and the JSON export).
"""
from cfg.constant import MAX_PORTS
from fnc.ax25_fnc import validate_ax25Call


def getNew_rx_echo_cfg() -> dict:
    return dict(links=[])


def normalize_call(call: str) -> str:
    """ Upper case, SSID 0 without suffix (like the call strings of received frames). """
    call = str(call).strip().upper()
    if call.endswith('-0'):
        call = call[:-2]
    return call


def _port_id(value):
    if isinstance(value, bool):
        return None
    try:
        port_id = int(value)
    except (TypeError, ValueError):
        return None
    return port_id if 0 <= port_id < MAX_PORTS else None


def normalize_links(links) -> list:
    """ Sorted [(src, dst, calls tuple)]; drops broken entries and invalid calls, one rule per src -> dst
    (the last one wins, e.g. after merging an import). """
    rules = {}
    for link in list(links or []):
        try:
            src, dst, calls = link
        except (TypeError, ValueError):
            continue
        src, dst = _port_id(src), _port_id(dst)
        if src is None or dst is None or src == dst:
            continue
        if isinstance(calls, str):
            calls = calls.split()
        clean = []
        for call in list(calls or []):
            call = normalize_call(call)
            if call and call.count('-') <= 1 and validate_ax25Call(call) and call not in clean:
                clean.append(call)
        rules[(src, dst)] = tuple(clean)
    return sorted((src, dst, calls) for (src, dst), calls in rules.items())


def normalize_rx_echo_cfg(cfg) -> dict:
    links = cfg.get('links', []) if isinstance(cfg, dict) else []
    return cfg_from_links(normalize_links(links))


def links_from_cfg(cfg) -> list:
    return normalize_links(cfg.get('links', []) if isinstance(cfg, dict) else [])


def cfg_from_links(links) -> dict:
    return dict(links=[[src, dst, list(calls)] for src, dst, calls in normalize_links(links)])


def merge_links(stored, shown, port_ids) -> list:
    """ Links edited for the ports in port_ids (shown) replace the stored ones between those ports;
    stored links that touch a port not in port_ids (not running now) stay. """
    port_ids = set(port_ids)
    kept = [link for link in normalize_links(stored) if link[0] not in port_ids or link[1] not in port_ids]
    return normalize_links(kept + normalize_links(shown))


def apply_links(rx_echo: dict, links: list):
    """ Write the links into the runtime objects (only ports that are running). rx_ports/tx_ports are rebound,
    never changed in place: the radio thread only ever sees a complete old or a complete new dict. """
    for port_id, echo_vars in dict(rx_echo or {}).items():
        echo_vars.rx_ports = {src: list(calls) for src, dst, calls in links if dst == port_id and src in rx_echo}
        echo_vars.tx_ports = {dst: list(calls) for src, dst, calls in links if src == port_id and dst in rx_echo}
