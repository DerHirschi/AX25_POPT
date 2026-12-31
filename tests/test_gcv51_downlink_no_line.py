"""
GCV-51 (TESTWACHE>KOORDINATION-474): 'C TGT1' at N, NET/ROM L4 to Z, Z makes the AX.25 downlink to the L/L+
station. The user read '*** Connected to' twice (N's line and the one of Z's downlink) and on the way back
'*** Reconnected to ZZZ3' before '*** Reconnected to NOD2', though never at Z's prompt. Now the downlink says
no line of its own, either way (the way itself: tests/tw_order/ways.py test_09, mock/real/delay). Stand-ins:
the downlink's AX25Conn with its L4 session; counter-check: a link that is no downlink keeps its lines.
"""
import cli  # noqa: F401  (import order)
import unittest
from types import SimpleNamespace
from unittest import mock

from ax25.ax25_l3.ax25Connection import AX25Conn


def _conn(link):
    sent = []
    conn = SimpleNamespace(LINK_Connection=link, is_digi=False, digi_call='MD2NOD', to_call_str='MD1TGX',
                           uid='MD2NOD:MD1TGX', own_port=SimpleNamespace(), _set_user_db_ent=mock.Mock(),
                           _l3_link_event=mock.Mock(), _linked_cli_state=mock.Mock(), send_to_link=sent.append,
                           _popt_handler=SimpleNamespace(connection_manager=mock.Mock()))
    return conn, sent


def _session(downlink):
    return SimpleNamespace(uid='MD5USR:MD2NOD', own_port=SimpleNamespace(port_id=0), downlink=downlink,
                           my_call_str='MD2NOD', send_sys_Msg_to_gui=mock.Mock())


class TestConnected(unittest.TestCase):

    def test_downlink_says_no_line(self):
        conn, sent = _conn(_session(True))
        AX25Conn.accept_connection(conn)
        self.assertEqual(sent, [])
        conn._linked_cli_state.assert_called_once()          # the session still learns it is up (CON ACK)

    def test_other_link_keeps_its_line(self):
        conn, sent = _conn(_session(False))
        AX25Conn.accept_connection(conn)
        self.assertEqual(sent, [b'\r*** Connected to MD1TGX\r'])


class TestReconnected(unittest.TestCase):

    def _disco(self, downlink):
        link = _session(downlink)
        conn, sent = _conn(link)
        conn.is_link, conn.is_link_remote, conn.LINK_Connection = True, True, link
        link.l3_state_id = 5
        AX25Conn.link_disco(conn)
        return conn, sent, link

    def test_downlink_end_says_no_reconnect(self):
        conn, sent, link = self._disco(True)
        self.assertEqual(sent, [])
        link.send_sys_Msg_to_gui.assert_not_called()
        conn._linked_cli_state.assert_called_once_with(link, 1, prompt=True, unlink=True)    # ends the circuit

    def test_other_link_says_reconnected(self):
        conn, sent, _link = self._disco(False)
        self.assertEqual(len(sent), 1)
        self.assertIn(b'*** Reconnected to ', sent[0])


if __name__ == '__main__':
    unittest.main()
