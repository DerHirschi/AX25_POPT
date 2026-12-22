"""
Finding R17b: the line '*** connected to <CALL>' switches the remote call of a connection (user DB
entry, CLI, SYS auto login). Only an outgoing connection that we built ourselves may follow it - that
is how a node reports the next hop. On an incoming connection the remote station writes the line, so
the call, and with it the rights, stay those of the L2 call.
Calls are free inventions (MD<n>xxx).
"""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import time
import unittest
from types import SimpleNamespace
from unittest import mock

from ax25.ax25_l3 import ax25Connection
from ax25.ax25_l3.ax25Connection import AX25Conn
from ax25.ax25_l3.fwd_connect import fwd_state
from cli.cli_main.BaycomLogin import BaycomLogin

ATTACKER = 'MD3EVL'
VICTIM = 'MD1SYS'
PASSWORD = 'abcdefghijklmnopqrstuvwxyz0123456789'


def make_conn(incoming: bool, to_call=ATTACKER):
    """ The parts of AX25Conn that _set_dest_call_fm_data_inp touches; the rest is not needed. """
    conn = AX25Conn.__new__(AX25Conn)
    conn._incoming_conn = incoming
    conn.to_call_str = to_call
    conn._to_call_alias = ''
    conn.my_call_str = 'MD1NOD'
    conn.uid = f'{to_call}:MD1NOD'
    conn.ch_index = 1
    conn.port_id = 0
    conn.rx_buf_last_data = bytearray()
    conn.rx_buf_rawData = bytearray()
    conn.tx_byte_count = conn.rx_byte_count = 0
    conn._popt_handler = SimpleNamespace(get_gui=lambda: None)
    conn._set_user_db_ent = mock.Mock()
    conn._reinit_cli = mock.Mock()
    return conn


class TestConnectedToLine(unittest.TestCase):
    def setUp(self):
        patcher = mock.patch.object(ax25Connection, 'LOG_BOOK')
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_incoming_connection_ignores_the_line(self):
        conn = make_conn(incoming=True)
        for line in (f'*** connected to {VICTIM}\r', f'*** reconnected to SYS:{VICTIM}\r'):
            self.assertFalse(conn._set_dest_call_fm_data_inp(line.encode()))
        self.assertEqual(conn.to_call_str, ATTACKER)                 # rights stay those of the L2 call
        conn._set_user_db_ent.assert_not_called()
        conn._reinit_cli.assert_not_called()                         # no new CLI, no SYS auto login

    def test_outgoing_connection_follows_the_node(self):
        conn = make_conn(incoming=False, to_call='MD1NOX')           # we connected to a node ...
        fwd_state(conn).note_tx(b'C MD2BBB\r', time.time())         # ... typed C (KOORDINATION>AX25-34)
        self.assertTrue(conn._set_dest_call_fm_data_inp(b'*** connected to DIGI:MD2BBB\r'))
        self.assertEqual((conn.to_call_str, conn._to_call_alias), ('MD2BBB', 'DIGI'))   # ... and on
        conn._set_user_db_ent.assert_called_once()
        conn._reinit_cli.assert_called_once()


class TestWhyItMatters(unittest.TestCase):
    def test_auto_login_answers_a_challenge_with_password_characters(self):
        # the SYS auto login answers the challenge of the station the call names - so that call must
        # never come from the remote side
        login = BaycomLogin(sys_pw_parm=[1, 0, 'SYS'], sys_pw=PASSWORD)     # one attempt, no fill
        login.attempts = 1
        answer = login.step('MD1SYS> 1 2 3 4 5\r')
        self.assertIn('abcde', answer)


if __name__ == '__main__':
    unittest.main()
