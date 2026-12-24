"""
S2 facade of DAMA for the DAMA window (gui/dama/window.py, every 2 s) and the MH window (own_dama)
(core/ui_port/REGISTRIEREN.md; GUI-2>KOORDINATION-118 g, KOORDINATION>AX25-86, GUI-2>AX25-11).

    dama.ports   query, operator: [{port_id, name, slave, master}] of all ports, sorted by id, as
                 ax25/ax25_ports/dama_diag.port_snapshots (slave = port.dama_snapshot(), master =
                 port.dama_master_snapshot(), None when off; a port that fails to answer counts as off)

Plain data: bytes as latin-1 text, datetime as epoch seconds, tuples and sets as lists, anything else as its
text. operator: the snapshots name calls (masters, users). local_only (S3: DEV-Security). Tk-free, Python >= 3.8.
"""
from datetime import datetime
from enum import Enum

from core.ui_port.plain import plain
from core.ui_port.queries import query

MAX_DEPTH = 16


def _loose(value, depth: int = 0):
    """ a DAMA snapshot as plain data (see the module text) """
    if depth > MAX_DEPTH:
        return None
    if value is None or type(value) in (bool, int, float, str):
        return value
    if isinstance(value, Enum):
        return _loose(value.value, depth + 1)
    if isinstance(value, bool):
        return bool(value)
    if isinstance(value, int):
        return int(value)
    if isinstance(value, float):
        return float(value)
    if isinstance(value, str):
        return str(value)
    if isinstance(value, (bytes, bytearray)):
        return bytes(value).decode('latin-1')
    if isinstance(value, datetime):
        return value.timestamp()
    if isinstance(value, dict):
        return {(k if type(k) in (str, int) else str(k)): _loose(v, depth + 1) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_loose(v, depth + 1) for v in value]
    if isinstance(value, (set, frozenset)):
        return sorted((_loose(v, depth + 1) for v in value), key=repr)
    return str(value)


@query('dama.ports', role='operator', local_only=True)
def _ports(core):
    """ [{port_id, name, slave, master}] of all ports (dama_diag.port_snapshots) """
    from ax25.ax25_ports.dama_diag import port_snapshots
    pm = getattr(core, 'port_manager', None)
    ports = dict(getattr(pm, 'ax25_ports', None) or {})
    return plain([{'port_id': _loose(port_id), 'name': name, 'slave': _loose(slave), 'master': _loose(master)}
                  for port_id, name, slave, master in port_snapshots(ports)])
