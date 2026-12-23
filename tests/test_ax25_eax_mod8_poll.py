"""
Spec foreign_protocols_ax25.md L10: a modulo-8 I frame on a modulo-128 link (live TEST02 23.12., finding M1).
TNN 1.79 polls in its timer recovery with its oldest unacknowledged I frame (P = 1) but builds it with one control
octet, ((N(S) << 1) | (N(R) << 5) | P) & 0xFF, and sets bit 0x40 of the source SSID (modulo-8 mark). PoPT read it
modulo 128 (wrong N(S), wrong N(R), PID = first data octet) and answered REJ without F: TNN polled again and again,
the link hung. Now PoPT takes no data from it and answers REJ V(R) with F = 1; TNN sends again from V(R).
The frame bytes below are the live frame with invented calls (MD4AXA, MD7TNN) and data.
"""
import unittest

from ax25.ax25_l2.ax25dec_enc import AX25Frame, mod8_i_frame_on_eax
from ax25.ax25_l3 import ax25Connection
from log_assert import assert_no_logs
from tests.test_ax25_l2_two_station_sim import Channel, Sim, _data


def _addr(call, ssid_byte):
    return bytes(ord(ch) << 1 for ch in call.ljust(6)) + bytes([ssid_byte])


def tnn_mod8_poll(ns, nr, payload, dst='MD4AXA', src='MD7TNN'):
    """ TNN's poll frame: destination C bit set (command), source SSID 0x61 (C clear, bit 0x40 set) """
    ctl = ((ns << 1) | (nr << 5) | 0x10) & 0xFF
    return _addr(dst, 0xE0) + _addr(src, 0x61) + bytes([ctl, 0xF0]) + payload


# the live frame: N(S) 82, N(R) 35 -> control 0xF4, then PID F0 and data (here invented)
LIVE_LIKE = tnn_mod8_poll(82, 35, b'ST03 0123456789abcde')


# the three modulo-8 polls of the live captures (TEST02 23.12., A8, B2, B4), source call replaced by MD7TNN, AXIP CRC
# cut; the data is PoPT's own test text. (frame, N(S) and N(R) TNN meant, PoPT's V(R) and V(S) at that moment)
LIVE_POLLS = (
    ('9a886882b082e09a886ea89c9c61f4f05354303320303132333435363738396162636465', 82, 35, 82, 35),
    ('9a886882b082e09a886ea89c9c61daf020454158205665726c7573742d54657374206175', 5, 6, 12, 6),
    ('9a886882b082e09a886ea89c9c617af072737475767778797a0d4137205a65696c652030', 53, 10, 53, 10),
)


def mod128_i(ns, nr, payload, pf=False, src_ssid=0x21):
    return (_addr('MD4AXA', 0xE0) + _addr('MD7TNN', src_ssid)
            + bytes([ns << 1, (nr << 1) | int(pf), 0xF0]) + payload)


class TestDetect(unittest.TestCase):
    def test_live_frame(self):
        self.assertEqual(LIVE_LIKE[14], 0xF4)
        self.assertTrue(mod8_i_frame_on_eax(LIVE_LIKE, 14))

    def test_live_polls(self):
        for raw_hex, ns, nr, _vr, _vs in LIVE_POLLS:
            raw = bytes.fromhex(raw_hex)
            self.assertEqual(raw[14], ((ns << 1) | (nr << 5) | 0x10) & 0xFF)     # TNN's rule, all three
            self.assertTrue(mod8_i_frame_on_eax(raw, 14), raw_hex)

    def test_data_starting_with_a_pid_needs_the_nr_sign(self):
        """ AX-L10G1: polled data starting with a PID octet (YAPP 0xCF ...) - counts only when its N(R) read
            modulo 128 (0xF0 >> 1 = 120) is not a valid one """
        raw = tnn_mod8_poll(5, 6, b'\xcf\x01YAPP block')
        self.assertFalse(mod8_i_frame_on_eax(raw, 14))
        self.assertTrue(mod8_i_frame_on_eax(raw, 14, nr_ok=lambda nr: nr == 12))
        self.assertFalse(mod8_i_frame_on_eax(raw, 14, nr_ok=lambda nr: nr == 120))

    def test_real_mod128_frames_not(self):
        self.assertFalse(mod8_i_frame_on_eax(mod128_i(82, 35, b'data'), 14))
        # bit 0x40 set by a careless peer, but the PID sits where modulo 128 has it
        self.assertFalse(mod8_i_frame_on_eax(mod128_i(120, 120, b'data', src_ssid=0x61), 14))

    def test_other_frames_not(self):
        rr = _addr('MD4AXA', 0xE0) + _addr('MD7TNN', 0x61) + bytes([0x01, 0xF0, 0x41])
        self.assertFalse(mod8_i_frame_on_eax(rr, 14))                         # S frame
        self.assertFalse(mod8_i_frame_on_eax(LIVE_LIKE[:16], 14))             # no octet after the PID
        self.assertFalse(mod8_i_frame_on_eax(b'', 14))
        self.assertFalse(mod8_i_frame_on_eax(tnn_mod8_poll(82, 35, b'\xf0data'), 14))   # data starts with a PID


class TestAnswer(unittest.TestCase):
    def setUp(self):
        self.sim = Sim(maxframe=7)
        self.sim.__enter__()
        self.addCleanup(self.sim.__exit__, None, None, None)
        self.assertTrue(self.sim.run_until(lambda: self.sim.b is not None and self.sim.a.l3_state_id == 5))

    def _conn(self, modulo=128, vr=82, vs=35):
        c = self.sim.a
        c.set_modulo(modulo)
        c.vr, c.vs = vr, vs
        c.tx_buf_ctl = []
        return c

    def _rx(self, c, raw):
        frame = AX25Frame()
        frame.decode_ax25frame(raw)             # the port decodes modulo 8
        c.handle_rx(frame)

    def test_answered_as_poll_no_data(self):
        c = self._conn()
        with assert_no_logs(self, 'PoPT', level='WARNING'):
            self._rx(c, LIVE_LIKE)
        self.assertEqual((bytes(c.rx_data), c.vr, c.vs), (b'', 82, 35))
        self.assertEqual(c.__dict__.get('_reseq', {}), {})
        rej = [f for f in c.tx_buf_ctl if f.ctl_byte.flag == 'REJ']
        self.assertEqual(len(rej), 1, [f.ctl_byte.flag for f in c.tx_buf_ctl])
        self.assertEqual((rej[0].ctl_byte.nr, rej[0].ctl_byte.pf, rej[0].ctl_byte.cmd), (82, True, False))
        self.assertEqual(c.l3_state_id, 5)

    def test_live_polls_answered(self):
        for raw_hex, _ns, _nr, vr, vs in LIVE_POLLS:
            c = self._conn(vr=vr, vs=vs)
            self._rx(c, bytes.fromhex(raw_hex))
            self.assertEqual((bytes(c.rx_data), c.vr), (b'', vr))
            self.assertEqual([(f.ctl_byte.flag, f.ctl_byte.nr, f.ctl_byte.pf) for f in c.tx_buf_ctl],
                             [('REJ', vr, True)], raw_hex)

    def test_poll_with_pid_like_data_answered(self):
        """ AX-L10G1: the polled frame's data starts with 0xCF; V(S) 6, nothing unacknowledged """
        c = self._conn(vr=12, vs=6)
        c.tx_buf_unACK = {}
        with assert_no_logs(self, 'PoPT', level='WARNING'):
            self._rx(c, tnn_mod8_poll(5, 6, b'\xcf\x01YAPP block'))
        self.assertEqual((bytes(c.rx_data), c.vr, c.l3_state_id), (b'', 12, 5))
        self.assertEqual(c.__dict__.get('_reseq', {}), {})
        self.assertEqual([(f.ctl_byte.flag, f.ctl_byte.nr, f.ctl_byte.pf) for f in c.tx_buf_ctl], [('REJ', 12, True)])

    def test_again_and_again_no_reset(self):
        """ its N(R) is never counted as an N(R) error (no link reset, no DISC) """
        c = self._conn()
        for _ in range(ax25Connection.NR_ERROR_IN_ROW + 3):
            c.tx_buf_ctl = []
            self._rx(c, LIVE_LIKE)
        self.assertEqual((c.l3_state_id, c.vr, bytes(c.rx_data)), (5, 82, b''))
        self.assertIsNone(c.__dict__.get('_nr_bad'))

    def test_mod8_link_unchanged(self):
        """ on a modulo-8 link the same octets are a normal I frame (N(S) 2) """
        c = self._conn(modulo=8, vr=2, vs=3)
        self._rx(c, LIVE_LIKE)
        self.assertEqual(bytes(c.rx_data), b'ST03 0123456789abcde')


class _TnnPollChannel(Channel):
    """ B plays TNN: its RR poll (command, P) on the modulo-128 link goes out as TNN's modulo-8 I frame poll """

    def __init__(self, drop):
        super().__init__(drop)
        self.sim = None
        self.polls = 0

    def send(self, tick, src, dst, frame):
        b = self.sim.b if self.sim else None
        ctl = frame.ctl_byte
        if (src == 'B' and b is not None and b.modulo == 128 and ctl.flag == 'RR' and ctl.cmd and ctl.pf
                and b.tx_buf_unACK):
            ns, first = next(iter(b.tx_buf_unACK.items()))
            raw = tnn_mod8_poll(ns, b.vr, bytes(first.payload), dst='MD1AAA', src='MD2BBB')
            self.polls += 1
            poll = AX25Frame()
            poll.decode_ax25frame(raw)
            self.log.append((tick, src, 'TNN-I-poll', False))
            if dst is not None:
                self.queue.append((tick + 1, dst, raw))
            return
        super().send(tick, src, dst, frame)


class TestTnnLikePeer(unittest.TestCase):
    def test_transfer_goes_on_after_the_poll(self):
        """ B sends, A's acknowledgements are lost for a while: B polls like TNN; the data comes complete """
        data = _data(9000, 7)
        lost = set(range(6, 30))

        def drop(src, conf, n):
            return src == 'A' and n in lost and not conf['ctl_mon_str'].startswith(('SABM', 'UA'))
        sim = Sim(maxframe=7)
        chan = _TnnPollChannel(drop)
        chan.sim = sim
        sim.chan = chan
        with sim:
            self.assertTrue(sim.run_until(lambda: sim.b is not None and sim.a.l3_state_id == 5
                                          and sim.b.l3_state_id == 5))
            sim.a.modulo = sim.b.modulo = 128
            setup = len(chan.log)
            sim.b.tx_raw += data
            done = sim.run_until(lambda: len(sim.a.rx_data) == len(data) and not sim.b.tx_buf_unACK,
                                 max_ticks=300000)
            self.assertGreater(chan.polls, 0)
            self.assertTrue(done, f'{len(sim.a.rx_data)} of {len(data)} bytes, states {sim.a.l3_state_id}/'
                                  f'{sim.b.l3_state_id}, polls {chan.polls}')
            self.assertEqual(bytes(sim.a.rx_data), data)
            self.assertNotIn('SABM', ' '.join(m for _t, _s, m, _d in chan.log[setup:]))     # no link reset


if __name__ == '__main__':
    unittest.main()
