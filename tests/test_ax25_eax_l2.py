"""
EAX.25 in layer 2 (PLAN_PROTOKOLL P3): sequence numbers per connection modulo 8 or 128.
Two real AX25Conn objects over the simulated channel of test_ax25_l2_two_station_sim. P3a only builds the
modulus into the link (seq helpers, unACK, RTT, two-stage decoding, encoding of own frames; links set to
128 by hand); P3c sets it up with SABME/UA (TestEaxSetup).
"""
import unittest
import unittest.mock

from ax25.ax25_l2.ax25dec_enc import AX25Frame
from ax25.ax25_l3.ax25Connection import K_MAX_MOD8, K_MAX_MOD128
from tests.test_ax25_l2_two_station_sim import Sim, SimConn, _data


def _connect(test, sim):
    test.assertTrue(sim.run_until(lambda: sim.b is not None and sim.a.l3_state_id == 5
                                  and sim.b.l3_state_id == 5))


def _set_mod128(sim):
    sim.a.modulo = sim.b.modulo = 128


class TestSeqHelpers(unittest.TestCase):
    def conn(self, modulo, maxframe=3):
        c = SimConn('MD1AAA', 'MD2BBB', incoming=False, maxframe=maxframe)
        c.modulo = modulo
        return c

    def test_inc_and_dist(self):
        c8, c128 = self.conn(8), self.conn(128)
        self.assertEqual((c8.seq_inc(7), c128.seq_inc(7), c128.seq_inc(127)), (0, 8, 0))
        self.assertEqual((c8.seq_dist(6, 1), c128.seq_dist(126, 1), c128.seq_dist(5, 5)), (3, 3, 0))

    def test_window_clamp(self):
        self.assertEqual(self.conn(8, 10).k_max(), K_MAX_MOD8)          # L5: no N(S) reused in flight
        self.assertEqual(self.conn(8, 3).k_max(), 3)
        self.assertEqual(self.conn(128, 10).k_max(), 10)
        self.assertEqual(self.conn(128, 100).k_max(), K_MAX_MOD128)
        self.assertEqual(self.conn(8, 0).k_max(), 1)

    def test_rtt_entries_beyond_7(self):
        c = self.conn(128)
        c.RTT_Timer.set_rtt_timer(100, 50)
        self.assertGreaterEqual(c.RTT_Timer.rtt_rx(100), 0.0)
        self.assertGreaterEqual(c.RTT_Timer.rtt_rx(101), 0.0)           # never set: no KeyError

    def test_own_frames_two_octets_and_bit_cleared(self):
        c = self.conn(128)
        c.vs, c.vr = 100, 77
        c.tx_raw += b'hallo'
        c._send_I()
        frame = c.tx_buf_2send[-1]
        frame.encode_ax25frame()
        raw = bytes(frame.data_bytes)
        self.assertEqual(raw[13] & 0x40, 0)                             # source SSID: bit 0x40 cleared
        self.assertEqual(raw[14:16], bytes([100 << 1, 77 << 1]))
        back = AX25Frame()
        back.decode_ax25frame(raw, modulo=128)
        self.assertEqual((back.ctl_byte.ns, back.ctl_byte.nr, bytes(back.payload)), (100, 77, b'hallo'))
        self.assertEqual(c.vs, 101)

    def test_mod8_frame_unchanged(self):
        c = self.conn(8)
        c.tx_raw += b'x'
        c._send_I()
        frame = c.tx_buf_2send[-1]
        frame.encode_ax25frame()
        self.assertEqual(frame.data_bytes[13] & 0x40, 0x40)

    def test_frame_for_modulo(self):
        c = self.conn(128)
        ua = AX25Frame()
        ua.decode_ax25frame(bytes(ord(ch) << 1 for ch in 'MD1AAA') + b'\x60'
                            + bytes(ord(ch) << 1 for ch in 'MD2BBB') + b'\x21\x73')
        self.assertIs(c._frame_for_modulo(ua), ua)                      # U frame: one octet at 128 too
        rr = AX25Frame()
        rr.decode_ax25frame(bytes(ord(ch) << 1 for ch in 'MD1AAA') + b'\x60'
                            + bytes(ord(ch) << 1 for ch in 'MD2BBB') + b'\x21\x01\xc9')
        got = c._frame_for_modulo(rr)
        self.assertEqual((got.ctl_byte.flag, got.ctl_byte.nr, got.ctl_byte.pf), ('RR', 100, True))
        c.modulo = 8
        self.assertIs(c._frame_for_modulo(rr), rr)


class TestMod128Link(unittest.TestCase):
    def test_transfer_over_the_wrap(self):
        """ 160 frames each way: V(S)/V(R) run over 127 -> 0, data complete and in order """
        data_a, data_b = _data(20000, 3), _data(20000, 4)
        with Sim(maxframe=7) as sim:
            _connect(self, sim)
            _set_mod128(sim)
            sim.a.tx_raw += data_a
            sim.b.tx_raw += data_b
            done = lambda: (len(sim.b.rx_data) == len(data_a) and len(sim.a.rx_data) == len(data_b)
                            and not sim.a.tx_buf_unACK and not sim.b.tx_buf_unACK)
            self.assertTrue(sim.run_until(done, max_ticks=200000))
            self.assertEqual(bytes(sim.b.rx_data), data_a)
            self.assertEqual(bytes(sim.a.rx_data), data_b)
            self.assertEqual(sim.a.tx_pack_count, 157)
            self.assertEqual((sim.a.vs, sim.b.vr), (157 % 128, 157 % 128))
            self.assertEqual((sim.a.l3_state_id, sim.b.l3_state_id), (5, 5))

    def test_losses_rej_and_t1(self):
        """ every 9th frame of A lost: REJ / T1 recovery modulo 128, data still complete """
        data = _data(12000, 5)
        drop = lambda src, conf, n: src == 'A' and n > 2 and n % 9 == 0
        with Sim(drop=drop, maxframe=7) as sim:
            _connect(self, sim)
            _set_mod128(sim)
            sim.a.tx_raw += data
            self.assertTrue(sim.run_until(lambda: len(sim.b.rx_data) == len(data) and not sim.a.tx_buf_unACK,
                                          max_ticks=400000))
            self.assertEqual(bytes(sim.b.rx_data), data)
            self.assertGreater(sim.a.vs, 7)

    def test_mod8_peer_frame_on_mod128_link_is_dropped_quietly(self):
        """ a frame that does not decode modulo 128 does not reach the state machine """
        c = SimConn('MD1AAA', 'MD2BBB', incoming=False)
        c.modulo = 128
        short = AX25Frame()
        short.decode_ax25frame(bytes(ord(ch) << 1 for ch in 'MD1AAA') + b'\x60'
                               + bytes(ord(ch) << 1 for ch in 'MD2BBB') + b'\x61\x10\xf0')   # I + PID: no PID left at 128
        self.assertIsNone(c._frame_for_modulo(short))


class TestEaxSetup(unittest.TestCase):
    """ P3c: SABME is accepted (eax_mode 'accept', default), the UA sets the caller to modulo 128 """

    def _sim_eax(self, b_mode=None, **kw):
        sim = Sim(**kw)
        sim.a.send_SABM = sim.a.send_SABME          # the caller tries EAX (P3d decides that by eax_mode)
        if b_mode is not None:
            orig = SimConn.__init__

            def init(conn, *a, **k):
                orig(conn, *a, **k)
                conn._port_cfg['parm_eax_mode'] = b_mode
            sim._b_patch = unittest.mock.patch.object(SimConn, '__init__', init)
            sim._b_patch.start()
            self.addCleanup(sim._b_patch.stop)
        return sim

    def test_sabme_ua_and_transfer(self):
        data = _data(3000, 7)
        with self._sim_eax(maxframe=3) as sim:
            _connect(self, sim)
            self.assertEqual(sim.chan.mon()[:2], ['SABME+', 'UA+'])
            self.assertEqual((sim.a.modulo, sim.b.modulo), (128, 128))
            self.assertEqual((sim.a.parm_MaxFrame, sim.b.parm_MaxFrame), (32, 32))
            sim.a.tx_raw += data
            self.assertTrue(sim.run_until(lambda: len(sim.b.rx_data) == len(data) and not sim.a.tx_buf_unACK))
            self.assertEqual(bytes(sim.b.rx_data), data)

    def test_eax_off_answers_dm(self):
        with self._sim_eax(b_mode='off') as sim:
            self.assertTrue(sim.run_until(lambda: sim.a.closed, max_ticks=2000))
            self.assertEqual(sim.chan.mon('B'), ['DM+'])
            self.assertEqual(sim.a.l2_end_reason, 'busy')       # P3d: fallback to SABM instead

    def test_sabm_after_eax_resets_to_mod8(self):
        with self._sim_eax() as sim:
            _connect(self, sim)
            sim.b.vr = 99
            sim.a._eax_sent = False
            frame = sim.a._get_new_ax25frame()
            frame.ctl_byte.SABMcByte()
            frame.encode_ax25frame()
            back = AX25Frame()
            back.decode_ax25frame(bytes(frame.data_bytes))
            sim.b.handle_rx(back)                                # link reset by the peer with SABM
            self.assertEqual((sim.b.modulo, sim.b.vr, sim.b.parm_MaxFrame), (8, 0, 3))


if __name__ == '__main__':
    unittest.main()
