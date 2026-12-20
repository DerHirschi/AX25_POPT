"""
Port group robustness (review R17b): get_dualPort_txPort reads the group state once, a member closing in
another thread can not make it fail; an error in the hand back does not stop the port loop. Ports are
built without __init__ (no core).
"""
import cli  # noqa: F401  (import order: avoids circular imports)
import unittest
from unittest import mock

from ax25.ax25_ports.ax25Port import AX25Port


def make_port(port_id, running=True):
    port = AX25Port.__new__(AX25Port)
    port.port_id = port_id
    port.port_group = None
    port.portGroup_ports = {}
    port.dualPort_primaryPort = None
    port.connections = {}
    port._group_port_running = lambda: running
    return port


class TestTxPortWhileTheGroupEnds(unittest.TestCase):
    def test_group_dissolved_during_choose_tx(self):
        prim, sec = make_port(1), make_port(2)
        group = mock.Mock()
        for p in (prim, sec):
            p.port_group, p.portGroup_ports, p.dualPort_primaryPort = group, {1: prim, 2: sec}, prim

        def choose_tx(call, busy=False):
            for p in (prim, sec):                       # _group_member_lost of another thread
                p.port_group, p.portGroup_ports, p.dualPort_primaryPort = None, {}, None
            return 2, 'last_rx'
        group.choose_tx.side_effect = choose_tx
        self.assertIs(sec.get_dualPort_txPort('MD2BBB'), sec)

    def test_group_dissolved_right_after_the_check(self):
        prim, sec = make_port(1), make_port(2)
        for p in (prim, sec):
            p.port_group = mock.Mock(**{'choose_tx.return_value': (2, 'last_rx')})
            p.portGroup_ports, p.dualPort_primaryPort = {1: prim, 2: sec}, prim

        def check():                                    # check passes, then the group ends (other thread)
            sec.port_group, sec.portGroup_ports, sec.dualPort_primaryPort = None, {}, None
            return True
        sec.check_dualPort = check
        self.assertIs(sec.get_dualPort_txPort('MD2BBB'), sec)

    def test_without_group_the_port_itself(self):
        port = make_port(1)
        self.assertIs(port.get_dualPort_txPort('MD2BBB'), port)


class TestHandBackError(unittest.TestCase):
    def test_port_tasks_go_on(self):
        port = make_port(2)
        port._group_rx_queue = None
        port.port_group = mock.Mock()
        port._group_hand_back = mock.Mock(side_effect=RuntimeError('boom'))
        port._task_connections = mock.Mock()
        port._digi_task = mock.Mock()
        port.multi_ch_tnc = mock.Mock()
        with self.assertLogs('PoPT', level='ERROR'):
            port._task_Port()
        port._task_connections.assert_called_once_with()
        port.multi_ch_tnc.multi_ch_slave_tasks.assert_called_once_with()


if __name__ == '__main__':
    unittest.main()
