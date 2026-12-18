"""
Phase 7: PRP über NET/ROM-L4-Circuits. Zwei echte NetRomL4Session mit echtem PRPremote, verbunden über
eine Fake-Engine (l4_send liefert direkt an die Gegenseite). Handshake, Klartext bleibt Klartext,
Link-Sessions (Transit) bleiben unberührt.
"""
from collections import deque
from types import SimpleNamespace
from unittest import mock

import cli  # noqa: F401  # Must be imported before UserDB/cfg to avoid circular imports.
from ax25.ax25_netrom.l4_session import NetRomL4Session, _DummyPRP
from prp.prp_const import PRP_VER_ADM_SIG
from cli.cliStationIdent import get_station_id_obj


def _cli(_sess):
    c = mock.Mock()
    c.get_own_stat_identy = lambda: get_station_id_obj('{PoPT-' + PRP_VER_ADM_SIG + '-4}')
    return c
class _Engine:
    def __init__(self):
        self.peer = {}
        self.sent = []

    def l4_send(self, cir, data):
        self.sent.append(bytes(data))
        self.peer[id(cir)].receive_netrom_data(bytes(data))
        return True

    def l4_disconnect(self, cir):
        pass


def _pair():
    eng = _Engine()
    entry = lambda c, add_new=True: mock.MagicMock(Encoding='UTF-8', Language=0, blocked=False,
                                                                   auth_password='geheim', prp_auto_login=True)  # noqa: E731
    popt = mock.MagicMock()
    popt.connection_manager = SimpleNamespace(l4_sessions={})
    popt.userDB = SimpleNamespace(get_entry=entry)
    popt.get_routing_engine = lambda: eng
    popt.get_gui = lambda: None
    with mock.patch.object(NetRomL4Session, '_init_cli', lambda s: setattr(s, 'cli', _cli(s))):
        a = NetRomL4Session(popt, 'MD2BBS', 'MD2SAW')
        b = NetRomL4Session(popt, 'MD2SAW', 'MD2BBS')
    a.circuit = SimpleNamespace(state=2, tx_in=deque(), numtx=0)
    b.circuit = SimpleNamespace(state=2, tx_in=deque(), numtx=0)
    b._incoming_conn = True
    eng.peer[id(a.circuit)] = b
    eng.peer[id(b.circuit)] = a
    return eng, a, b


def test_sessions_get_real_prp():
    _eng, a, b = _pair()
    assert not isinstance(a.prp, _DummyPRP) and not isinstance(b.prp, _DummyPRP)


def test_plain_text_still_reaches_cli():
    _eng, a, b = _pair()
    a.send_data(b'Hallo Node\r', gui_echo=False)
    b.cli.cli_exec.assert_called_with(b'Hallo Node\r')


def test_handshake_over_circuit():
    eng, a, b = _pair()
    assert a.prp.manual_handshake()
    for _ in range(10):
        a.cron()
        b.cron()
    assert eng.sent, 'nothing sent over the circuit'
    assert eng.sent[0].startswith(b'\x8d\x81')
    assert a.prp.is_handshake and b.prp.is_handshake
    # PRP-Frames kamen nicht als Text in der CLI an
    for call in b.cli.cli_exec.call_args_list:
        assert b'\x8d\x81' not in call.args[0]


def test_login_and_signed_admin_ping_over_circuit():
    eng, a, b = _pair()
    a.prp.manual_handshake()
    for _ in range(20):
        a.cron()
        b.cron()
    assert a.prp.get_rem_state_by_key('login_ok'), 'auto login failed'
    assert a.prp.prp_auth.admin_sig.can_sign and b.prp.prp_auth.admin_sig.has_rx_key
    got = []
    a.prp.prp_admin.send_admin_request_seq(15, b'{"ts":1}', callback=lambda op, data: got.append(data))
    for _ in range(10):
        a.cron()
        b.cron()
    admin = [f for f in eng.sent if f[2] & 0x3F == 27]
    assert admin and admin[0][2] & 0x40                      # Request
    assert not admin[0][2] & 0x80 and admin[0][5] & 0x80     # unkomprimiert, ADMIN-FLAG S = signiert
    assert got, 'no admin answer over NET/ROM'
def test_link_sessions_pass_data_untouched():
    _eng, a, b = _pair()
    b.is_link = True
    b.LINK_Connection = mock.Mock()
    frame = b'\x8d\x81\x14\x00\x00xx'
    b.receive_netrom_data(frame)
    assert b.LINK_rx_buff.buffer_flush() == frame
