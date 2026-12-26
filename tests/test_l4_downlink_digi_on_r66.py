"""
KOORDINATION>CORE-108 (live 26.12., anonymised): an L+ downlink of a NET/ROM circuit (L4 session, own_port
_DummyPort) to a local station, with the digi on for the node call. On the UA accept_connection took the digi
branch and called _DummyPort.accept_digi_conn: AttributeError on every RX, the downlink never came up. Now a link
without an AX.25 port behind it never takes the digi branch: '*** Connected to' goes to the circuit as without
digi; accept_digi_connection is fail-closed. A real AX.25 link with the digi on still joins as digi.
"""
import cli  # noqa: F401  (import order)
import unittest
from types import SimpleNamespace
from unittest import mock

from ax25.ax25_l3 import ax25Connection
from ax25.ax25_l3.ax25Connection import AX25Conn
from ax25.ax25_netrom.l4_session import _DummyPort
from log_assert import assert_no_logs


def downlink(link):
    sent = []
    conn = SimpleNamespace(LINK_Connection=link, is_digi=False, digi_call='MD2NOD', to_call_str='MD2XXX',
                           uid='MD2NOD:MD2XXX', own_port=SimpleNamespace(), _set_user_db_ent=mock.Mock(),
                           _l3_link_event=mock.Mock(), _linked_cli_state=mock.Mock(),
                           send_to_link=sent.append,
                           _popt_handler=SimpleNamespace(connection_manager=mock.Mock()))
    conn.accept_digi_connection = lambda: AX25Conn.accept_digi_connection(conn)
    return conn, sent


def l4_session():
    session = SimpleNamespace(port_id=0, _popt_handler=None, uid='MD5USR:MD2NOD')
    session.own_port = _DummyPort(session)
    return session


class TestDownlinkDigiOn(unittest.TestCase):
    def setUp(self):
        p = mock.patch.object(ax25Connection.POPT_CFG, 'get_digi_is_enabled', return_value=True)
        self.digi_on = p.start()
        self.addCleanup(p.stop)

    def test_l4_downlink_with_digi_on(self):
        conn, sent = downlink(l4_session())
        with assert_no_logs(self, level='WARNING'):
            AX25Conn.accept_connection(conn)
        self.assertEqual(sent, [b'\r*** Connected to MD2XXX\r'])
        self.assertFalse(conn.is_digi)

    def test_digi_ssid_path(self):
        conn, sent = downlink(l4_session())
        conn.digi_call = 'MD2NOD-1'
        AX25Conn.accept_connection(conn)
        self.assertEqual(sent, [b'\r*** Connected to MD2XXX\r'])

    def test_accept_digi_connection_fail_closed(self):
        conn, _ = downlink(l4_session())
        self.assertFalse(AX25Conn.accept_digi_connection(conn))

    def test_local_link_session_port_too(self):
        session = SimpleNamespace(uid='MD5USR:MD2NOD', own_port=SimpleNamespace(port_id=0))   # no accept_digi_conn
        conn, sent = downlink(session)
        AX25Conn.accept_connection(conn)
        self.assertEqual(sent, [b'\r*** Connected to MD2XXX\r'])

    def test_real_ax25_link_still_joins_as_digi(self):
        port = SimpleNamespace(accept_digi_conn=mock.Mock(return_value=True))
        link = SimpleNamespace(uid='MD5USR:MD2NOD', own_port=port)
        conn, sent = downlink(link)
        conn.own_port = port
        AX25Conn.accept_connection(conn)
        self.assertTrue(conn.is_digi)
        self.assertEqual(sent, [])
        port.accept_digi_conn.assert_called_once()


if __name__ == '__main__':
    unittest.main()
