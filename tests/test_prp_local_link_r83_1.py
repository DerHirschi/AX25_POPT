"""
R83-1 C8 (KOORDINATION>CORE-349/355, user 01.01.): PRP over a local link. The sysop station MD2AAA has no link
partner but the local link to its own node MD2BBB; its way is MD2AAA > local link > node MD2BBB > NET/ROM > a foreign
PoPT station. Before: LocalLinkSession._init_prp gave _DummyPRP - the side bar said 'no PRP station', no handshake.
Now (as NET/ROM L4, PRP phase 7): a real PRPremote on both ends of a local link; the node side answers while it runs
its CLI (PRP directly with the own node) and passes PRP frames through untouched once it linked on (is_link) - the
sysop reaches the foreign station end to end. Real LocalLinkSession / NetRomL4Session / PRPremote, the CLI a mock
(as tests/test_prp_netrom_l4). Calls MD<n>xxx, password made up.
"""
import hashlib
import unittest
from collections import deque
from types import SimpleNamespace
from unittest import mock

import cli  # noqa: F401  # Must be imported before UserDB/cfg to avoid circular imports.
from ax25.ax25_netrom.l4_session import NetRomL4Session, _DummyPRP
from ax25.ax25_netrom.local_link import LocalLinkSession
from cli.cliStationIdent import get_station_id_obj
from prp.prp_const import PRP_VER_ADM_SIG
from prp.prp_station_view import link_prp

PW_SHA = hashlib.sha256(b'geheim').hexdigest()
SYSOP, NODE, FOREIGN = 'MD2AAA', 'MD2BBB', 'MD3CCC'
HS = b'\x8d\x81'                        # start of a PRP handshake frame (tests/test_prp_netrom_l4)


def _cli(_sess):
    c = mock.Mock()
    c.call_unproven = lambda: False
    c.get_own_stat_identy = lambda: get_station_id_obj('{PoPT-' + PRP_VER_ADM_SIG + '-4}')
    return c


class _Engine:
    def __init__(self):
        self.peer, self.sent = {}, []

    def l4_send(self, cir, data):
        self.sent.append(bytes(data))
        self.peer[id(cir)].receive_netrom_data(bytes(data))
        return True

    def l4_disconnect(self, cir):
        pass


def _core(eng):
    entry = lambda c, add_new=True: mock.MagicMock(  # noqa: E731
        Encoding='UTF-8', Language=0, blocked=False, rights='admin', auth_password='geheim',
        prp_pw_sha256=PW_SHA, prp_auto_login=True)
    popt = mock.MagicMock()
    popt.connection_manager = SimpleNamespace(l4_sessions={})
    popt.userDB = SimpleNamespace(get_entry=entry)
    popt.get_routing_engine = lambda: eng
    popt.get_gui = lambda: None
    return popt


def _local_pair(eng=None):
    """ a: the sysop's channel (uplink of a GUI local connect), b: the node side (incoming, runs the node CLI) """
    eng = eng or _Engine()
    with mock.patch.object(NetRomL4Session, '_init_cli', lambda s: setattr(s, 'cli', _cli(s))):
        b = LocalLinkSession(_core(eng), dest_call=SYSOP, own_call=NODE, incoming=True)
        a = LocalLinkSession(_core(eng), dest_call=NODE, own_call=SYSOP)
    a._wire, b._wire = b, a
    return eng, a, b


def _spin(*sessions, n=30):
    for _ in range(n):
        for s in sessions:
            s.cron()


def _wire_bytes(sess):
    """ what went onto the wire of sess, by counting what the other side got (a tap on the wire buffer) """
    got = []
    real = sess._wire._wire_rx.buffer_write
    sess._wire._wire_rx.buffer_write = lambda data: (got.append(bytes(data)), real(data))[1]
    return got



class TestPrpLocalLink(unittest.TestCase):
    def test_local_link_has_real_prp(self):
        _eng, a, b = _local_pair()
        assert not isinstance(a.prp, _DummyPRP) and not isinstance(b.prp, _DummyPRP)
        assert link_prp(a) is a.prp                 # the side bar's reader (prp.chan_states) finds it


    def test_plain_text_reaches_the_node_cli(self):
        _eng, a, b = _local_pair()
        assert a.send_data(b'Hallo Node\r', gui_echo=False)
        _spin(a, b, n=3)
        b.cli.cli_exec.assert_called_with(b'Hallo Node\r')


    def test_handshake_and_login_directly_with_the_own_node(self):
        _eng, a, b = _local_pair()
        on_wire = _wire_bytes(a)
        assert a.prp.manual_handshake()
        _spin(a, b)
        assert b''.join(on_wire).startswith(HS)
        assert a.prp.is_handshake and b.prp.is_handshake
        assert a.prp.get_rem_state_by_key('login_ok'), 'auto login failed'
        for call in b.cli.cli_exec.call_args_list:                  # no PRP frame as text in the node CLI
            assert HS not in call.args[0]


    def test_text_and_frames_in_order_on_the_wire(self):
        _eng, a, b = _local_pair()
        on_wire = _wire_bytes(a)
        a.prp.manual_handshake()
        a.send_data(b'erst Text\r', gui_echo=False)
        _spin(a, b, n=1)
        data = b''.join(on_wire)
        assert HS in data and b'erst Text\r' in data
        i, j = data.index(HS), data.index(b'erst Text\r')
        assert not (i < j < i + 4), 'text inside a PRP frame'


    def test_node_linked_on_passes_prp_through_to_the_foreign_station(self):
        """ MD2AAA > local link > node MD2BBB (linked on) > NET/ROM circuit > MD3CCC (PoPT): handshake end to end """
        eng = _Engine()
        eng, a, b = _local_pair(eng)
        with mock.patch.object(NetRomL4Session, '_init_cli', lambda s: setattr(s, 'cli', _cli(s))):
            c = NetRomL4Session(_core(eng), FOREIGN, NODE)          # the node's circuit to the foreign station
            d = NetRomL4Session(_core(eng), NODE, FOREIGN)          # the foreign PoPT station
        c.circuit = SimpleNamespace(state=2, tx_in=deque(), numtx=0)
        d.circuit = SimpleNamespace(state=2, tx_in=deque(), numtx=0)
        d._incoming_conn = True
        eng.peer[id(c.circuit)], eng.peer[id(d.circuit)] = d, c
        for x, y in ((b, c), (c, b)):                               # the node's CLI 'C MD3CCC': b <-> c linked
            x.is_link, x.LINK_Connection = True, y
        assert not b._has_prp and not c._has_prp                    # the node is transparent
        assert a.prp.manual_handshake()
        _spin(a, b, c, d, n=40)
        assert a.prp.is_handshake and d.prp.is_handshake, 'no handshake end to end'
        assert not b.prp.is_handshake and not c.prp.is_handshake    # the node took no part
        assert a.prp.get_rem_state_by_key('login_ok'), 'no login at the foreign station'
        assert any(s.startswith(HS) for s in eng.sent), 'the frame did not reach the circuit whole'


    def test_text_left_in_the_prp_buffer_goes_when_the_node_links_on(self):
        _eng, a, b = _local_pair()
        b._prp_raw_out.buffer_write(b'Rest\r')
        b.is_link, b.LINK_Connection = True, SimpleNamespace()
        on_wire = _wire_bytes(b)
        b._prp_flush_plain()
        assert b''.join(on_wire) == b'Rest\r' and b._prp_raw_out.is_empty


    def test_nothing_onto_an_ended_wire(self):
        _eng, a, b = _local_pair()
        a.prp.manual_handshake()
        b._wire_rx.buffer_flush()
        a._wire_end = 'disc'
        a._prp_cron()
        assert b._wire_rx.is_empty


if __name__ == '__main__':
    unittest.main()
