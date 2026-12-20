"""
EAX.25 in layer 2 (PLAN_PROTOKOLL P3): sequence numbers per connection modulo 8 or 128.
Two real AX25Conn objects over the simulated channel of test_ax25_l2_two_station_sim. P3a only builds the
modulus into the link (seq helpers, unACK, RTT, two-stage decoding, encoding of own frames; links set to
128 by hand); P3c sets it up with SABME/UA, P3d calls with SABME and falls back to SABM (TestEaxSetup);
P3e limits the window by air time, T1 by the block, sliding window (TestAirtimeWindow);
P3g keeps I frames ahead of V(R) (TestResequencing).
"""
import unittest
import unittest.mock
from types import SimpleNamespace

from ax25.ax25_l2.ax25dec_enc import AX25Frame
from ax25.ax25_l3.ax25Connection import K_MAX_MOD8, K_MAX_MOD128
from ax25.ax25_l3.eax_config import EAX_PEER_TTL_S, eax_peer, eax_peer_set, eax_peers_clear
from tests.test_ax25_l2_two_station_sim import Sim, SimConn, _data


def _connect(test, sim):
    test.assertTrue(sim.run_until(lambda: sim.b is not None and sim.a.l3_state_id == 5
                                  and sim.b.l3_state_id == 5))


def _set_mod128(sim):
    sim.a.modulo = sim.b.modulo = 128


class TestSeqHelpers(unittest.TestCase):
    def conn(self, modulo, maxframe=3):
        c = SimConn('MD1AAA', 'MD2BBB', incoming=False, maxframe=maxframe, baud=19200)   # P3e: air time no limit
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


def _b_cfg(test, **cfg):
    """ port keys for the station created on the first received frame (B) """
    orig = SimConn.__init__

    def init(conn, *a, **k):
        orig(conn, *a, **k)
        if k.get('incoming', a[2] if len(a) > 2 else False):
            conn._port_cfg.update(cfg)
    patch = unittest.mock.patch.object(SimConn, '__init__', init)
    patch.start()
    test.addCleanup(patch.stop)


class ReSim(Sim):
    """ Like the real port: a connection of B that ended (DM) is gone, the next frame makes a new one """

    def step(self):
        if self.b is not None and self.b.closed:
            self.b = None
        super().step()


def _addr(call, c=False, last=False):
    return bytes(ord(ch) << 1 for ch in call.ljust(6)) + bytes([(0x80 if c else 0) | 0x60 | (1 if last else 0)])


class TestEaxSetup(unittest.TestCase):
    """ P3c: SABME is accepted (eax_mode 'accept', default), the UA sets the caller to modulo 128.
        P3d: eax_mode 'try' calls with SABME and falls back to SABM (DM, FRMR, no answer); 'only' does not. """

    def setUp(self):
        eax_peers_clear()
        self.addCleanup(eax_peers_clear)

    def _sim(self, a_mode='try', a_cfg=None, b_cfg=None, **kw):
        if b_cfg:
            _b_cfg(self, **b_cfg)
        sim = ReSim(**kw)
        sim.a._port_cfg['parm_eax_mode'] = a_mode
        sim.a._port_cfg.update(a_cfg or {})
        return sim

    def test_sabme_ua_and_transfer(self):
        data = _data(3000, 7)
        with self._sim(maxframe=3) as sim:
            _connect(self, sim)
            self.assertEqual(sim.chan.mon()[:2], ['SABME+', 'UA+'])
            self.assertEqual((sim.a.modulo, sim.b.modulo), (128, 128))
            self.assertEqual((sim.a.parm_MaxFrame, sim.b.parm_MaxFrame), (32, 32))
            sim.a.tx_raw += data
            self.assertTrue(sim.run_until(lambda: len(sim.b.rx_data) == len(data) and not sim.a.tx_buf_unACK))
            self.assertEqual(bytes(sim.b.rx_data), data)
            self.assertIs(eax_peer('MD2BBB', sim.clock.time()), True)

    def test_accept_calls_with_sabm(self):
        with self._sim(a_mode='accept') as sim:
            _connect(self, sim)
            self.assertEqual(sim.chan.mon()[:2], ['SABM+', 'UA+'])
            self.assertEqual((sim.a.modulo, sim.b.modulo), (8, 8))

    def test_dm_falls_back_to_sabm(self):
        with self._sim(b_cfg=dict(parm_eax_mode='off')) as sim:
            _connect(self, sim)
            self.assertEqual(sim.chan.mon()[:4], ['SABME+', 'DM+', 'SABM+', 'UA+'])
            self.assertEqual((sim.a.modulo, sim.b.modulo, sim.a.parm_MaxFrame), (8, 8, 3))
            self.assertIs(eax_peer('MD2BBB', sim.clock.time()), False)
        with self._sim() as sim:                                 # known 2.0 station: SABM at once
            _connect(self, sim)
            self.assertEqual(sim.chan.mon()[:2], ['SABM+', 'UA+'])

    def test_dm_fallback_off(self):
        with self._sim(a_cfg=dict(parm_eax_dm_fallback=False), b_cfg=dict(parm_eax_mode='off')) as sim:
            self.assertTrue(sim.run_until(lambda: sim.a.closed, max_ticks=2000))
            self.assertEqual(sim.chan.mon(), ['SABME+', 'DM+'])
            self.assertEqual(sim.a.l2_end_reason, 'busy')

    def test_only_does_not_fall_back(self):
        with self._sim(a_mode='only', b_cfg=dict(parm_eax_mode='off')) as sim:
            self.assertTrue(sim.run_until(lambda: sim.a.closed, max_ticks=2000))
            self.assertEqual(sim.chan.mon(), ['SABME+', 'DM+'])
            self.assertEqual(sim.a.l2_end_reason, 'busy')

    def test_silence_falls_back_after_tries(self):
        """ a 2.0 station that ignores SABME (PoPT before P1 did): SABM after parm_eax_fallback_tries """
        def ignore_sabme(src, conf, n):
            return conf['ctl_mon_str'].startswith('SABME')
        with self._sim(a_cfg=dict(parm_eax_fallback_tries=2), drop=ignore_sabme) as sim:
            _connect(self, sim)
            self.assertEqual(sim.chan.mon()[:4], ['SABME+', 'SABME+', 'SABM+', 'UA+'])
            self.assertEqual((sim.a.modulo, sim.b.modulo), (8, 8))
            self.assertIs(eax_peer('MD2BBB', sim.clock.time()), False)    # learned from the UA to SABM

    def test_frmr_falls_back(self):
        with Sim(with_b=False) as sim:
            conn = SimConn('MD1AAA', 'MD2BBB', incoming=False)
            conn._port_cfg['parm_eax_mode'] = 'try'
            conn.send_connect()
            self.assertTrue(conn._eax_sent)
            conn.tx_buf_2send = []
            frmr = AX25Frame()
            frmr.decode_ax25frame(_addr('MD1AAA') + _addr('MD2BBB', c=True, last=True) + b'\x97\x6f\x00\x01')
            conn.handle_rx(frmr)
            out = []
            for f in conn.tx_buf_2send:
                f.encode_ax25frame()
                out.append(bytes(f.data_bytes)[14])
            self.assertEqual(out, [0x3F])                       # SABM, P=1
            self.assertEqual((conn.l3_state_id, conn._eax_fallen), (2, True))
            self.assertIs(eax_peer('MD2BBB', sim.clock.time()), False)

    def test_link_reset_of_eax_link_uses_sabme(self):
        with Sim(with_b=False):
            conn = SimConn('MD1AAA', 'MD2BBB', incoming=False)
            conn.set_modulo(128)                                # 'accept': the peer set the link up with SABME
            conn.send_connect()
            self.assertTrue(conn._eax_sent)
            conn._port_cfg['parm_eax_mode'] = 'off'
            conn.tx_buf_2send = []
            conn.send_connect()
            self.assertFalse(conn._eax_sent)

    def test_peer_memory_expires(self):
        eax_peer_set('MD2BBB', False, 1000.0)
        self.assertIs(eax_peer('MD2BBB', 1000.0 + EAX_PEER_TTL_S), False)
        self.assertIsNone(eax_peer('MD2BBB', 1001.0 + EAX_PEER_TTL_S))

    def test_sabm_after_eax_resets_to_mod8(self):
        with self._sim() as sim:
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


class TestAirtimeWindow(unittest.TestCase):
    """ P3e (PLAN 3.1.3): window by air time on modulo-128 radio links, T1 >= block, sliding window """

    def setUp(self):
        eax_peers_clear()
        self.addCleanup(eax_peers_clear)

    def conn(self, baud=1200, paclen=160, maxframe=3, modulo=128, axip=False):
        c = SimConn('MD1AAA', 'MD2BBB', incoming=False, paclen=paclen, maxframe=maxframe, baud=baud)
        if axip:
            c.own_port = SimpleNamespace(port_id=0, port_typ='AXIP')
        if modulo == 128:
            c.set_modulo(128)
        return c

    def test_k_eff_table(self):
        """ PLAN 3.1.3 table (burst_max_s 10, eax_maxframe 32) """
        for baud, paclen, k in ((1200, 160, 7), (1200, 256, 4), (9600, 160, 32), (9600, 256, 32), (300, 256, 1)):
            with self.subTest(baud=baud, paclen=paclen):
                self.assertEqual(self.conn(baud, paclen).k_max(), k)
        self.assertEqual(self.conn(1200, 256, axip=True).k_max(), 32)          # AXIP: k_cfg
        c = self.conn(9600, 160)
        c._port_cfg['parm_eax_burst_max_s'] = 2.0
        self.assertEqual(c.k_max(), 12)

    def test_mod8_unchanged(self):
        self.assertEqual(self.conn(1200, 256, maxframe=7, modulo=8).k_max(), 7)

    def test_t1_covers_block(self):
        with Sim(with_b=False) as sim:
            c = self.conn(1200, 160)
            c.tx_buf_unACK = {i: None for i in range(7)}
            c.set_T1()
            self.assertGreater(c.t1 - sim.clock.time(), 7 * 181 * 8 * 1.1 / 1200)   # 7 frames alone ~ 9.3 s

    def test_t1_mod8_unchanged(self):
        with Sim(with_b=False):
            c = self.conn(1200, 160, modulo=8)
            c.tx_buf_unACK = {i: None for i in range(7)}
            c.set_T1()
            t8 = c.t1
            c.modulo = 128
            c.set_T1()
            self.assertGreater(c.t1, t8)

    def test_sliding_window(self):
        for modulo, sent in ((8, 0), (128, 2)):
            with self.subTest(modulo=modulo), Sim(with_b=False):
                c = self.conn(9600, 128, modulo=modulo)
                c.parm_MaxFrame = 3
                c.tx_buf_unACK = {0: None}
                c._is_tx_buffer = lambda: True
                c._send_I = lambda pf_bit=False: c.tx_buf_unACK.__setitem__(len(c.tx_buf_unACK), None)
                c.build_I_fm_raw_buf()
                self.assertEqual(len(c.tx_buf_unACK) - 1, sent)

    def test_transfer_1200_bd_blocks(self):
        """ 1200 Bd, PacLen 256, eax_maxframe 32: at most k_eff 4 I frames in a row, data complete """
        data = _data(256 * 30, 3)
        with Sim(paclen=256, maxframe=7, baud=1200) as sim:
            sim.a._port_cfg['parm_eax_mode'] = 'try'
            _connect(self, sim)
            self.assertEqual((sim.a.modulo, sim.a.k_max()), (128, 4))
            sim.a.tx_raw += data
            self.assertTrue(sim.run_until(lambda: len(sim.b.rx_data) == len(data) and not sim.a.tx_buf_unACK,
                                          max_ticks=200000))
            self.assertEqual(bytes(sim.b.rx_data), data)
            run = longest = 0
            for _t, src, mon, _d in sim.chan.log:
                if src == 'A' and mon.startswith('I'):
                    run += 1
                    longest = max(longest, run)
                elif src == 'B':
                    run = 0
            self.assertLessEqual(longest, 4)


class TestResequencing(unittest.TestCase):
    """ P3g: modulo 128 keeps I frames ahead of V(R) and delivers them with the missing one (PE1CHL) """

    def setUp(self):
        eax_peers_clear()
        self.addCleanup(eax_peers_clear)

    def _rx(self, conn, ns, payload):
        conn._ns, conn._nr = ns, -1
        conn._frame_payload = bytearray(payload)
        return conn.process_I_frame()

    def test_store_and_drain(self):
        with Sim(with_b=False):
            c = SimConn('MD2BBB', 'MD1AAA', incoming=True)
            c.set_modulo(128)
            c.vr = 126
            self.assertFalse(self._rx(c, 127, b'B'))         # 126 lost: kept
            self.assertFalse(self._rx(c, 0, b'C'))           # over the wrap
            self.assertFalse(self._rx(c, 0, b'C'))           # twice: kept once
            self.assertFalse(self._rx(c, 125, b'old'))       # behind V(R): duplicate, not kept
            self.assertEqual(sorted(c._reseq), [0, 127])
            self.assertTrue(self._rx(c, 126, b'A'))
            self.assertEqual((bytes(c.rx_data), c.vr, c._reseq), (b'ABC', 1, {}))

    def test_mod8_does_not_keep(self):
        with Sim(with_b=False):
            c = SimConn('MD2BBB', 'MD1AAA', incoming=True)
            self.assertFalse(self._rx(c, 1, b'B'))
            self.assertNotIn('_reseq', c.__dict__)
            self.assertTrue(self._rx(c, 0, b'A'))
            self.assertEqual((bytes(c.rx_data), c.vr), (b'A', 1))

    def _transfer(self, reseq: bool):
        data = _data(128 * 60, 5)
        sent = [0]
        lost = {3, 10, 17, 24, 31, 38, 45}      # n-th I frame A puts on air (the channel decodes modulo 8)

        def drop(src, conf, n):
            if src != 'A' or not conf['ctl_mon_str'].startswith('I'):
                return False
            sent[0] += 1
            return sent[0] in lost
        with Sim(drop=drop, maxframe=7, baud=9600) as sim:
            sim.a._port_cfg['parm_eax_mode'] = 'try'
            _connect(self, sim)
            if not reseq:
                sim.b._reseq_store = lambda: None
            sim.a.tx_raw += data
            self.assertTrue(sim.run_until(lambda: len(sim.b.rx_data) == len(data) and not sim.a.tx_buf_unACK,
                                          max_ticks=200000))
            self.assertEqual(bytes(sim.b.rx_data), data)
            return sum(1 for _t, s, m, _d in sim.chan.log if s == 'A' and m.startswith('I')), sim

    def test_fewer_repeats_with_losses(self):
        with_reseq, sim = self._transfer(True)
        without, _sim = self._transfer(False)
        self.assertGreater(getattr(sim.b, 'reseq_count', 0), 0)
        self.assertLess(with_reseq, without)


if __name__ == '__main__':
    unittest.main()
