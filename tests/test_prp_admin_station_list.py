"""
Stationsliste im PRP-Admin. Gesteuert wird immer von einer Sysop-Station aus:
- Sysop -> Node (MD2SAW CH 1 -> MD1TES CH 13 im selben PoPT): nur CH 1 (MD1TES) erscheint
- Sysop <-> Sysop (Loopback MD2SAW > MD2SAW-1): beide Enden erscheinen
- vor dem Handshake: Kennung aus dem Connect-Text; keine PoPT-Kennung -> nur bei eigener Sysop-Seite
- R41 (Nutzerwunsch): nur PRP-fähige Verbindungen (Handshake oder PoPT-Kennung) auf den Benutzerkanälen
  1 .. SERVICE_CH_START-1; Service-Kanäle nie
Mit echten PRPremote-Instanzen (NET/ROM-L4-Sessions aus dem Phase-7-Test).
"""
from types import SimpleNamespace

import cli  # noqa: F401,E402  # Must be imported before UserDB/cfg to avoid circular imports.
from cli.cliStationIdent import get_station_id_obj
from gui.prp.admin import admin_window as aw
from prp import prp_station_view as sv     # R62: the window does not hand them on any more
from prp.prp_const import PRP_VER_ADM_SIG
from tests.test_prp_netrom_l4 import _pair

SYSOP = '{PoPT-' + PRP_VER_ADM_SIG + '-4}'
NODE = '{PoPTNode-' + PRP_VER_ADM_SIG + '-4}'


def _listed(conns):
    """ the uids the admin window lists (R56: snapshot prp.station_states of prp/prp_ui_port.py, which applies the
    station rule of prp/prp_station_view.py; the window shows its rows) """
    from prp.prp_ui_port import _station_states
    core = SimpleNamespace(get_all_connections=lambda: {i: c for i, c in enumerate(conns)})
    return set(_station_states(core))


def _setup(own_a, own_b):
    _eng, a, b = _pair()                    # a: MD2SAW ruft MD2BBS (ausgehend), b: eingehend
    a.cli.get_own_stat_identy = (lambda: get_station_id_obj(own_a)) if own_a else (lambda: None)
    b.cli.get_own_stat_identy = (lambda: get_station_id_obj(own_b)) if own_b else (lambda: None)
    a.cli.stat_identifier = None                 # Kennung der Gegenstation aus dem Connect-Text
    b.cli.stat_identifier = None
    a.ch_index, b.ch_index = 1, 2                # beide auf Benutzerkanälen
    return a, b


def _connect_idents(a, b, own_a, own_b):
    """ Jede Seite kennt die Kennung der anderen aus dem Connect-Text (PRP-fähig vor dem Handshake) """
    a.cli.stat_identifier = get_station_id_obj(own_b) if own_b else None
    b.cli.stat_identifier = get_station_id_obj(own_a) if own_a else None


def test_sysop_controls_node_only_controlled_station_listed():
    a, b = _setup(SYSOP, NODE)
    _connect_idents(a, b, SYSOP, NODE)
    assert _listed([a, b]) == {str(a.uid)}


def test_sysop_loopback_both_ends_listed():
    a, b = _setup(SYSOP, SYSOP)
    _connect_idents(a, b, SYSOP, SYSOP)
    assert _listed([a, b]) == {str(a.uid), str(b.uid)}


def test_incoming_sysop_side_listed_when_we_are_sysop():
    # Node ruft uns (Sysop) an: wir steuern trotzdem die Node
    a, b = _setup(NODE, SYSOP)
    _connect_idents(a, b, NODE, SYSOP)
    assert _listed([a, b]) == {str(b.uid)}


def test_unknown_station_not_listed():
    # kein PoPT erkannt, eigene Seite kein Sysop (z. B. CB0SAW ruft die Node MD1TES)
    a, b = _setup(None, NODE)
    assert _listed([a, b]) == set()


def test_before_handshake_connect_identity_decides():
    # Loopback vor dem Handshake: CH 1 kennt 'PoPTNode' aus dem Connect-Text, CH 13 'PoPT'
    a, b = _setup(None, NODE)
    a.cli.stat_identifier = get_station_id_obj(NODE)
    b.cli.stat_identifier = get_station_id_obj(SYSOP)
    assert _listed([a, b]) == {str(a.prp.uid)}


def test_same_connection_uid_both_ends_listed():
    # Loopback: beide Verbindungen haben dieselbe Verbindungs-UID, die PRP-UIDs unterscheiden sich
    a, b = _setup(SYSOP, SYSOP)
    _connect_idents(a, b, SYSOP, SYSOP)
    ca = SimpleNamespace(uid='MD1TES:MD2SAW-1', prp=a.prp, ch_index=1)
    cb = SimpleNamespace(uid='MD1TES:MD2SAW-1', prp=b.prp, ch_index=3)
    assert str(a.prp.uid) != str(b.prp.uid)
    assert _listed([ca, cb]) == {str(a.prp.uid), str(b.prp.uid)}


def test_real_handshake_then_list():
    """ Nach echtem Handshake über den Circuit gilt dieselbe Regel """
    a, b = _setup(SYSOP, NODE)
    a.prp.manual_handshake()
    for _ in range(10):
        a.cron()
        b.cron()
    assert a.prp.is_handshake and b.prp.is_handshake
    assert _listed([a, b]) == {str(a.uid)}


def _handshake(a, b):
    a.prp.manual_handshake()
    for _ in range(10):
        a.cron()
        b.cron()
    assert a.prp.is_handshake and b.prp.is_handshake


def test_loopback_like_user_report_remote_identity_decides():
    """
    Loopback MD2SAW-1 (CH 1) > MD1TES (CH 13) im selben PoPT: beide Enden melden sich als
    eingehend, MD2SAW-1 hat keine eigene Stationskonfiguration (eigene CLI-Kennung fehlt).
    Entscheidend ist die im Handshake empfangene Kennung: CH 1 sieht 'PoPTNode', CH 13 sieht 'PoPT'.
    """
    a, b = _setup(SYSOP, NODE)
    _handshake(a, b)
    a.cli.get_own_stat_identy = lambda: None            # eigene Kennung auf CH 1 unbekannt
    a._incoming_conn = True                             # Richtung täuscht
    assert a.prp.prp_state_manager.get_remote('stat_identy').typ == 'NODE'
    assert b.prp.prp_state_manager.get_remote('stat_identy').typ == 'SYSOP'
    assert _listed([a, b]) == {str(a.uid)}


def test_loopback_sysop_sysop_after_handshake_both_listed():
    a, b = _setup(SYSOP, SYSOP)
    _handshake(a, b)
    b._incoming_conn = True
    assert _listed([a, b]) == {str(a.uid), str(b.uid)}


def test_remote_monitor_frames_of_the_selected_link_only():
    """ R56 2b: the core keeps the monitor frames per PRP link; the window asks the selected station for the
    frames after the last one shown - no PRP-UID direction to match any more (the old report: an incoming link gave
    the frames with the reversed UID). R62: with their text, rendered in the core (prp.mon_text) with the tab's
    settings """
    got, asked = [], []

    class Prp:
        uid, inst = 'MD2SAW-1:MD1TES', 1

        def mon_text_since(self, seq, last=0, mon_cfg=None):
            asked.append((seq, last, mon_cfg))
            return (seq + 2, [({'n': seq + 1}, f't{seq + 1}'), ({'n': seq + 2}, f't{seq + 2}')], False)

        def mon_text_async(self, seq, done, mon_cfg=None):
            """ PRIO 167: the answer comes later (answer()); one at a time """
            pending.append(lambda: done(*self.mon_text_since(seq, mon_cfg=mon_cfg)))
            return len(asked) + len(pending)
    pending = []

    def answer():
        while pending:
            pending.pop(0)()
    prp = Prp()
    tab = SimpleNamespace(add_packet=lambda f, t: got.append((f, t)), mon_cfg=lambda: {'hex_out': True})
    win = SimpleNamespace(_stations={prp.uid: prp}, _prp=prp, _mon_uid=None, _mon_seq=0, _mon_inst=None,
                          _monitor_tab=lambda: tab, _mon_ticket=0)
    win._pull_monitor = lambda: aw.PRPAdminWindow._pull_monitor(win)
    aw.PRPAdminWindow._pull_monitor(win)
    assert got == [], 'nothing before the station was shown'
    assert aw.PRPAdminWindow.monitor_history(win, prp.uid) == [({'n': 1}, 't1'), ({'n': 2}, 't2')]
    aw.PRPAdminWindow._pull_monitor(win)
    aw.PRPAdminWindow._pull_monitor(win)                                 # one on the way: no second ask
    assert got == [] and len(pending) == 1, 'the window never waits for the answer'
    answer()
    assert got == [({'n': 3}, 't3'), ({'n': 4}, 't4')] and asked[-1] == (2, 0, {'hex_out': True})
    aw.PRPAdminWindow._pull_monitor(win)
    win.__dict__['_mon_uid'] = 'MD9OTH-1:MD1TES'                         # another station meanwhile
    answer()
    assert len(got) == 2, 'an answer for the station shown before is dropped'
    win._mon_uid = prp.uid
    win._prp = None
    aw.PRPAdminWindow._pull_monitor(win)                                 # no station chosen
    assert len(got) == 2


# == R41 Nutzerwunsch: nur PRP-fähige Stationen, nur Benutzerkanäle

def test_service_channels_never_listed():
    from cfg.constant import SERVICE_CH_START
    a, b = _setup(SYSOP, SYSOP)
    _connect_idents(a, b, SYSOP, SYSOP)
    b.ch_index = SERVICE_CH_START                       # erster Service-Kanal
    assert _listed([a, b]) == {str(a.uid)}
    a.ch_index = SERVICE_CH_START - 1                   # letzter Benutzerkanal
    assert _listed([a, b]) == {str(a.uid)}
    a.ch_index = 0                                      # kein Kanal
    assert _listed([a, b]) == set()


def test_station_without_prp_not_listed():
    """ wie im Bildschirmfoto: CH 7 / CH 12 sprechen kein PRP (keine PoPT-Kennung, kein Handshake) """
    a, b = _setup(SYSOP, SYSOP)
    a.cli.stat_identifier = get_station_id_obj('[FBB-7.0.11-AB1FHMRX$]')   # BBS, kein PoPT
    assert _listed([a, b]) == set()


def test_station_appears_when_prp_capable_and_goes_after_disconnect():
    a, b = _setup(SYSOP, SYSOP)
    assert _listed([a, b]) == set()                     # noch nichts erkannt
    a.cli.stat_identifier = get_station_id_obj(SYSOP)   # Connect-Text kommt an
    assert _listed([a, b]) == {str(a.uid)}
    assert _listed([b]) == set()                        # Verbindung a getrennt


def test_station_listed_after_handshake_without_connect_text():
    a, b = _setup(SYSOP, SYSOP)
    _handshake(a, b)
    assert _listed([a, b]) == {str(a.uid), str(b.uid)}


def test_helpers_fail_closed():
    assert sv.user_channel(SimpleNamespace(ch_index='x')) is False
    assert sv.user_channel(SimpleNamespace()) is False
    bad = SimpleNamespace(cli=None)                     # kein PRP-Zustand, keine Kennung
    assert sv.prp_capable(bad) is False

# unittest: run the test functions above (tests/fn_testcase.py)
from tests.fn_testcase import function_test_case  # noqa: E402

TestCase = function_test_case(globals())
