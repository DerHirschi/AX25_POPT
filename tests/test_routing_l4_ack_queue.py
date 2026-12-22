"""
NR-F6 (R42, DEV-Testwache long run): an L4 circuit does not queue a second INFOACK with the same N(R) and choke
flag while its last one still waits unnumbered in the L2 queue of the neighbour (FIFO count as NR-F1). On a slow
link every repeat of the partner caused one more INFOACK; they piled up for minutes in front of the newer ones and
the partner's T1 ran out for frames that had long arrived. A new N(R), another choke flag or a NAK always goes out.
Spec: doc/protokolle/netrom_popt_deviations.md 3.8.
"""
import unittest

from ax25.ax25_netrom import codec
from ax25.ax25_netrom.l4 import CONNECTED
from tests.test_routing_l4_l2_window import _WindowLink
from tests.test_routing_sim import FakeSession, RoutingSimBase, pump


class TestL4AckQueue(RoutingSimBase):
    def setUp(self):
        super().setUp()
        self.advance(15)                                    # routes learnt
        for eng in (self.a, self.b, self.c):
            eng.params.update(l4_l2_queue=0)
        self.cir = self.a.l4.connect(FakeSession(), 'CCC', 'AAA-1')
        pump()
        self.advance(2)
        self.assertEqual(self.cir.state, CONNECTED)
        self.peer = self.a.db.find_peer('BBB', 0)
        self.link = _WindowLink(self.peer.conn)

    def _acks(self):
        """(N(R), choke, nak) of the INFOACKs of the circuit still waiting in the L3 queue to BBB."""
        out = []
        for pid, frame in self.link.held:
            op = frame[19]
            if pid == 0xCF and len(frame) == 20 and op & codec.OP_MASK == codec.OP_INFO_ACK:
                out.append((frame[18], bool(op & codec.FLAG_CHOKE), bool(op & codec.FLAG_NAK)))
        return out

    def _held(self):
        return self.a.counters.get('l4_ack_held', 0)

    def test_same_ack_is_held_while_the_last_one_waits(self):
        self.cir.vr = 5
        for _ in range(4):
            self.a.l4._sndack(self.cir)
        self.assertEqual(self._acks(), [(5, False, False)])
        self.assertEqual(self._held(), 3)

    def test_ack_goes_out_again_once_the_last_one_left_the_queue(self):
        self.cir.vr = 5
        self.a.l4._sndack(self.cir)
        self.link.to_window()                               # numbered by L2: no longer waiting unnumbered
        self.a.l4._sndack(self.cir)
        self.assertEqual(self._acks(), [(5, False, False)])
        self.assertEqual(len(self.peer.conn.tx_buf_unACK), 1)
        self.assertEqual(self._held(), 0)

    def test_other_frames_behind_do_not_free_it(self):
        self.cir.vr = 5
        self.a.l4._sndack(self.cir)
        for _ in range(3):                                  # other L3 traffic queued behind the ack
            self.a.l3._send_i(self.peer, b'\x00' * 20)
        self.a.l4._sndack(self.cir)
        self.assertEqual(self._acks(), [(5, False, False)])
        self.assertEqual(self._held(), 1)

    def test_new_nr_goes_out(self):
        self.cir.vr = 5
        self.a.l4._sndack(self.cir)
        self.cir.vr = 6
        self.a.l4._sndack(self.cir)
        self.assertEqual(self._acks(), [(5, False, False), (6, False, False)])

    def test_nak_goes_out(self):
        self.cir.vr = 5
        self.a.l4._sndack(self.cir)
        self.cir.rs = 1                                     # NAK pending
        self.a.l4._sndack(self.cir)
        self.assertEqual(self._acks(), [(5, False, False), (5, False, True)])

    def test_choke_change_goes_out(self):
        self.cir.vr = 5
        self.a.l4._sndack(self.cir)
        self.cir.busy = True
        self.a.l4._sndack(self.cir)
        self.a.l4._sndack(self.cir)
        self.cir.busy = False
        self.a.l4._sndack(self.cir)
        self.assertEqual(self._acks(), [(5, False, False), (5, True, False), (5, False, False)])

    def test_cleared_circuit_forgets_the_mark(self):
        self.cir.vr = 5
        self.a.l4._sndack(self.cir)
        self.assertIsNotNone(self.cir.ack_mark)
        self.cir.clear()
        self.assertIsNone(self.cir.ack_mark)

    def test_link_without_queue_sends_as_tnn(self):
        self.cir.vr = 5
        self.a.l4._sndack(self.cir)
        self.peer.conn.l3_tx_queue_len = 0                  # e.g. a link reset emptied the queue
        self.a.l4._sndack(self.cir)
        self.assertEqual(len(self._acks()), 2)
        self.assertEqual(self._held(), 0)

    def test_only_held_over_the_same_neighbour(self):
        """Review DEV-Plan-Protokoll: after a change of the route the new ack goes out on the new way."""
        self.cir.vr = 5
        self.a.l4._sndack(self.cir)
        peer, count, nr, choke = self.cir.ack_mark
        self.cir.ack_mark = (object(), count, nr, choke)    # the last ack went over another neighbour
        self.a.l4._sndack(self.cir)
        self.assertEqual(len(self._acks()), 2)
        self.assertEqual(self._held(), 0)

    def test_info_frames_are_not_held(self):
        self.cir.vr = 5
        self.a.l4._sndack(self.cir)
        self.a.l4.queue_user_data(self.cir, b'x' * 10)
        self.a.l4.fast_service()
        infos = [f for pid, f in self.link.held if len(f) > 20 and f[19] & codec.OP_MASK == codec.OP_INFO]
        self.assertEqual(len(infos), 1)


if __name__ == '__main__':
    unittest.main()
