"""
TW-243 (DEV-Testwache, blind): an L4 circuit that receives a NAK.

NET/ROM L4: a NAK (INFOACK or INFO with the NAK flag) acknowledges all frames before N(R) and asks for the frame
N(R) again; the sender repeats that frame at once (not on its retry timer) and does not repeat frames the NAK
acknowledged. A NAK with nothing open asks for nothing. Spec: foreign_protocols_netrom.md 2.

Chain MD1NDA - MD2NDB - MD3NDC, circuit MD1NDA -> MD3NDC; the acknowledgements of the far end are kept from the
sender, the NAK is made by hand.
"""
import unittest

from ax25.ax25_netrom import codec
from tests.tw243_nr_sim import NetSim, chunks

OPEN = 5


class TestNakReceived(NetSim):
    def setUp(self):
        super().setUp()
        self.session, self.cir = self.connect(self.a, self.c)
        self.assertEqual(self.session.state, 'connected')
        self.remote = self.c.sessions[-1]
        self.far = self.far_circuit(self.c)
        self.tap('MD2NDB', 'MD1NDA', lambda p, fr: [] if fr['op'] in (codec.OP_INFO_ACK, codec.OP_INFO) else [p])
        self.data = chunks(OPEN)
        self.a.l4.queue_user_data(self.cir, self.data)
        self.advance(2)
        self.assertEqual(sorted({fr['b2'] for fr in self.infos(src='MD1NDA')}), list(range(OPEN)))
        self.log.clear()

    def nak(self, nr, op=codec.OP_INFO_ACK, info=b''):
        opcode = codec.encode_opcode(op, nak=True)
        self.inject('MD1NDA', 'MD2NDB',
                    self.frame_to(self.c, self.a, self.cir.index, self.cir.my_id, 0, nr, opcode, info))

    def test_nak_repeats_the_named_frame_at_once(self):
        self.nak(2)
        self.assertEqual([fr['b2'] for fr in self.infos(src='MD1NDA')], [2])

    def test_nak_acknowledges_the_frames_before(self):
        self.nak(2)
        self.log.clear()
        self.advance(150)                           # T1 repeats of whatever is still open
        seqs = {fr['b2'] for fr in self.infos(src='MD1NDA')}
        self.assertTrue(seqs, 'nothing repeated on T1')
        self.assertFalse(seqs & {0, 1}, f'frames acknowledged by the NAK were sent again: {sorted(seqs)}')

    def test_nak_in_an_info_frame(self):
        self.nak(3, op=codec.OP_INFO, info=b'')
        self.assertEqual([fr['b2'] for fr in self.infos(src='MD1NDA')], [3])

    def test_nak_without_open_frames_asks_nothing(self):
        plain = self.frame_to(self.c, self.a, self.cir.index, self.cir.my_id, 0, OPEN, codec.OP_INFO_ACK)
        self.inject('MD1NDA', 'MD2NDB', plain)              # all acknowledged
        self.log.clear()
        self.nak(OPEN)
        self.assertEqual(self.infos(src='MD1NDA'), [])

    def test_data_complete_after_nak(self):
        self.nak(1)
        self.tap('MD2NDB', 'MD1NDA', None)
        self.advance(60)
        self.assertEqual(bytes(self.remote.rx), self.data, 'every byte once, in order')
        self.assertEqual(self.session.state, 'connected')
        self.assertEqual(self.cir.unacked, 0)


if __name__ == '__main__':
    unittest.main()
