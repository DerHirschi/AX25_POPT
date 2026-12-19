"""
Tk-free model of the settings tab "RX-Echo" (K7, gui/settings/guiRxEchoSettings.py).

RX-Echo sends frames received on one radio port out again on another one. The rules live
only at runtime in PortManager.rx_echo {port_id: RxEchoVars} (not in the config file):
    rx_echo[dst].rx_ports[src] = [calls]   used by PortManager.rx_echo_input (radio path)
    rx_echo[src].tx_ports[dst] = [calls]   mirror for the display
An empty call list means "all stations".

Here a rule is a link (src, dst, calls): frames received on src (from calls, or from
everybody) are sent on dst.

    links = links_from_runtime(rx_echo)
    calls, errors = parse_calls(text)
    links, errors = set_link(links, src, dst, calls_text, port_ids)
    apply_links(rx_echo, links)       # rebinds rx_ports/tx_ports: the radio thread only ever
                                      # sees a complete old or a complete new dict
"""
import re

from fnc.ax25_fnc import validate_ax25Call

_SPLIT = re.compile(r'[\s,;]+')


def normalize_call(call: str) -> str:
    """ Upper case, SSID 0 without suffix (like the call strings of received frames). """
    call = str(call).strip().upper()
    if call.endswith('-0'):
        call = call[:-2]
    return call


def parse_calls(text: str):
    """ 'md1abc, MD2XYZ-7' -> (('MD1ABC', 'MD2XYZ-7'), errors); empty text = all stations. """
    calls, bad = [], []
    for part in _SPLIT.split(str(text or '').strip()):
        if not part:
            continue
        call = normalize_call(part)
        if call.count('-') > 1 or not validate_ax25Call(call):
            bad.append(part)
        elif call not in calls:
            calls.append(call)
    errors = [('calls', 'cfg_echo_err_call', (' '.join(bad),))] if bad else []
    return tuple(calls), errors


def links_from_runtime(rx_echo: dict) -> list:
    """ Sorted list of (src, dst, calls) from rx_echo[dst].rx_ports[src]. """
    links = []
    for dst, echo_vars in dict(rx_echo or {}).items():
        for src, calls in dict(getattr(echo_vars, 'rx_ports', {}) or {}).items():
            if src != dst:
                links.append((src, dst, tuple(normalize_call(c) for c in (calls or []) if c)))
    return sorted(links)


def set_link(links: list, src, dst, calls_text: str, port_ids):
    """ Add the link or replace the calls of an existing src -> dst. Returns (links, errors). """
    errors = []
    if src not in port_ids or dst not in port_ids:
        errors.append(('ports', 'cfg_echo_err_port', ()))
    elif src == dst:
        errors.append(('ports', 'cfg_echo_err_same', ()))
    calls, call_errors = parse_calls(calls_text)
    errors += call_errors
    if errors:
        return list(links), errors
    new = [link for link in links if (link[0], link[1]) != (src, dst)]
    new.append((src, dst, calls))
    return sorted(new), []


def remove_link(links: list, src, dst) -> list:
    return [link for link in links if (link[0], link[1]) != (src, dst)]


def apply_links(rx_echo: dict, links: list):
    """ Write the links into the runtime objects (only ports that are running). """
    for port_id, echo_vars in dict(rx_echo or {}).items():
        rx_ports = {src: list(calls) for src, dst, calls in links if dst == port_id and src in rx_echo}
        tx_ports = {dst: list(calls) for src, dst, calls in links if src == port_id and dst in rx_echo}
        echo_vars.rx_ports = rx_ports
        echo_vars.tx_ports = tx_ports
