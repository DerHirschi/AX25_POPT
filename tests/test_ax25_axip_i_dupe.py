"""
R43, KOORDINATION>AX25-52: AXIP I-frame duplicate filter (doc/protokolle/foreign_protocols_axip_agwpe.md
"I-frame duplicate filter", ax25/ax25_ports/axip_dupe.py, ax25Port_AXIP._axip_i_copy, ax25Connection).
PP AX25-58: only frames a link took are remembered (MUSS 1), an entry drops at most one copy (MUSS 2), a zero-block
transfer modulo 8 runs through without T1 standstill.
"""
import cli  # noqa: F401  (import order: circular imports in PoPT)
import random
import unittest
from types import SimpleNamespace
from unittest import mock

from ax25.ax25_l2.ax25dec_enc import AX25Frame
from ax25.ax25_ports import axip_dupe
from ax25.ax25_ports.axip_dupe import AxipIDupeFilter, i_frame_poll, sabm_frame
from cfg.default_config import getNew_port_cfg
import test_ax25_l2_two_station_sim as two

PEER = ('192.0.2.7', 10093)


def raw_frame(kind='I', ns=1, nr=2, pf=False, payload=b'line 1\r', mod128=False):
    frame = AX25Frame(dict(from_call_str='MD1AAA', to_call_str='MD2BBB'))
    ctl = frame.ctl_byte
    ctl.nr, ctl.ns, ctl.pf, ctl.cmd = nr, ns, pf, True
    if kind == 'I':
        ctl.IcByte()
        frame.pid_byte.text()
        frame.payload = payload
    elif kind == 'RR':
        ctl.RRcByte()
    elif kind == 'SABM':
        ctl.SABMcByte()
    elif kind == 'SABME':
        ctl.SABMEcByte()
    else:
        ctl.UIcByte()
        frame.pid_byte.text()
        frame.payload = payload
    if mod128:
        ctl.modulo = 128
        frame.from_call.r_bits = '01'           # PE1CHL: 0x40 cleared = modulo-128 frame
    frame.encode_ax25frame()
    return bytes(frame.data_bytes)


class TestIFramePoll(unittest.TestCase):
    def test_kinds_and_p_bit(self):
        self.assertEqual(i_frame_poll(raw_frame()), (True, False))
        self.assertEqual(i_frame_poll(raw_frame(pf=True)), (True, True))
        self.assertEqual(i_frame_poll(raw_frame('RR')), (False, True))
        self.assertEqual(i_frame_poll(raw_frame('UI')), (False, True))
        self.assertEqual(i_frame_poll(b'\x00\x01'), (False, True))      # garbage

    def test_sabm(self):
        for kind in ('SABM', 'SABME'):
            self.assertTrue(sabm_frame(raw_frame(kind, pf=True)))
        for kind in ('I', 'RR', 'UI'):
            self.assertFalse(sabm_frame(raw_frame(kind)))
        self.assertFalse(sabm_frame(b'\x00\x01'))

    def test_modulo_128(self):
        self.assertEqual(i_frame_poll(raw_frame(ns=1, mod128=True)), (True, False))
        self.assertEqual(i_frame_poll(raw_frame(ns=1, pf=True, mod128=True)), (True, True))


class TestFilter(unittest.TestCase):
    def setUp(self):
        self.f = AxipIDupeFilter()
        self.raw = raw_frame()

    def copy(self, t, address=PEER, raw=None, is_i=True, poll=False, window=10):
        return self.f.is_copy(address, self.raw if raw is None else raw, is_i, poll, window, t)

    def take(self, t, address=PEER, raw=None, window=10, on_copy=None):
        self.f.remember(address, self.raw if raw is None else raw, window, t, on_copy)

    def test_only_taken_frames(self):
        """ MUSS 1: a frame no link took is never remembered """
        self.assertFalse(self.copy(100.0))
        self.assertFalse(self.copy(100.1))
        self.assertEqual(len(self.f), 0)

    def test_late_copy_dropped_once(self):
        """ MUSS 2: copies 0.1 s / 3 s late: the first is dropped, the entry is gone then """
        self.take(100.0)
        self.assertTrue(self.copy(100.1))
        self.assertFalse(self.copy(103.0))
        self.take(200.0)
        self.assertTrue(self.copy(203.0))
        self.assertEqual(self.f.dropped, 2)

    def test_window_from_taking(self):
        self.take(100.0)
        self.assertFalse(self.copy(110.0))
        self.assertEqual(len(self.f), 0)

    def test_other_address_port_or_bytes_pass(self):
        self.take(100.0)
        self.assertFalse(self.copy(100.1, address=('192.0.2.8', 10093)))
        self.assertFalse(self.copy(100.1, address=('192.0.2.7', 10094)))
        self.assertFalse(self.copy(100.1, raw=raw_frame(ns=2)))
        self.assertTrue(self.copy(100.2))

    def test_poll_and_other_frames_never(self):
        for is_i, poll in ((True, True), (False, False)):
            with self.subTest(is_i=is_i, poll=poll):
                f = AxipIDupeFilter()
                f.remember(PEER, self.raw, 10, 1.0)
                self.assertFalse(f.is_copy(PEER, self.raw, is_i, poll, 10, 1.1))

    def test_link_decides(self):
        """ a copy the link would not take as new (N(S) != V(R)) passes and keeps the entry (AX-DUPE3); the copy
        it would take is dropped and ends the entry """
        asked, answer = [], [False]
        self.take(100.0, on_copy=lambda frame: asked.append(frame) or answer[0])
        self.assertFalse(self.f.is_copy(PEER, self.raw, True, False, 10, 100.5, frame='F'))
        self.assertEqual((asked, len(self.f), self.f.dropped), (['F'], 1, 0))
        answer[0] = True
        self.assertTrue(self.f.is_copy(PEER, self.raw, True, False, 10, 101.0, frame='G'))
        self.assertEqual((asked, len(self.f), self.f.dropped), (['F', 'G'], 0, 1))

    def test_link_gone_drops(self):
        def gone(_frame):
            raise AttributeError('closed')
        self.take(100.0, on_copy=gone)
        self.assertTrue(self.copy(100.5))

    def test_repeating_content_turns_it_off_for_a_window(self):
        """ the link takes the very bytes we dropped (REJ repeat): new data with the same bytes, filter off for
        this address for one window, then on again """
        self.take(100.0)
        self.assertTrue(self.copy(101.0))
        self.take(101.5)                            # the REJ repeat with the same bytes
        self.assertEqual(self.f.repeating, 1)
        self.take(102.0)
        self.assertFalse(self.copy(102.5))          # off for this address ...
        self.take(102.0, address=('192.0.2.8', 10093))
        self.assertTrue(self.copy(102.5, address=('192.0.2.8', 10093)))      # ... not for others
        self.take(155.0)
        self.assertFalse(self.copy(155.5))          # still off: six windows (rule 3c)
        self.take(162.0)
        self.assertTrue(self.copy(162.5))           # on again

    def test_other_bytes_after_a_drop_keep_it_on(self):
        self.take(100.0)
        self.assertTrue(self.copy(101.0))
        self.take(101.5, raw=raw_frame(ns=2, payload=b'other'))
        self.take(102.0)
        self.assertTrue(self.copy(102.5))
        self.assertEqual(self.f.repeating, 0)

    def test_off(self):
        self.take(100.0, window=0)
        self.assertFalse(self.copy(100.1, window=0))
        self.assertEqual(len(self.f), 0)

    def test_table_limit(self):
        f = AxipIDupeFilter(max_keys=16)
        for n in range(40):
            f.remember(PEER, bytes([n]) * 20, 10, 100.0)
        self.assertLessEqual(len(f), 16)
        self.assertFalse(f.is_copy(PEER, bytes([0]) * 20, True, False, 10, 100.1))     # oldest gone
        self.assertTrue(f.is_copy(PEER, bytes([39]) * 20, True, False, 10, 100.1))


class TestAxipPort(unittest.TestCase):
    def port(self, **cfg):
        from ax25.ax25_ports.ax25Port_AXIP import AXIP
        port = AXIP.__new__(AXIP)
        port.port_id = 3
        port._port_cfg = dict(getNew_port_cfg(), **cfg)
        return port

    def rx(self, port, raw, t, address=PEER, take=True):
        """ the port's check; take: a link takes the frame (the callback ax25Connection calls when V(R) moves) """
        frame = AX25Frame()
        frame.decode_ax25frame(raw)
        buf = SimpleNamespace(raw_data=raw, axip_add=address)
        with mock.patch('ax25.ax25_ports.ax25Port_AXIP.time.monotonic', return_value=t):
            dropped = port._axip_i_copy(frame, buf)
            taken = getattr(frame, 'axip_i_taken', None)
            if take and taken is not None:
                taken()
        return dropped

    def test_factory_off(self):
        """ KOORDINATION>AX25-54: off by default until AX-DUPE1/2 are settled """
        self.assertEqual(getNew_port_cfg()['parm_axip_i_dupe_s'], 0)
        self.assertEqual(axip_dupe.AXIP_I_DUPE_DEFAULT_S, 0)
        port = self.port()
        raw = raw_frame()
        self.assertEqual([self.rx(port, raw, t) for t in (1.0, 1.1)], [False, False])

    def test_counter(self):
        port = self.port(parm_axip_i_dupe_s=10)
        raw = raw_frame()
        self.assertEqual([self.rx(port, raw, t, take=False) for t in (50.0, 50.1)], [False, False])   # MUSS 1
        self.assertEqual([self.rx(port, raw, t) for t in (51.0, 51.1, 53.0)], [False, True, False])
        # 53.0 takes the bytes dropped at 51.1: new data with the same bytes, the filter goes off (rule 3c)
        self.assertEqual(port.axip_rx_counters(), dict(i_dupes=1, repeating=1))

    def test_port_key_and_off(self):
        port = self.port(parm_axip_i_dupe_s=0)
        raw = raw_frame()
        self.assertEqual([self.rx(port, raw, t) for t in (1.0, 1.1)], [False, False])
        port = self.port(parm_axip_i_dupe_s=2)
        self.assertEqual([self.rx(port, raw, t) for t in (1.0, 3.5)], [False, False])
        port = self.port(parm_axip_i_dupe_s='kaputt')
        self.assertEqual([self.rx(port, raw, t) for t in (1.0, 9.0)], [False, False])   # factory: off

    def test_sabm_copy(self):
        """ AX-DUPE2: a SABM is filtered like an I frame (its P bit does not count) """
        port = self.port(parm_axip_i_dupe_s=10)
        raw = raw_frame('SABM', pf=True)
        self.assertEqual([self.rx(port, raw, t) for t in (1.0, 4.0, 5.0)], [False, True, False])

    def test_p_bit_and_ui_pass(self):
        port = self.port(parm_axip_i_dupe_s=10)
        for raw in (raw_frame(pf=True), raw_frame('UI'), raw_frame('RR')):
            with self.subTest(raw=raw):
                self.assertEqual([self.rx(port, raw, t) for t in (1.0, 1.1)], [False, False])

    def test_schema(self):
        from cfg import cfg_schema
        entry = cfg_schema.find('port_cfgs.0.parm_axip_i_dupe_s')
        self.assertEqual((entry['type'], entry['range']), ('int', (0, 60)))


class AxipSim(two.Sim):
    """ two real links (test_ax25_l2_two_station_sim); B receives through the real AXIP port check """

    def __init__(self, window=10, **kw):
        super().__init__(**kw)
        from ax25.ax25_ports.ax25Port_AXIP import AXIP
        self.port = AXIP.__new__(AXIP)
        self.port.port_id = 3
        self.port._port_cfg = dict(getNew_port_cfg(), parm_axip_i_dupe_s=window)
        self._patches.append(mock.patch('ax25.ax25_ports.ax25Port_AXIP.time',
                                        SimpleNamespace(monotonic=self.clock.time)))
        self.rx_hook = self._port_rx
        self.i_to_b = []            # raw I frames A sent to B, in order
        self.to_b = []              # every raw frame A sent to B

    def _port_tx(self, src, conn, dst):
        """ like the real port: N(R) = V(R) at transmission (AX25Port._nr_at_tx); the base sim sends as built """
        if self.clock.now >= conn.t2:
            from ax25.ax25_ports.ax25Port import AX25Port
            for frame in list(conn.tx_buf_ctl) + list(conn.tx_buf_2send):
                AX25Port._nr_at_tx(conn, frame)
        super()._port_tx(src, conn, dst)

    def _port_rx(self, dst, frame, raw):
        if dst != 'B':
            return True
        self.to_b.append(raw)
        if i_frame_poll(raw)[0]:
            self.i_to_b.append(raw)
        return not self.port._axip_i_copy(frame, SimpleNamespace(raw_data=raw, axip_add=PEER))

    def inject(self, raw):
        """ a late IP copy for B, delivered on the next step """
        self.chan.queue.append((self.tick, 'B', raw))

    def connect(self, test):
        test.assertTrue(self.run_until(lambda: self.b is not None and self.a.l3_state_id == 5
                                       and self.b.l3_state_id == 5))

    def polls_of_a(self):
        return [m for m in self.chan.mon('A') if m.startswith(('I', 'RR')) and '+' in m]


def _lines(n, start=0):
    return b''.join(b'line %05d ' % i + bytes(53) for i in range(start, start + n))     # 64 bytes, all different


class TestLinks(unittest.TestCase):
    def test_late_copy_after_wrap_dropped(self):
        """ the danger itself: a copy of N(S) 0 comes when V(R) is 0 again (modulo 8): with the filter the data
        stays right, without it the old line is taken as new data """
        for window, right in ((10, True), (0, False)):
            with self.subTest(window=window), AxipSim(window=window, maxframe=7, paclen=64) as sim:
                sim.connect(self)
                first = _lines(8)
                sim.a.tx_raw += first
                self.assertTrue(sim.run_until(lambda: len(sim.b.rx_data) == len(first) and not sim.a.tx_buf_unACK))
                self.assertEqual(sim.b.vr, 0)
                sim.inject(sim.i_to_b[0])               # late copy of 'line 00000'
                for _n in range(3):
                    sim.step()
                more = _lines(4, start=8)
                sim.a.tx_raw += more
                self.assertTrue(sim.run_until(lambda: not sim.a.tx_buf_unACK and not sim.a.tx_raw))
                for _n in range(30):
                    sim.step()
                self.assertEqual(bytes(sim.b.rx_data) == first + more, right)
                self.assertEqual(sim.port.axip_rx_counters()['i_dupes'], 1 if right else 0)

    def test_passed_copy_keeps_the_entry(self):
        """ AX-DUPE3 (Testwache): a copy that comes while N(S) is behind V(R) passes (L2 ignores it); a second copy of
        the same frame after the wrap (N(S) = V(R)) is still dropped """
        with AxipSim(window=10, maxframe=7, paclen=64) as sim:
            sim.connect(self)
            first = _lines(4)
            sim.a.tx_raw += first
            self.assertTrue(sim.run_until(lambda: len(sim.b.rx_data) == len(first) and not sim.a.tx_buf_unACK))
            sim.inject(sim.i_to_b[0])                   # N(S) 0, V(R) 4: passes, ignored
            for _n in range(3):
                sim.step()
            self.assertEqual(sim.port.axip_rx_counters()['i_dupes'], 0)
            second = _lines(4, start=4)
            sim.a.tx_raw += second
            self.assertTrue(sim.run_until(lambda: len(sim.b.rx_data) == 8 * 64 and not sim.a.tx_buf_unACK))
            self.assertEqual(sim.b.vr, 0)
            sim.inject(sim.i_to_b[0])                   # N(S) 0 = V(R) 0: the danger
            for _n in range(3):
                sim.step()
            more = _lines(3, start=8)
            sim.a.tx_raw += more
            self.assertTrue(sim.run_until(lambda: not sim.a.tx_raw and not sim.a.tx_buf_unACK))
            for _n in range(30):
                sim.step()
            self.assertEqual(bytes(sim.b.rx_data), first + second + more)
            self.assertEqual(sim.port.axip_rx_counters()['i_dupes'], 1)

    def test_late_copy_in_rej_state_dropped(self):
        """ AX-DUPE4 (Testwache): B has sent REJ (S6) and a late copy with N(S) = V(R) comes: dropped, the data
        stays right (the former exception for the REJ states let it through) """
        with AxipSim(window=10, maxframe=7, paclen=64) as sim:
            sim.connect(self)
            first = _lines(8)
            sim.a.tx_raw += first
            self.assertTrue(sim.run_until(lambda: len(sim.b.rx_data) == len(first) and not sim.a.tx_buf_unACK))
            self.assertEqual(sim.b.vr, 0)
            sim.inject(sim.i_to_b[3])                   # N(S) 3, V(R) 0: out of sequence -> REJ, S6
            sim.step()
            self.assertEqual(sim.b.l3_state_id, 6)
            sim.inject(sim.i_to_b[0])                   # N(S) 0 = V(R) 0 while in S6
            sim.step()
            more = _lines(3, start=8)
            sim.a.tx_raw += more
            self.assertTrue(sim.run_until(lambda: not sim.a.tx_raw and not sim.a.tx_buf_unACK))
            for _n in range(30):
                sim.step()
            self.assertEqual(bytes(sim.b.rx_data), first + more)
            self.assertEqual(sim.port.axip_rx_counters()['i_dupes'], 1)

    def test_late_sabm_copy(self):
        """ AX-DUPE2: a SABM copy 3 s late while data flows: with the filter the link runs on and the data is
        right, without it the link is reset and data comes twice """
        for window, right in ((10, True), (0, False)):
            with self.subTest(window=window), AxipSim(window=window, maxframe=7, paclen=64) as sim:
                sim.connect(self)
                sabm = sim.to_b[0]
                self.assertTrue(sabm_frame(sabm))
                data = _lines(40)
                sim.a.tx_raw += data
                for _n in range(28):            # 3 s after the connect
                    sim.step()
                self.assertTrue(0 < len(sim.b.rx_data) < len(data))
                sim.inject(sabm)
                sim.run_until(lambda: not sim.a.tx_raw and not sim.a.tx_buf_unACK, max_ticks=5000)
                for _n in range(30):
                    sim.step()
                self.assertEqual(bytes(sim.b.rx_data) == data, right)

    def test_rej_repeat_after_loss_is_taken(self):
        """ MUSS 1: frame 1 lost, frame 2 comes out of sequence (not taken, not remembered); its REJ repeat with
        the same bytes is taken, no T1 poll """
        lost = []

        def drop(src, conf, n):
            if src == 'A' and conf['ctl_flag'] == 'I' and conf['ctl_ns'] == 1 and not lost:
                lost.append(n)
                return True
            return False
        with AxipSim(drop=drop, maxframe=7, paclen=64) as sim:
            sim.connect(self)
            data = bytes(64 * 6)                    # zero blocks: N(R) of A stays 0, repeats are byte-equal
            sim.a.tx_raw += data
            self.assertTrue(sim.run_until(lambda: len(sim.b.rx_data) == len(data) and not sim.a.tx_buf_unACK,
                                          max_ticks=2000))
            self.assertEqual(bytes(sim.b.rx_data), data)
            self.assertEqual(sim.port.axip_rx_counters()['i_dupes'], 0)
            self.assertEqual(sim.polls_of_a(), [])

    def test_own_rnr_then_rr(self):
        with AxipSim(maxframe=7, paclen=64) as sim:
            sim.connect(self)
            data = bytes(64 * 20)
            sim.a.tx_raw += data
            for _n in range(6):
                sim.step()
            sim.b.set_RNR()
            for _n in range(60):
                sim.step()
            sim.b.unset_RNR()
            self.assertTrue(sim.run_until(lambda: len(sim.b.rx_data) == len(data) and not sim.a.tx_buf_unACK,
                                          max_ticks=5000))
            self.assertEqual(bytes(sim.b.rx_data), data)

    def _loss_run(self, data, window, seed):
        rnd = random.Random(seed)
        with AxipSim(window=window, drop=lambda src, conf, n: rnd.random() < 0.05, maxframe=7, paclen=64) as sim:
            sim.connect(self)
            start = sim.tick
            sim.a.tx_raw += data
            self.assertTrue(sim.run_until(lambda: len(sim.b.rx_data) >= len(data) and not sim.a.tx_buf_unACK,
                                          max_ticks=60000))
            self.assertEqual(bytes(sim.b.rx_data), data)
            return sim.tick - start, sim.port.axip_rx_counters()['i_dupes']

    def test_loss_without_copies(self):
        """ AX-DUPE1 (Testwache): 5 % loss, no IP copies, modulo 8. Text: no drop, exactly as fast as without the
        filter; zero blocks (repeats after REJ byte-equal to the round before): less than 30 % slower """
        for seed in range(3):
            with self.subTest(seed=seed):
                self.assertEqual(self._loss_run(_lines(150), 10, seed), self._loss_run(_lines(150), 0, seed))
        zero = bytes(64 * 150)
        off = sum(self._loss_run(zero, 0, seed)[0] for seed in range(6))
        on = sum(self._loss_run(zero, 10, seed)[0] for seed in range(6))
        self.assertLess(on, off * 1.3)

    def test_zero_blocks_modulo_8_no_standstill(self):
        """ MUSS 2: a one-way transfer of zero blocks, modulo 8: every 8 frames the same bytes as new data. Data
        complete, one REJ per wrong drop, no T1 poll, hardly slower than without the filter """
        data = bytes(64 * 120)

        def run(window):
            with AxipSim(window=window, maxframe=7, paclen=64) as sim:
                sim.connect(self)
                start = sim.tick
                sim.a.tx_raw += data
                self.assertTrue(sim.run_until(lambda: len(sim.b.rx_data) == len(data) and not sim.a.tx_buf_unACK,
                                              max_ticks=20000))
                self.assertEqual(bytes(sim.b.rx_data), data)
                rej = sum(m.startswith('REJ') for m in sim.chan.mon('B'))
                return sim.tick - start, sim.port.axip_rx_counters()['i_dupes'], rej, sim.polls_of_a()
        ticks_off, drops_off, _rej, _polls = run(0)
        ticks, drops, rej, polls = run(10)
        self.assertEqual(drops_off, 0)
        self.assertEqual(polls, [])
        self.assertLessEqual(rej, drops)
        self.assertLessEqual(drops, 4)              # one per window of 10 s at most, the transfer takes ~30 s
        self.assertLess(ticks, ticks_off * 1.3)


if __name__ == '__main__':
    unittest.main()
