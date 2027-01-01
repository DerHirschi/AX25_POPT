"""
TW-243 (DEV-Testwache, blind): L4 sequence numbers past 255 -> 0.

NET/ROM L4: send and receive sequence numbers are one byte and count modulo 256; window and acknowledgement work
across the wrap the same as anywhere else. Over 300 frames (more than one full lap, so 127 -> 128 and 255 -> 0
are both crossed) every byte arrives once and in order, also with losses and disorder right at the wrap points.
Spec: foreign_protocols_netrom.md 2.

Chain MD1NDA - MD2NDB - MD3NDC, circuit MD1NDA -> MD3NDC (and the way back).
"""
import unittest

from ax25.ax25_netrom import codec
from tests.tw243_nr_sim import NetSim

FRAMES = 320
BLOCK = 20                  # frames per user block, the L4 queue stays far below its overload limit
SIZE = codec.MAX_INFO_LEN
WRAP_NR = set(range(124, 132)) | set(range(250, 256)) | set(range(0, 6))


def frame_data(i):
    return b'#' + (b'%05d' % i) + bytes([i & 0xFF]) * (SIZE - 6)


def frame_no(info):
    """global frame number from the contents (every user frame is exactly one INFO frame)"""
    if len(info) != SIZE or info[:1] != b'#':
        return None
    return int(info[1:6])


class _Wrap(NetSim):
    def setUp(self):
        super().setUp()
        self.session, self.cir = self.connect(self.a, self.c)
        self.assertEqual(self.session.state, 'connected')
        self.remote = self.c.sessions[-1]
        self.rcir = self.far_circuit(self.c)

    def run_transfer(self, src, cir, sink, frames=FRAMES, limit=900):
        sent = 0
        want = b''.join(frame_data(i) for i in range(frames))

        def feed(_sec):
            nonlocal sent
            while sent < frames and cir.numtx < BLOCK:
                block = b''.join(frame_data(i) for i in range(sent, min(frames, sent + BLOCK)))
                self.assertTrue(src.l4.queue_user_data(cir, block))
                sent = min(frames, sent + BLOCK)
                src.l4.fast_service()
            return sent >= frames and len(sink.rx) >= len(want)
        feed(0)
        self.advance(limit, each=feed)
        self.assertEqual(sent, frames)
        got = bytes(sink.rx)
        self.assertEqual(len(got), len(want), f'{len(got) // SIZE} of {frames} frames arrived')
        self.assertTrue(got == want, 'data out of order or changed')
        self.assertEqual(self.session.state, 'connected')


class TestWrap(_Wrap):
    def test_clean_transfer_over_the_wrap(self):
        self.run_transfer(self.a, self.cir, self.remote)
        self.assertGreater(len(self.infos(src='MD1NDA')), 256)

    def test_way_back_over_the_wrap(self):
        self.run_transfer(self.c, self.rcir, self.session)

    def test_losses_at_the_wrap_points(self):
        lose = {126, 127, 128, 129, 254, 255, 256, 257}
        gone = set()

        def tap(payload, fr):
            n = frame_no(fr['info']) if fr['op'] == codec.OP_INFO else None
            if n in lose and n not in gone:
                gone.add(n)
                return []
            return [payload]
        self.tap('MD2NDB', 'MD3NDC', tap)
        self.run_transfer(self.a, self.cir, self.remote)
        self.assertEqual(gone, lose)

    def test_disorder_across_255_0(self):
        held = {}

        def tap(payload, fr):
            n = frame_no(fr['info']) if fr['op'] == codec.OP_INFO else None
            if n in (254, 255) and n not in held:
                held[n] = payload
                return []
            if n == 257 and held:
                out = [payload] + [held[k] for k in (255, 254) if k in held]
                return out
            return [payload]
        self.tap('MD2NDB', 'MD3NDC', tap)
        self.run_transfer(self.a, self.cir, self.remote)

    def test_lost_acks_at_the_wrap(self):
        """acknowledgements lost right at the wrap (each N(R) once): a repeat or the next one covers them"""
        dropped = []

        def tap(payload, fr):
            if (fr['op'] == codec.OP_INFO_ACK and self.rcir.stats['rx_frames'] > 100
                    and fr['b3'] in WRAP_NR and fr['b3'] not in dropped):
                dropped.append(fr['b3'])
                return []
            return [payload]
        self.tap('MD2NDB', 'MD1NDA', tap)
        self.run_transfer(self.a, self.cir, self.remote)
        self.assertTrue(dropped, 'no acknowledgement near the wrap was hit')


if __name__ == '__main__':
    unittest.main()
