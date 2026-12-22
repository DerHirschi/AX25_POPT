"""
PRIO 34 (CORE>AX25-9/10): port.request_disco(conn, hard) - the shutdown/reinit step disconnects in the port
loop, not from its own thread. soft = conn_disco() once, hard = DISC without waiting and no wait for the QSO
window buffer in conn_cleanup. Ports and connections without __init__ (no core).
"""
import cli  # noqa: F401  (import order: avoids circular imports)
import unittest
from collections import deque
from unittest import mock

from ax25.ax25_l3.ax25Connection import AX25Conn
from ax25.ax25_ports.ax25Port import AX25Port
from classes.CLbuffers import ListBuffer


class FakeConn:
    def __init__(self, uid='MD2BBB:MD1AAA', state=5):
        self.uid = uid
        self.l3_state_id = state
        self._await_disco = False
        self.cleanup_force = False
        self.tx_buf_ctl = []
        self.calls = []

    def conn_disco(self):
        self.calls.append('disco')
        if self.l3_state_id in (2, 4) or self._await_disco:
            self.l3_state_id = 1
            self.tx_buf_ctl = ['DISC']
        else:
            self.l3_state_id = 4

    def conn_cleanup(self):
        self.calls.append('cleanup')


def make_port(running=True):
    port = AX25Port.__new__(AX25Port)
    port.port_id = 1
    port.connections = {}
    port._disco_requests = deque()
    port._loop_is_running = running
    return port


class TestRequestDisco(unittest.TestCase):
    def test_queued_until_the_port_loop(self):
        port, conn = make_port(), FakeConn()
        port.connections[conn.uid] = conn
        port.request_disco(conn)
        self.assertEqual(conn.calls, [])                      # not from the caller's thread
        port._disco_drain()
        self.assertEqual((conn.calls, conn.l3_state_id), (['disco'], 4))

    def test_soft_twice_stays_soft(self):
        port, conn = make_port(), FakeConn()
        port.connections[conn.uid] = conn
        port.request_disco(conn)
        port.request_disco(conn)
        port._disco_drain()
        self.assertEqual((conn.calls, conn.l3_state_id), (['disco'], 4))   # no hard DISC by accident

    def test_incoming_link_under_reversed_uid(self):
        """ CORE>AX25-37: the port keeps an incoming link under the reversed uid; soft and hard must find it """
        for hard, calls in ((False, ['disco']), (True, ['disco', 'disco'])):
            with self.subTest(hard=hard):
                port, conn = make_port(), FakeConn(uid='MD1AAA:MD2BBB')
                port.connections['MD2BBB:MD1AAA'] = conn
                port.request_disco(conn, hard=hard)
                port._disco_drain()
                self.assertEqual(conn.calls, calls)

    def test_other_object_same_uid_untouched(self):
        port, conn, gone = make_port(), FakeConn(), FakeConn()
        port.connections[conn.uid] = conn
        port.request_disco(gone)                        # an old link object with the same uid: not ours any more
        port._disco_drain()
        self.assertEqual((conn.calls, gone.calls), ([], []))

    def test_hard_from_connected(self):
        port, conn = make_port(), FakeConn()
        port.connections[conn.uid] = conn
        port.request_disco(conn, hard=True)
        port._disco_drain()
        self.assertEqual((conn.calls, conn.l3_state_id, conn.cleanup_force), (['disco', 'disco'], 1, True))
        self.assertEqual(conn.tx_buf_ctl, ['DISC'])           # the loop still sends it

    def test_hard_after_soft(self):
        port, conn = make_port(), FakeConn()
        port.connections[conn.uid] = conn
        port.request_disco(conn)
        port._disco_drain()
        port.request_disco(conn, hard=True)
        port._disco_drain()
        self.assertEqual((conn.calls, conn.l3_state_id), (['disco', 'disco'], 1))

    def test_without_port_loop_done_at_once_and_removed(self):
        port, conn = make_port(running=False), FakeConn()
        port.connections[conn.uid] = conn
        port.request_disco(conn, hard=True)
        self.assertEqual(conn.calls, ['disco', 'disco', 'cleanup'])
        self.assertEqual(conn.tx_buf_ctl, [])

    def test_loop_ends_while_queuing(self):
        port, conn = make_port(), FakeConn()
        port.connections[conn.uid] = conn

        class EndingQueue(deque):
            def append(self, item):
                super().append(item)
                port._loop_is_running = False           # port loop stops right now (other thread)
        port._disco_requests = EndingQueue()
        port.request_disco(conn, hard=True)
        self.assertEqual(conn.calls, ['disco', 'disco', 'cleanup'])
        self.assertFalse(port._disco_requests)

    def test_loop_end_drains_the_rest(self):
        port, conn = make_port(), FakeConn()
        port.connections[conn.uid] = conn
        port.request_disco(conn)                        # queued, loop still running
        port._loop_is_running = False
        port._port_loop()                               # loop body not entered, end of loop drains
        self.assertEqual(conn.calls, ['disco'])

    def test_gone_link_and_errors(self):
        port, conn = make_port(), FakeConn()
        port.request_disco(conn, hard=True)                   # not (any more) on this port
        bad = FakeConn('MD3CCC:MD1AAA')
        bad.conn_disco = mock.Mock(side_effect=RuntimeError('boom'))
        port.connections[bad.uid] = bad
        port.request_disco(bad)
        with self.assertLogs('PoPT', level='ERROR'):
            port._disco_drain()
        self.assertEqual(conn.calls, [])
        self.assertFalse(port._disco_requests)

    def test_port_task_drains(self):
        port, conn = make_port(), FakeConn()
        port.connections[conn.uid] = conn
        port._group_rx_queue = None
        port.port_group = None
        port._task_connections = port._digi_task = lambda: None
        port.multi_ch_tnc = mock.Mock()
        port.request_disco(conn)
        port._task_Port()
        self.assertEqual(conn.calls, ['disco'])


class TestCleanupForce(unittest.TestCase):
    def conn(self, force):
        c = AX25Conn.__new__(AX25Conn)
        c.cli = mock.Mock()
        c.tx_buf_ctl = []
        c.rx_tx_buf_guiData = ListBuffer()
        c.rx_tx_buf_guiData.buffer_write(('RX', b'last line'))
        c.cleanup_force = force
        c._link_cleanup = c._bbsFwd_disc = mock.Mock()
        c._l3_link_event = mock.Mock()
        c.own_port = mock.Mock()
        c._popt_handler = mock.Mock()
        return c

    def test_waits_for_the_gui_normally(self):
        c = self.conn(False)
        c.conn_cleanup()
        c.own_port.del_connections.assert_not_called()

    def test_hard_disconnect_does_not_wait(self):
        c = self.conn(True)
        c.conn_cleanup()
        c.own_port.del_connections.assert_called_once_with(conn=c)


if __name__ == '__main__':
    unittest.main()
