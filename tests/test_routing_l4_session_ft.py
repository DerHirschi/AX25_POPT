"""
FT-F2 over NET/ROM L4 (R42, DEV-FileTransfer): read properties of NetRomL4Session for the file transfer.

l4_unacked: frames of the circuit not yet acknowledged by the partner's L4 (get_unACK_buff_len stays 0).
rx_frame_count: frames heard on the L2 link under the circuit (AX25Conn.rx_frame_count), only rising.
"""
import unittest
from types import SimpleNamespace
from unittest import mock

from ax25.ax25_netrom.l4 import CONNECTED
from ax25.ax25_netrom.l4_session import NetRomL4Session
from tests.test_routing_sim import RoutingSimBase, pump


def _session(circuit):
    s = object.__new__(NetRomL4Session)       # only the properties: no CLI, PRP, user DB
    s.circuit = circuit
    return s


def _peer(count=0):
    return SimpleNamespace(conn=SimpleNamespace(rx_frame_count=count))


class TestProperties(unittest.TestCase):
    def test_without_circuit(self):
        s = _session(None)
        self.assertEqual((s.l4_unacked, s.rx_frame_count, s.get_unACK_buff_len), (0, 0, 0))

    def test_l4_unacked(self):
        s = _session(SimpleNamespace(unacked=3))
        self.assertEqual(s.l4_unacked, 3)
        self.assertEqual(s.get_unACK_buff_len, 0)           # nACK display / LocalConverse unchanged
        for bad in (None, 'x', -2):
            s.circuit.unacked = bad
            self.assertEqual(s.l4_unacked, 0)

    def test_rx_frame_count_follows_the_link(self):
        peer = _peer(40)
        s = _session(SimpleNamespace(last_peer=peer, rx_peer=None))
        self.assertEqual(s.rx_frame_count, 0)               # starts at the link's current value
        peer.conn.rx_frame_count = 45
        self.assertEqual(s.rx_frame_count, 5)

    def test_rx_frame_count_only_rises_on_a_new_way(self):
        old, new = _peer(100), _peer(7)
        s = _session(SimpleNamespace(last_peer=old, rx_peer=None))
        s.rx_frame_count
        old.conn.rx_frame_count = 103
        self.assertEqual(s.rx_frame_count, 3)
        s.circuit.last_peer = new                           # other way: its counter is lower
        self.assertEqual(s.rx_frame_count, 3)
        new.conn.rx_frame_count = 9
        self.assertEqual(s.rx_frame_count, 5)
        new.conn = SimpleNamespace(rx_frame_count=0)        # reconnect: new connection object
        self.assertEqual(s.rx_frame_count, 5)
        new.conn.rx_frame_count = 1
        self.assertEqual(s.rx_frame_count, 6)

    def test_rx_frame_count_without_link_or_counter(self):
        s = _session(SimpleNamespace(last_peer=None, rx_peer=SimpleNamespace(conn=None)))
        self.assertEqual(s.rx_frame_count, 0)
        s.circuit.rx_peer = SimpleNamespace(conn=SimpleNamespace())
        self.assertEqual(s.rx_frame_count, 0)
        s.circuit.rx_peer.conn.rx_frame_count = 'x'
        self.assertEqual(s.rx_frame_count, 0)


class TestReceiverSide(RoutingSimBase):
    def test_a_receiving_circuit_knows_its_neighbour(self):
        """The called side sends no INFO (no last_peer): rx_peer, the neighbour its frames come from."""
        self.advance(15)
        cir = self.a.l4.connect(mock.Mock(), 'CCC', 'AAA-1')
        pump()
        self.advance(2)
        self.assertEqual(cir.state, CONNECTED)
        remote = self.c.l4.active()[0]
        self.assertIsNone(remote.last_peer)
        self.assertIs(remote.rx_peer, self.c.db.find_peer('BBB', 0))
        self.a.l4.queue_user_data(cir, b'hello\r')
        self.advance(3)
        self.assertIs(remote.rx_peer, self.c.db.find_peer('BBB', 0))


if __name__ == '__main__':
    unittest.main()
