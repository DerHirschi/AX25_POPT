"""
B-0430 (DEV-TestBBS, allowlist test R39): one disconnect gave the log book line '*** Disconnected fm ...' twice.
connection_manager.end_connection writes it and is called only by AX25Conn.conn_cleanup, which ran twice
(state 0 cleanup in the state table and the port cron in the same round). conn_cleanup now does its work once:
log book line, link/BBS end, L3 link event and PRP close happen once. A call that waits (control frames or QSO
lines not out yet) does not count.
"""
import unittest
from unittest import mock

import cli  # noqa: F401  (import order: avoids circular imports)
from ax25.ax25_l3.ax25Connection import AX25Conn


def _conn():
    conn = mock.Mock(tx_buf_ctl=[], _prp_remote=None)
    conn.rx_tx_buf_guiData.is_empty = True
    return conn


class TestConnCleanupOnce(unittest.TestCase):
    def test_second_call_does_nothing(self):
        conn = _conn()
        AX25Conn.conn_cleanup(conn)
        AX25Conn.conn_cleanup(conn)
        conn._popt_handler.connection_manager.end_connection.assert_called_once_with(conn)
        conn.own_port.del_connections.assert_called_once_with(conn=conn)
        conn._l3_link_event.assert_called_once_with(up=False)
        conn._link_cleanup.assert_called_once_with()

    def test_waiting_call_does_not_count(self):
        conn = _conn()
        conn.tx_buf_ctl = ['DISC']                  # still to send: waits
        AX25Conn.conn_cleanup(conn)
        conn._popt_handler.connection_manager.end_connection.assert_not_called()
        conn.tx_buf_ctl = []
        AX25Conn.conn_cleanup(conn)
        conn._popt_handler.connection_manager.end_connection.assert_called_once_with(conn)


if __name__ == '__main__':
    unittest.main()
