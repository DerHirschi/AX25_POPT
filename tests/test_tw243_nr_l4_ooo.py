"""
TW-243 (DEV-Testwache, blind): INFO frames that arrive out of order, twice, or not at all.

NET/ROM L4: the receiver keeps INFO frames that arrive ahead of the expected one (inside the window) and hands
them on once the gap is filled; a frame it has already taken is not handed on again; on a gap it asks with a NAK
(INFOACK/INFO with the NAK flag, N(R) = the missing frame) and the sender repeats that frame without waiting
for its retry timer. The user sees every byte once and in order. Spec: foreign_protocols_netrom.md 2 ("buffering
of frames out of order").

Chain MD1NDA - MD2NDB - MD3NDC, circuit MD1NDA -> MD3NDC, the disorder is made on the last hop.
"""
import unittest

from ax25.ax25_netrom import codec
from tests.tw243_nr_sim import NetSim, chunks

T1_MIN = 30                 # s, no L4 repeat of the sender comes earlier


class _Base(NetSim):
    def setUp(self):
        super().setUp()
        self.session, self.cir = self.connect(self.a, self.c)
        self.assertEqual(self.session.state, 'connected')
        self.remote = self.c.sessions[-1]
        self.log.clear()

    def send(self, frames, seconds=10):
        data = chunks(frames)
        self.a.l4.queue_user_data(self.cir, data)
        self.advance(seconds)
        return data

    def sent_count(self, seq):
        return len([fr for fr in self.infos(src='MD1NDA') if fr['b2'] == seq])

    def reorder(self, hold, release_after):
        """hold the first copy of the seqs in `hold`, let them go (in the given order) behind release_after"""
        held = {}

        def tap(payload, fr):
            if fr['op'] != codec.OP_INFO:
                return [payload]
            seq = fr['b2']
            if seq in hold and seq not in held:
                held[seq] = payload
                return []
            if seq == release_after:
                return [payload] + [held[s] for s in hold if s in held]
            return [payload]
        self.tap('MD2NDB', 'MD3NDC', tap)


class TestOutOfOrder(_Base):
    def test_first_frame_late(self):
        self.reorder([0], 4)
        data = self.send(5, seconds=T1_MIN - 5)
        self.assertEqual(bytes(self.remote.rx), data)
        for seq in (1, 2, 3, 4):
            self.assertEqual(self.sent_count(seq), 1, f'frame {seq} was buffered, no repeat needed')

    def test_two_gaps(self):
        self.reorder([0, 2], 4)
        data = self.send(5, seconds=T1_MIN - 5)
        self.assertEqual(bytes(self.remote.rx), data)
        for seq in (1, 3, 4):
            self.assertEqual(self.sent_count(seq), 1, f'frame {seq} was buffered, no repeat needed')

    def test_gap_filled_in_reverse(self):
        self.reorder([2, 1, 0], 5)
        data = self.send(6, seconds=T1_MIN - 5)
        self.assertEqual(bytes(self.remote.rx), data)

    def test_all_reversed(self):
        held = []

        def tap(payload, fr):
            if fr['op'] != codec.OP_INFO or len(held) >= 6:
                return [payload]
            held.append(payload)
            return list(reversed(held)) if len(held) == 6 else []
        self.tap('MD2NDB', 'MD3NDC', tap)
        data = self.send(6, seconds=T1_MIN - 5)
        self.assertEqual(bytes(self.remote.rx), data)

    def test_several_messages_keep_their_order(self):
        """frames of two user blocks mixed on the wire: the blocks come out whole and in order"""
        self.reorder([0, 1], 3)
        first, second = chunks(2, tag=10), chunks(2, tag=20)
        self.a.l4.queue_user_data(self.cir, first)
        self.a.l4.queue_user_data(self.cir, second)
        self.advance(T1_MIN - 5)
        self.assertEqual(bytes(self.remote.rx), first + second)


class TestLostFrameNak(_Base):
    def test_gap_is_naked_and_repeated_before_t1(self):
        dropped = []

        def tap(payload, fr):
            if fr['op'] == codec.OP_INFO and fr['b2'] == 2 and not dropped:
                dropped.append(payload)
                return []
            return [payload]
        self.tap('MD2NDB', 'MD3NDC', tap)
        data = self.send(5, seconds=T1_MIN - 5)
        naks = [fr for s, d, fr in self.log if s == 'MD3NDC' and fr['nak']]
        self.assertTrue(naks, 'no NAK for the gap')
        self.assertEqual(naks[0]['b3'], 2, 'the NAK names the missing frame')
        self.assertEqual(bytes(self.remote.rx), data, 'repeat came before T1')
        self.assertEqual(self.session.state, 'connected')

    def test_one_nak_per_gap(self):
        def tap(payload, fr):
            if fr['op'] == codec.OP_INFO and fr['b2'] == 1:
                return []                   # frame 1 never arrives
            return [payload]
        self.tap('MD2NDB', 'MD3NDC', tap)
        self.send(6, seconds=T1_MIN - 5)
        naks = [fr for s, d, fr in self.log if s == 'MD3NDC' and fr['nak']]
        self.assertTrue(naks, 'no NAK for the gap')
        self.assertLess(len(naks), 4, 'not one NAK per frame behind the same gap')


class TestDuplicates(_Base):
    def test_every_info_twice(self):
        self.tap('MD2NDB', 'MD3NDC', lambda p, fr: [p, p] if fr['op'] == codec.OP_INFO else [p])
        data = self.send(12)
        self.assertEqual(bytes(self.remote.rx), data)

    def test_late_duplicate_after_delivery(self):
        copies = []
        self.tap('MD2NDB', 'MD3NDC', lambda p, fr: (copies.append(p) if fr['op'] == codec.OP_INFO else None, [p])[1])
        data = self.send(3)
        self.assertEqual(bytes(self.remote.rx), data)
        self.tap('MD2NDB', 'MD3NDC', None)
        for payload in copies:
            self.inject('MD3NDC', 'MD2NDB', payload)
        self.advance(5)
        self.assertEqual(bytes(self.remote.rx), data, 'an old frame again is not new data')
        more = self.send(2)
        self.assertEqual(bytes(self.remote.rx), data + more, 'the circuit goes on normally')

    def test_duplicate_is_acknowledged(self):
        """the sender may have lost our ack: an old frame again brings an ack (else it repeats until failure)"""
        self.send(2)
        far = self.far_circuit(self.c)
        self.log.clear()
        old = self.frame_to(self.a, self.c, far.index, far.my_id, 0, 0, codec.OP_INFO, b'x')
        self.inject('MD3NDC', 'MD2NDB', old)
        self.advance(5)
        acks = [fr for s, d, fr in self.log if s == 'MD3NDC' and fr['op'] in (codec.OP_INFO_ACK, codec.OP_INFO)]
        self.assertTrue(acks, 'no acknowledgement for the repeated frame')
        self.assertEqual(acks[0]['b3'], far.vr)


if __name__ == '__main__':
    unittest.main()
