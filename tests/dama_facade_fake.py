"""Fake facade for the DAMA window (Fern-S2 order 8, KOORDINATION>GUI-2-62): dama.ports and mh.dama_masters answered
by the real query functions (DEV-AX25 dama_ui_port, DEV-Statistik mh_ui_port) on a fake core with the test's ports
and MH list, so the window sees exactly the plain data the facade hands out."""
from types import SimpleNamespace

from fake_ui_client import FakeUiClient


def dama_facade(ports_of, mh_of) -> FakeUiClient:
    """ ports_of() -> {port_id: port} (dama_snapshot, dama_master_snapshot, portname); mh_of() -> MH list or None.
    Called on every query: a test may change ports and MH list between refreshes. """
    from ax25.ax25_ports.dama_ui_port import _ports
    from ax25.ax25_util.mh_ui_port import _dama_masters

    def core():
        return SimpleNamespace(port_manager=SimpleNamespace(ax25_ports=ports_of()), get_mh=mh_of)

    return FakeUiClient(queries={'dama.ports': lambda: _ports(core()),
                                 'mh.dama_masters': lambda: _dama_masters(core())})
