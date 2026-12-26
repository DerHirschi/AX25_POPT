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


PRP_GEHEIM_SHA256 = __import__('hashlib').sha256(b'geheim').hexdigest()     # N169 (prp_pw_sha256)


def _cli(_sess):
    c = mock.Mock()
    c.call_unproven = lambda: False         # the call is proven (a Mock answer counts as unproven: auto login)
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
    # N54: PRP admin only for the level 'admin' (no automatic grant with the PRP login any more)
    entry = lambda c, add_new=True: mock.MagicMock(Encoding='UTF-8', Language=0, blocked=False, rights='admin',
                                                                   auth_password='geheim', prp_pw_sha256=PRP_GEHEIM_SHA256, prp_auto_login=True)  # noqa: E731
    conn_manager = SimpleNamespace(l4_sessions={})
    user_db = SimpleNamespace(get_entry=entry)

    def core():
        # two stations = two PoPT instances (own core each; L1: login challenges are per instance)
        popt = mock.MagicMock()
        popt.connection_manager = conn_manager
        popt.userDB = user_db
        popt.get_routing_engine = lambda: eng
        popt.get_gui = lambda: None
        return popt
    with mock.patch.object(NetRomL4Session, '_init_cli', lambda s: setattr(s, 'cli', _cli(s))):
        a = NetRomL4Session(core(), 'MD2BBS', 'MD2SAW')
        b = NetRomL4Session(core(), 'MD2SAW', 'MD2BBS')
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
    a.cron()          # Klartext geht wie bei AX.25 über den PRP-Sendepuffer raus (nie mitten in einen Frame)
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


def test_plain_text_never_inside_prp_frame_on_l4():
    """ Review-Fund: CLI-Text ging per l4_send sofort raus, mitten in einen halb gesendeten PRP-Frame """
    import os
    eng, a, b = _pair()
    a.prp.manual_handshake()
    for _ in range(20):
        a.cron()
        b.cron()
    wire = []

    class _Hold:
        def l4_send(self, cir, data):
            cir.tx_in.append(bytes(data))
            wire.append(bytes(data))
            return True
    b._popt_handler.get_routing_engine = lambda: _Hold()
    b.prp.prp_tx(27, False, os.urandom(1000), prio=True, compress=False)
    b.parm_MaxFrame = 2
    b.cron()
    b.tx_buf_rawData.buffer_write(b'CLI TEXT\r')
    for _ in range(4):
        b.circuit.tx_in.clear()
        b.cron()
    stream = b''.join(wire)
    assert stream.endswith(b'CLI TEXT\r')
    a.cli.cli_exec.reset_mock()
    for w in wire:
        a.receive_netrom_data(w)
    assert [c.args[0] for c in a.cli.cli_exec.call_args_list] == [b'CLI TEXT\r']


def test_remote_monitor_skips_netrom_interlinks():
    """ Review-Fund: Interlink-Frames des eigenen Circuits wurden mitgeschickt -> Rückkopplung """
    import datetime
    from ax25.ax25_l2.ax25dec_enc import AX25Frame

    def conf(frm, to, cf):
        frame = AX25Frame(dict(from_call_str=frm, to_call_str=to, via_calls=[], axip_add=('', 0)))
        frame.ctl_byte.IcByte()
        frame.pid_byte.pac_types[0xCF if cf else 0xF0]()
        frame.payload = b'\x00' * 30
        frame.encode_ax25frame()
        c = frame.get_frame_conf()
        c.update(tx=True, port=1, rx_time=datetime.datetime.now(), uid=f'{frm}:{to}')
        return c
    eng, a, b = _pair()
    a.prp.manual_handshake()
    for _ in range(20):
        a.cron()
        b.cron()
    sm = b.prp.prp_state_manager
    sm.set_own('gui_rem_mon', True)
    sm.set_own('rem_mon_port', 1)
    seen = []
    b._prp_remote.remote_monitor_update = lambda c: seen.append((c['from_call_str'], c['to_call_str']))
    b.remote_monitor_update_tx(conf('MD2SAW-1', 'NODE2', True))    # Interlink (PID CF)
    b.remote_monitor_update_tx(conf('NODE2', 'MD2SAW-1', False))   # RR/I auf demselben Link
    b.remote_monitor_update_tx(conf('DL1ABC', 'DB0XYZ', False))    # normaler Verkehr
    assert seen == [('DL1ABC', 'DB0XYZ')]


# unittest: run the test functions above (tests/fn_testcase.py)
from tests.fn_testcase import function_test_case  # noqa: E402

TestCase = function_test_case(globals())
