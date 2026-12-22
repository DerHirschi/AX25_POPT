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


class TestCircuitTakenOver(unittest.TestCase):
    """Review DEV-Security: between the circuit's detach and on_netrom_disconnect a new circuit may take the
    slot; the old session must not read its values."""

    def test_foreign_circuit_reads_nothing_new(self):
        peer = _peer(10)
        cir = SimpleNamespace(unacked=2, last_peer=peer, rx_peer=None)
        s = _session(cir)
        cir.session = s
        s.rx_frame_count
        peer.conn.rx_frame_count = 14
        self.assertEqual((s.l4_unacked, s.rx_frame_count), (2, 4))
        cir.session = None                                  # detached: the slot is free
        peer.conn.rx_frame_count = 50
        self.assertEqual((s.l4_unacked, s.rx_frame_count), (0, 4))
        cir.session = object()                              # a new circuit's session took it
        cir.unacked = 7
        self.assertEqual((s.l4_unacked, s.rx_frame_count), (0, 4))


class TestInterlinksCapped(unittest.TestCase):
    """Review DEV-Cleanup: the interlink pairs of the remote monitor are capped."""

    def test_oldest_go_first(self):
        from ax25.ax25_netrom.l4_session import INTERLINKS_MAX
        s = object.__new__(NetRomL4Session)
        s._interlinks = {}
        s._prp_remote = mock.Mock()
        patcher = mock.patch.object(NetRomL4Session, '_has_prp', new_callable=mock.PropertyMock, return_value=True)
        patcher.start()
        self.addCleanup(patcher.stop)
        for i in range(INTERLINKS_MAX):
            s.remote_monitor_update_tx(dict(from_call_str=f'MD1A{i}', to_call_str='MD2BBB', pid_hex='0xcf'))
        self.assertEqual(len(s._interlinks), INTERLINKS_MAX)
        self.assertNotIn(('MD1A0', 'MD2BBB'), s._interlinks)
        self.assertIn(('MD2BBB', f'MD1A{INTERLINKS_MAX - 1}'), s._interlinks)
        s.remote_monitor_update_tx(dict(from_call_str=f'MD1A{INTERLINKS_MAX - 1}', to_call_str='MD2BBB',
                                        pid_hex='0xf0'))
        s._prp_remote.remote_monitor_update.assert_not_called()     # still hidden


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
