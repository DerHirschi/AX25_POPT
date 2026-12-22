"""Pipe P1 small fixes: a port reinit starts the pipes once (M13), _pipe_rx after the error disconnect (M11),
closing the pipes of a port goes on after one fails. The tests of the old AX25Pipe class (close every resource M4,
replace a pipe of the same identity M5) went with the class (SECURITY Härte R40 MUSS-3)."""
import unittest
from unittest import mock

import cli  # noqa: F401  (import order: avoids circular imports)
from ax25.ax25_l3.ax25Connection import AX25Conn
from core.port_manager import PortManager
from core.pipe_manager import PipeManager


class TestPipeRxAfterDisco(unittest.TestCase):

    def test_no_attribute_error(self):
        conn = mock.Mock()
        pipe = mock.Mock()
        pipe.is_error.return_value = True
        pipe.get_tx_data.return_value = b''
        conn.pipe = pipe

        def disco():
            conn.pipe = None                        # like _del_pipe()
        conn.conn_disco.side_effect = disco
        self.assertTrue(AX25Conn._pipe_rx(conn, b'abc'))
        conn.conn_disco.assert_called_once()
        pipe.handle_rx_rawdata.assert_not_called()


class TestReinitOnce(unittest.TestCase):

    def test_start_reinit_does_not_init_pipes_again(self):
        pm = mock.Mock()
        pm.ax25_ports = {1: mock.Mock()}
        PortManager._start_reinit_port(pm, 1)
        pm._popt_handler.pipe_manager.pipeTool_init_by_port.assert_not_called()
        pm._popt_handler.pipe_manager.init_port.assert_not_called()
        pm.ax25_ports[1].set_block_incoming_conn.assert_called_once_with(0)


class TestClosePipesByPort(unittest.TestCase):

    def test_one_failing_pipe_does_not_stop_the_others(self):
        bad, good = mock.Mock(), mock.Mock()
        bad.close_pipe.side_effect = RuntimeError('boom')
        port = mock.Mock()
        port.pipes = {'a': bad, 'b': good}
        handler = mock.Mock()
        handler.get_port_by_index.return_value = port
        self.assertTrue(PipeManager(handler).close_pipes_by_port(1))
        good.close_pipe.assert_called_once_with(disco_ax25=True)


if __name__ == '__main__':
    unittest.main()
