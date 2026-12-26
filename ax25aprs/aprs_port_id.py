""" One form of an APRS port id (R69 F1/F2, live report: the beacon on port 0 never went out).

Radio ports are int - port 0 is a port, never 'none' (a falsy test dropped it) - and the APRS-IS port is
APRS_INET_PORT_ID. Received packets carry their port as text ('0'), configs as int; the old APRS settings window
saved beacon ports as text, which the scheduler then took for 'no port' (R42 check against the running ports).
Pure, no Tk.
"""
import logging

from ax25aprs.aprs_constant import APRS_INET_PORT_ID
from cfg.log_helpers import log_throttled
from cfg.logger_config import logger


def port_id_of(value):
    """ int radio port, APRS_INET_PORT_ID, or None (missing, empty, not a port) - test it with 'is None' """
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value if value >= 0 else None
    text = str(value).strip()
    if text == APRS_INET_PORT_ID:
        return APRS_INET_PORT_ID
    try:
        port = int(text)
    except ValueError:
        return None
    return port if port >= 0 else None


def has_port(value) -> bool:
    return port_id_of(value) is not None


def beacon_ports(ports) -> list:
    """ be_ports in the stored form: int radio ports and APRS_INET_PORT_ID, each once, in order; text ports of old
    configs ('0') become int, what is not a port is left out """
    out = []
    for value in ports if isinstance(ports, (list, tuple)) else []:
        port = port_id_of(value)
        if port is not None and port not in out:
            out.append(port)
    return out


def migrate_beacon_ports(cfg) -> bool:
    """ the stored APRS beacons with be_ports in the stored form (cfg: POPT_CFG). True if something changed """
    try:
        ais_cfg = cfg.get_CFG_aprs_ais()
    except Exception:       # noqa: BLE001 - a config object without APRS: nothing to migrate
        return False
    beacons = ais_cfg.get('aprs_beacons') if isinstance(ais_cfg, dict) else None
    if not isinstance(beacons, dict):
        return False
    changed = False
    for call, beacon in beacons.items():
        if isinstance(beacon, dict) and 'be_ports' in beacon:
            ports = beacon_ports(beacon.get('be_ports'))
            lost = [p for p in beacon.get('be_ports') or [] if port_id_of(p) is None]
            if lost:            # never silently: the beacon has fewer ports now (planner: 'no port' if none)
                log_throttled(logger, logging.WARNING, ('aprs_beacon_bad_port', str(call)[:12]),
                              f"APRS beacon {call}: port(s) {lost!r} are no port numbers, left out "
                              f"(APRS settings: choose the ports again)")
            if ports != beacon.get('be_ports'):
                beacon['be_ports'] = ports
                changed = True
    if changed:
        cfg.set_CFG_aprs_ais(ais_cfg)
    return changed
