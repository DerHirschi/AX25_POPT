"""
TW-243 (DEV-Testwache, blind): an L4 circuit that receives a choke.

NET/ROM L4: the choke flag in an INFO or INFOACK says "I take no more INFO now". The sender stops sending new
INFO on that circuit, frames the far end has not acknowledged go out again later (they may have been dropped),
and its retry timer does not end the circuit while the far end is busy. A frame without the choke flag lifts it;
if none comes, the sender tries again after a busy delay (TNN BSYDEL, 180 s). Spec: foreign_protocols_netrom.md 2
("choke (busy)" supported).

Chain MD1NDA - MD2NDB - MD3NDC, the circuit MD1NDA -> MD3NDC. The far end is a real PoPT node; the choke flag
is set on its frames on the wire, so it keeps taking data itself.
"""
import unittest

from ax25.ax25_netrom import codec
from tests.tw243_nr_sim import NetSim, chunks, with_flags

BSYDEL_MAX = 240            # s, BSYDEL (180 s) plus slack


class TestChokeReceived(NetSim):
    def setUp(self):
        super().setUp()
        self.session, self.cir = self.connect(self.a, self.c)
        self.assertEqual(self.session.state, 'connected')
        self.remote = self.c.sessions[-1]
        self.choking = True
        self.tap('MD2NDB', 'MD1NDA', self._choke)
        self.data = chunks(30)
        self.a.l4.queue_user_data(self.cir, self.data)
        self.advance(5)                     # first window out, choked acknowledgements back

    def _choke(self, payload, fr):
        if self.choking and fr['op'] in (codec.OP_INFO, codec.OP_INFO_ACK):
            return [with_flags(payload, choke=True)]
        return [payload]

    def _unchoke(self):
        """the far end lifts the choke: one INFOACK without the flag, N(R) = what it has taken"""
        self.choking = False
        self.tap('MD2NDB', 'MD1NDA', None)
        far = self.far_circuit(self.c)
        self.inject('MD1NDA', 'MD2NDB',
                    self.frame_to(self.c, self.a, self.cir.index, self.cir.my_id, 0, far.vr, codec.OP_INFO_ACK))

    def test_sending_stops(self):
        self.log.clear()
        self.advance(100)                   # well below BSYDEL
        self.assertEqual(self.infos(src='MD1NDA'), [], 'INFO sent to a choked partner')

    def test_no_failure_while_choked(self):
        self.advance(170)
        self.assertEqual(self.session.state, 'connected')
        self.assertIn(self.cir, self.a.l4.active())

    def test_resume_after_unchoke(self):
        self.advance(20)
        self.log.clear()
        self._unchoke()
        self.advance(30)
        self.assertTrue(self.infos(src='MD1NDA'), 'no INFO after the choke was lifted')
        self.assertEqual(bytes(self.remote.rx), self.data, 'all data, once, in order')
        self.assertEqual(self.session.state, 'connected')

    def test_resume_after_busy_delay(self):
        """no frame lifts the choke: the sender tries again after the busy delay, not never, not at once"""
        self.log.clear()
        start = self.a._sim_t

        def watch(payload, fr):
            if fr['op'] == codec.OP_INFO and self.choking:
                self.choking = False        # the far end takes data again from this try on
                self.tried_at = self.a._sim_t
            return [payload]
        self.tried_at = None
        self.tap('MD1NDA', 'MD2NDB', watch)
        hit = self.advance(BSYDEL_MAX, each=lambda _sec: self.tried_at is not None)
        if hit is not None:
            hit = (self.tried_at - start) // 100
        self.assertIsNotNone(hit, f'no INFO within {BSYDEL_MAX} s of a choke')
        self.assertGreaterEqual(hit, 100, 'tried again long before the busy delay')
        self.choking = False
        self.tap('MD2NDB', 'MD1NDA', None)
        self.advance(120)
        self.assertEqual(bytes(self.remote.rx), self.data)
        self.assertEqual(self.session.state, 'connected')

    def test_unacked_frames_go_out_again(self):
        """what the choked ack did not cover is sent again after the choke (vs back to the oldest open)"""
        far = self.far_circuit(self.c)
        self.advance(20)
        self.log.clear()
        self._unchoke()
        self.advance(1)
        seqs = [fr['b2'] for fr in self.infos(src='MD1NDA')]
        self.assertTrue(seqs)
        self.assertLessEqual(seqs[0], far.vr, 'first INFO after the choke skips frames never acknowledged')


if __name__ == '__main__':
    unittest.main()
