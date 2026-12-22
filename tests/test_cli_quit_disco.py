import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""
QUIT of the CLI ends the link through request_conn_disco (DEV-AX25, FILETRANSFER>CLI-3): conn_disco gives COMP
up, sends text COMP holds back, then //COMP 0 / #HUF:NO#, then DISC. Before, _cron_s_quit went to S4 itself as
soon as is_tx_buff_empty, which does not count the held text (it was lost).
"""
import unittest
from unittest import mock

from cli.cli_main.cliMain import quit_connection


class _Old:
    """ a connection without request_conn_disco (old way stays) """
    def __init__(self, empty=True, state=5):
        self.is_tx_buff_empty = empty
        self.l3_state_id = state
        self.change_l3_state = mock.Mock()


class TestQuitConnection(unittest.TestCase):
    def test_goes_through_request_conn_disco(self):
        conn = mock.Mock(spec=['request_conn_disco', 'is_tx_buff_empty', 'l3_state_id', 'change_l3_state'])
        conn.is_tx_buff_empty = True
        conn.l3_state_id = 5
        quit_connection(conn)
        conn.request_conn_disco.assert_called_once_with('quit')
        conn.change_l3_state.assert_not_called()

    def test_held_text_is_not_skipped(self):
        """ is_tx_buff_empty says 'empty' while COMP holds text back: still no own S4 change """
        conn = mock.Mock(spec=['request_conn_disco', 'is_tx_buff_empty', 'l3_state_id', 'change_l3_state'])
        conn.is_tx_buff_empty = True
        conn.l3_state_id = 5
        for _ in range(3):      # every cron tick
            quit_connection(conn)
        conn.change_l3_state.assert_not_called()
        self.assertEqual(conn.request_conn_disco.call_count, 3)     # once-guard: _conn_disco_now (_await_disco)

    def test_old_way_without_request(self):
        c = _Old()
        quit_connection(c)
        c.change_l3_state.assert_called_once_with(4)
        c = _Old(empty=False)
        quit_connection(c)
        c.change_l3_state.assert_not_called()
        for state in (0, 1, 4):
            c = _Old(state=state)
            quit_connection(c)
            c.change_l3_state.assert_not_called()

    def test_both_cli_quit_ways(self):
        from cli.cli_frontends.cliConv import ConverseCLI
        from cli.cli_main.cliMain import DefaultCLI
        for cls in (DefaultCLI, ConverseCLI):
            obj = cls.__new__(cls)
            obj._connection = mock.Mock(spec=['request_conn_disco', 'change_l3_state'])
            cls._cron_s_quit(obj)
            obj._connection.request_conn_disco.assert_called_once_with('quit')
            obj._connection.change_l3_state.assert_not_called()


class TestRealConnDisco(unittest.TestCase):
    """ the once-guard the cron relies on (ax25Connection._conn_disco_now) """
    def test_guard(self):
        from ax25.ax25_l3.ax25Connection import AX25Conn
        for state, await_disco, called in ((5, False, True), (5, True, False), (4, False, False), (0, False, False)):
            obj = AX25Conn.__new__(AX25Conn)
            obj.__dict__['_await_disco'] = await_disco
            with mock.patch.object(AX25Conn, 'l3_state_id', new_callable=mock.PropertyMock, return_value=state,
                                   create=True), \
                    mock.patch.object(AX25Conn, 'conn_disco') as disco, \
                    mock.patch.object(AX25Conn, 'uid', new_callable=mock.PropertyMock, return_value='x',
                                      create=True):
                obj._conn_disco_now('quit')
            self.assertEqual(disco.called, called, (state, await_disco))


if __name__ == '__main__':
    unittest.main()
