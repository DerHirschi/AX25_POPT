import cli  # noqa: F401  (import order: avoids circular imports)
"""
R83-2 D4 addition (KOORDINATION>CORE-372, user 02.01.): a station text with "\\033[" (made ESC by the CLI, D4)
reaches a station without ANSI without its sequences - on every way station texts go out: AX.25 (radio), Telnet
(also the telnet guest), NET/ROM L4, the local link (was open: LocalLinkSession.send_data had no filter - the
node's text went out with ESC and reached the user through its uplink, whose link carries it untouched), the PRP
CLI-ESC text (filtered before it is packed), and the C-text right after the connect, before the peer's {..}
(then the stored software_str decides; none = filtered). Order: notation -> ESC (cliMain) first, then the filter
(send_data). A station with ANSI keeps it. An onward connect from Telnet carries the reached station's bytes -
its own link is not touched (spec 2.5), the node's texts before it are filtered at the node side (local link).
Calls MD<n>xxx.
"""
import unittest
from types import SimpleNamespace
from unittest import mock

from classes.CLbuffers import ListBuffer
from ax25.ax25_netrom.l4_session import NetRomL4Session
from fnc.ansi_notation import ansi_notation_to_esc
from tests import test_prp_local_link_r83_1 as ll
from tests.test_cli_ident_ansi_r82 import _conn

TEXT = ansi_notation_to_esc('\\033[1;36mHallo\\033[0m MD1NODE\r').encode()     # as the CLI loads it (D4)
PLAIN = b'Hallo MD1NODE\r'
NO_ANSI, WITH_ANSI = '{TNN-1.79-4}', '{PoPT-2.127.104-4A}'


def _ax25(ident, **kw):
    conn = _conn(ident, _await_disco=False, ft_obj=None, is_incoming_conn=True, tx_buf_rawData=ListBuffer(),
                 prp_active=lambda: False, _link_holder_reset=lambda: None, _send_gui_QSO_tx=lambda d: None, **kw)
    return conn


def _ax25_out(conn, data, **kw):
    from ax25.ax25_l3.ax25Connection import AX25Conn
    AX25Conn.send_data(conn, data, **kw)
    return b''.join(conn.tx_buf_rawData.buffer_read_all())


class TestWays(unittest.TestCase):
    def test_notation_became_esc(self):
        self.assertIn(b'\x1b[1;36m', TEXT)

    def test_ax25_radio(self):
        self.assertEqual(_ax25_out(_ax25(NO_ANSI), TEXT), PLAIN)
        self.assertEqual(_ax25_out(_ax25(WITH_ANSI), TEXT), TEXT)

    def test_telnet_user_and_guest(self):
        """ a Telnet user is an AX25Conn of the Telnet port (ax25Port_Telnet), the guest with its fixed level """
        port = SimpleNamespace(port_typ='TELNET', is_guest_user=lambda conn: True)
        for kw in (dict(own_port=SimpleNamespace(port_typ='TELNET')),
                   dict(own_port=port, fixed_rights_level='telnet_guest')):
            self.assertEqual(_ax25_out(_ax25('', **kw), TEXT), PLAIN, kw)

    def test_netrom_l4(self):
        sent = []
        engine = SimpleNamespace(l4_send=lambda circuit, data: sent.append(data) or True)
        for ident, want in ((NO_ANSI, PLAIN), (WITH_ANSI, TEXT)):
            c = _conn(ident, _disconnected=False, ft_obj=None, _has_prp=False, circuit=object(), tx_pack_count=0,
                      tx_byte_count=0, _link_holder_reset=lambda: None, _get_engine=lambda: engine,
                      _send_gui_QSO_tx=lambda d: None, _onward_tx=lambda data, gap: None)
            sent.clear()
            self.assertTrue(NetRomL4Session.send_data(c, TEXT))
            self.assertEqual(b''.join(sent), want, ident)

    def test_prp_cli_esc_text(self):
        """ use_prp with PRP on: the text is filtered before PRP packs it (AX.25 and L4 alike) """
        packed = []
        prp = SimpleNamespace(prp_tx_esc_cli=lambda data: packed.append(data) or True,
                              get_cli_esc_sender_status=lambda: '')
        conn = _ax25(NO_ANSI, _prp_remote=prp, send_gui_QSO_PRPstatus=lambda **k: None)
        conn.prp_active = lambda: True
        from ax25.ax25_l3.ax25Connection import AX25Conn
        self.assertTrue(AX25Conn.send_data(conn, TEXT, use_prp=True))
        c = _conn(NO_ANSI, _disconnected=False, ft_obj=None, _has_prp=True, _prp_remote=prp,
                  _link_holder_reset=lambda: None, _send_gui_QSO_tx=lambda d: None, _onward_tx=lambda data, gap: None,
                  send_gui_QSO_PRPstatus=lambda **k: None)
        self.assertTrue(NetRomL4Session.send_data(c, TEXT, use_prp=True))
        self.assertEqual(packed, [PLAIN, PLAIN])

    def test_c_text_before_the_peer_id(self):
        """ right after the connect no {..} yet: the stored software_str decides, none = filtered (fail closed) """
        self.assertEqual(_ax25_out(_ax25(''), TEXT), PLAIN)
        self.assertEqual(_ax25_out(_ax25('', stored=WITH_ANSI), TEXT), TEXT)
        self.assertEqual(_ax25_out(_ax25('', stored=NO_ANSI), TEXT), PLAIN)


class TestLocalLink(unittest.TestCase):
    def pair(self, ansi='auto', stored='', station=True):
        _eng, a, b = ll._local_pair()
        b.user_db_ent = SimpleNamespace(ansi=ansi, Encoding='UTF-8', software_str=stored)
        b._stat_cfg = dict(b._stat_cfg, stat_parm_ansi=station)    # R83-2 D5: the own station's 'send ANSI'
        b.cli = SimpleNamespace(stat_identifier=None)
        return a, b, ll._wire_bytes(b)

    def test_node_text_over_the_local_link(self):
        _a, b, wire = self.pair()
        self.assertTrue(b.send_data(TEXT))
        self.assertEqual(b''.join(wire), PLAIN)

    def test_peer_with_ansi_keeps_it(self):
        for kw in (dict(ansi='yes'), dict(stored=WITH_ANSI)):
            _a, b, wire = self.pair(**kw)
            self.assertTrue(b.send_data(TEXT))
            self.assertEqual(b''.join(wire), TEXT, kw)

    def test_file_transfer_and_forward_untouched(self):
        _a, b, wire = self.pair()
        self.assertTrue(b.send_data(TEXT, file_trans=True))
        b.bbs_connection = object()
        self.assertTrue(b.send_data(TEXT))
        self.assertEqual(b''.join(wire), TEXT + TEXT)

    def test_telnet_user_through_its_uplink(self):
        """ the Telnet user's link to the node carries the node's bytes as they come: filtered at the node side """
        a, b, wire = self.pair()
        user = _ax25('', is_link=True)                  # the Telnet connection, linked to the local link (uplink a)
        self.assertTrue(b.send_data(TEXT))
        self.assertEqual(_ax25_out(user, b''.join(wire)), PLAIN)
        self.assertEqual(_ax25_out(_ax25('', is_link=True), TEXT), TEXT)          # a link itself: untouched (2.5)
        self.assertIsNotNone(a)

    def test_only_a_sequence_sends_nothing(self):
        _a, b, wire = self.pair()
        with mock.patch.object(b, '_prp_to_wire') as prp_out:
            self.assertTrue(b.send_data(b'\x1b[0m'))
        self.assertEqual(wire, [])
        prp_out.assert_not_called()


if __name__ == '__main__':
    unittest.main()
