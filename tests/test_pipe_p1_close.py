"""Pipe P1 small fixes: close_pipe closes every resource (M4), a pipe of the same identity is closed before
it is replaced (M5), a port reinit starts the pipes once (M13), _pipe_rx after the error disconnect (M11)."""
import socket
import unittest
from unittest import mock

import cli  # noqa: F401  (import order: avoids circular imports)
from ax25.ax25_util import ax25UI_Pipe as up
from ax25.ax25_ports.ax25Port import AX25Port
from ax25.ax25_l3.ax25Connection import AX25Conn
from core.port_manager import PortManager
from core.pipe_manager import PipeManager


def _free_port() -> int:
    """ A free loopback port from the OS: suites run in parallel on the test host, a fixed port collides """
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.bind(('127.0.0.1', 0))
    port = s.getsockname()[1]
    s.close()
    return port


class _Sec:
    def notice(self, *a, **k):
        return 0

    def register_service(self, *a, **k):
        pass


def _cfg(port, dest='MD2XYZ'):
    cfg = up.getNew_pipe_cfg()
    cfg.update(pipe_parm_own_call='MD1ABC', pipe_parm_address_str=dest, pipe_parm_port=1,
               pipe_parm_Proto=False, pipe_parm_permanent=True, pipe_parm_backend='tcp-server',
               pipe_be_address=('127.0.0.1', port))
    return cfg


def _can_bind(port) -> bool:
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        s.bind(('127.0.0.1', port))
        return True
    except OSError:
        return False
    finally:
        s.close()


class _SecMixin(unittest.TestCase):
    def setUp(self):
        self.port = _free_port()
        p = mock.patch.object(up, 'get_security', return_value=_Sec())
        p.start()
        self.addCleanup(p.stop)


class TestCloseQuiet(unittest.TestCase):

    def test_none_and_errors_never_raise(self):
        up._close_quiet(None, shut=True)
        bad = mock.Mock()
        bad.close.side_effect = OSError('gone')
        up._close_quiet(bad, shut=True)
        bad.close.assert_called_once()

    def test_serial_like_device_is_closed(self):
        dev = mock.Mock(spec=['close', 'read', 'write', 'settimeout'])
        up._close_quiet(dev, shut=True)            # no shutdown on a serial device
        dev.close.assert_called_once()

    def test_unconnected_socket_closed_despite_shutdown_error(self):
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        up._close_quiet(s, shut=True)               # shutdown -> ENOTCONN, close anyway
        self.assertEqual(s.fileno(), -1)


class TestClosePipe(_SecMixin):

    def test_server_without_client_frees_the_port(self):
        pipe = up.AX25Pipe(pipe_cfg=_cfg(self.port))
        self.assertFalse(_can_bind(self.port))
        pipe.close_pipe()                           # no client: _tcp_connection is None
        self.assertTrue(_can_bind(self.port))

    def test_serial_device_closed(self):
        pipe = up.AX25Pipe(pipe_cfg=_cfg(self.port))
        sock = pipe._device
        serial_dev = mock.Mock(spec=['close', 'read', 'write', 'settimeout'])
        pipe._device = serial_dev
        pipe.close_pipe()
        serial_dev.close.assert_called_once()
        sock.close()


class _FakePort:
    port_id = 1
    _close_same_pipes = AX25Port._close_same_pipes
    add_pipe = AX25Port.add_pipe

    def __init__(self):
        self.pipes = {}


class TestAddPipeReplaces(_SecMixin):

    def test_same_pipe_twice_closes_the_first(self):
        port = _FakePort()
        first = port.add_pipe(pipe_cfg=_cfg(self.port))
        self.assertIsNotNone(first)
        second = port.add_pipe(pipe_cfg=_cfg(self.port))     # GUI "OK" again / reinit: used to fail with EADDRINUSE
        self.assertIsNotNone(second)
        self.assertIsNot(first, second)
        self.assertEqual(list(port.pipes.values()), [second])
        self.assertFalse(first._is_running)
        second.close_pipe()
        self.assertTrue(_can_bind(self.port))

    def test_other_destination_untouched(self):
        port = _FakePort()
        first = port.add_pipe(pipe_cfg=_cfg(self.port))
        other = port.add_pipe(pipe_cfg=_cfg(_free_port(), dest='MD3XYZ'))
        self.assertIsNotNone(other)
        self.assertTrue(first._is_running)
        self.assertEqual(len(port.pipes), 2)
        first.close_pipe()
        other.close_pipe()

    def test_connection_pipe_is_not_replaced(self):
        port = _FakePort()
        conn_pipe = mock.Mock()
        conn_pipe.get_cfg_fm_pipe.return_value = _cfg(self.port)
        conn_pipe.get_pipe_connection.return_value = object()
        port.pipes['conn'] = conn_pipe
        port._close_same_pipes(_cfg(self.port))
        conn_pipe.close_pipe.assert_not_called()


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
