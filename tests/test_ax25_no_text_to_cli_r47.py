"""
NETROM-104 (KOORDINATION, operation 2.127.63): a neighbour node calls the node call, the autorouting refuses it
(port mode, unknown distance) and the connection stays. Its later frames with another PID - IP (0xCC), ARP (0xCD),
segments (0x08) - went into the node CLI: the command log counted them as unknown commands and security warned of
probing (cmd_probe) against the neighbour. With routing off even NET/ROM (0xCF) and FlexNet (0xCE) went there.
Now only text (PID 0xF0) is input for the CLI; segments on a connection without routing link are put together and
a whole NET/ROM frame is decided by the autorouting like one sent in one piece.
Two-station simulation with the real AX25Conn receive path (tests/test_node_conn_matrix_ctext_hold.py).
Calls are free inventions (MD<n>xxx).
"""
import unittest

import cli  # noqa: F401  (import order: avoids circular imports)
from ax25.ax25_l3.ax25Pid8 import segment, PID_SEGMENT
from tests import test_node_conn_matrix_ctext_hold as matrix

IP_DATAGRAM = b'E\x00\x00>\x12\x34\x00\x00\x32\x01' + bytes(52)     # IPv4 header start, 62 bytes
ARP = b'\x00\x03\x00\xcc\x07\x04\x00\x01'
L3_FRAME = b'\x9a\x88\x64\x84\x84\x84\x60' + bytes(13)


class _Base(matrix.TestCtextHoldMatrix):
    """ the simulation helpers of the matrix; its test methods are not run here """

    def _inputs(self, sim, start=0):
        return [inp for _t, inp in sim.b.cli_calls[start:]]

    def _feed(self, sim, frames, wait=3):
        for pid, data in frames:
            self._send(sim, data, pid)
            self._run_for(sim, wait)


for _name in [n for n in dir(matrix.TestCtextHoldMatrix) if n.startswith('test_')]:
    setattr(_Base, _name, None)


class TestRefusedNeighbour(_Base):

    def test_refused_node_no_binary_in_cli(self):
        sim = self._sim(matrix.make_engine(), claim_result=False, caller_routing=True)
        self._feed(sim, [(0xCF, L3_FRAME)], wait=self.hold + 2)
        self._feed(sim, [(0xCC, IP_DATAGRAM), (0xCD, ARP), (PID_SEGMENT, b'\x81\xcf' + bytes(10)),
                         (0xCF, L3_FRAME), (0xCE, b'0abc')])
        self.assertEqual(sim.b.cli_calls, [])
        self.assertEqual(getattr(sim.b, 'rx_no_text_count', 0), 2)      # IP and ARP; L3 frames go to autorouting
        self.assertEqual(sim.b.l3_state_id, 5)                          # the connection stays (recheck)

    def test_routing_off_no_binary_text_still_goes(self):
        # no routing engine: NET/ROM and FlexNet are no input either; text of a person still is (counter-check)
        sim = self._sim(None)
        start = len(sim.b.cli_calls)
        self._feed(sim, [(0xCF, L3_FRAME), (0xCE, b'0abc'), (0xCC, IP_DATAGRAM), (0xF0, b'H\r')])
        self.assertEqual(self._inputs(sim, start), [b'H\r'])
        self.assertEqual(sim.b.rx_no_text_count, 3)

    def test_person_text_between_binary(self):
        sim = self._sim(matrix.make_engine())
        self._feed(sim, [(0xF0, b'MH\r')], wait=self.hold + 1)
        start = len(sim.b.cli_calls)
        self._feed(sim, [(0xCC, IP_DATAGRAM), (0xF0, b'L\r')])
        self.assertEqual(self._inputs(sim, start), [b'L\r'])


class TestSegmentedL3(_Base):

    def test_segmented_netrom_frame_goes_to_autorouting(self):
        big = b'\xff' + b'MD3NOD' + bytes(400)          # more than 256 bytes: sent as PID 0x08 segments
        parts = segment(0xCF, big)
        self.assertGreater(len(parts), 1)
        sim = self._sim(matrix.make_engine(), claim_result=False, caller_routing=True)
        self._feed(sim, parts, wait=1)
        self._run_for(sim, self.hold + 1)
        self.assertEqual(sim.b.claims, [0xCF])          # decided once, as one frame
        self.assertEqual(sim.b.cli_calls, [])

    def test_counter_check_claimed_link_unchanged(self):
        sim = self._sim(matrix.make_engine(), claim_result='claimed', caller_routing=True)
        self._feed(sim, [(0xCF, L3_FRAME), (0xCC, IP_DATAGRAM)])
        self.assertEqual(sim.b.claims, [0xCF])
        self.assertEqual(sim.b.cli_calls, [])
        self.assertFalse(getattr(sim.b, 'rx_no_text_count', 0))     # on a link IP goes to routing, no drop


if __name__ == '__main__':
    unittest.main()
