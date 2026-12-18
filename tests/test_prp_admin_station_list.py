"""
Stationsliste im PRP-Admin. Gesteuert wird immer von einer Sysop-Station aus:
- Sysop -> Node (MD2SAW CH 1 -> MD1TES CH 13 im selben PoPT): nur CH 1 (MD1TES) erscheint
- Sysop <-> Sysop (Loopback MD2SAW > MD2SAW-1): beide Enden erscheinen
- eigene Kennung unbekannt: ausgehende und ausdrücklich gewählte Verbindungen
Mit echten PRPremote-Instanzen (NET/ROM-L4-Sessions aus dem Phase-7-Test).
"""
from types import SimpleNamespace

import cli  # noqa: F401,E402  # Must be imported before UserDB/cfg to avoid circular imports.
from cli.cliStationIdent import get_station_id_obj
from gui.prp.admin import admin_window as aw
from prp.prp_const import PRP_VER_ADM_SIG
from tests.test_prp_netrom_l4 import _pair

SYSOP = '{PoPT-' + PRP_VER_ADM_SIG + '-4}'
NODE = '{PoPTNode-' + PRP_VER_ADM_SIG + '-4}'


def _listed(conns, explicit=()):
    ph = SimpleNamespace(connection_manager=SimpleNamespace(
        get_all_connections=lambda with_null=True: {i: c for i, c in enumerate(conns)}))
    win = SimpleNamespace(_gui_root=SimpleNamespace(get_PH_mainGUI=lambda: ph), _explicit_uids=set(explicit))
    return set(aw.PRPAdminWindow._all_prp(win))


def _setup(own_a, own_b):
    _eng, a, b = _pair()                    # a: MD2SAW ruft MD2BBS (ausgehend), b: eingehend
    a.cli.get_own_stat_identy = (lambda: get_station_id_obj(own_a)) if own_a else (lambda: None)
    b.cli.get_own_stat_identy = (lambda: get_station_id_obj(own_b)) if own_b else (lambda: None)
    return a, b


def test_sysop_controls_node_only_controlled_station_listed():
    a, b = _setup(SYSOP, NODE)
    assert _listed([a, b]) == {str(a.uid)}
    # auch wenn die Node-Seite ausdrücklich gewählt wird: dort werden wir gesteuert
    assert _listed([a, b], explicit={str(b.uid)}) == {str(a.uid)}


def test_sysop_loopback_both_ends_listed():
    a, b = _setup(SYSOP, SYSOP)
    assert _listed([a, b]) == {str(a.uid), str(b.uid)}


def test_incoming_sysop_side_listed_when_we_are_sysop():
    # Node ruft uns (Sysop) an: wir steuern trotzdem die Node
    a, b = _setup(NODE, SYSOP)
    assert _listed([a, b]) == {str(b.uid)}


def test_unknown_identity_falls_back_to_direction():
    a, b = _setup(None, None)
    assert _listed([a, b]) == {str(a.uid)}
    assert _listed([a, b], explicit={str(b.uid)}) == {str(a.uid), str(b.uid)}


def test_real_handshake_then_list():
    """ Nach echtem Handshake über den Circuit gilt dieselbe Regel """
    a, b = _setup(SYSOP, NODE)
    a.prp.manual_handshake()
    for _ in range(10):
        a.cron()
        b.cron()
    assert a.prp.is_handshake and b.prp.is_handshake
    assert _listed([a, b]) == {str(a.uid)}
