"""
R50 (KOORDINATION>AX25-78, doc/protokolle/foreign_protocols_ax25.md L11): automatic T2 on a radio port with a
reserve for a peer keying each frame anew, and stage 2: a gap of the peer's burst longer than T2 raises T2 of the
link. Real AX25Conn and AX25Port of D (tests/node_e2e_sim.py, simulated clock); the frames of A are written
straight into D's port (A's own link never sees D's answers), D's port loop runs by hand and its TX is recorded.
"""
import logging
import unittest
from unittest import mock

from node_e2e_sim import NodeSim, TICK
from portgroup_sim import decode

from ax25.ax25_l3 import ax25Connection
from tests.log_assert import assert_no_logs


def _sim(test, baud=1200):
    sim = NodeSim(mode='node', baud=baud)
    test.addCleanup(sim.close)
    test.assertTrue(sim.run_until(sim.a_up, max_s=60))
    sim.run_for(5)
    port = sim.ports[0]
    conn = next(iter(port.connections.values()))
    return sim, port, conn


def _setup(conn, baud=1200, paclen=160, txd=30, tail=15, slot=40, **cfg):
    values = dict(parm_T2_auto=True, parm_kiss_Slot=slot)
    values.update(cfg)
    conn._port_cfg.update(values)
    conn._parm_baud = baud
    conn.parm_PacLen = paclen
    conn._parm_Kiss_TXD = txd
    conn._parm_Kiss_Tail = tail
    conn.__dict__.pop('_t2_learned', None)
    conn.__dict__.pop('_t2_measured', None)
    conn.calc_irtt()


class TestFormula(unittest.TestCase):
    """ section 2 of the proposal: air time with bit stuffing + 50 ms + min(TXD + tail + slot, 1 s) """

    def setUp(self):
        _sim_, _port, self.conn = _sim(self)
        self.conn.via_calls = []

    def _t2(self, **kw):
        _setup(self.conn, **kw)
        return float(self.conn._parm_T2)

    def test_1200_factory(self):
        self.assertAlmostEqual(self._t2(), 2.22, places=2)          # before R50: 1.62 s

    def test_1200_paclen_256(self):
        self.assertAlmostEqual(self._t2(paclen=256), 2.92, places=2)

    def test_9600_short_txd(self):
        self.assertAlmostEqual(self._t2(baud=9600, paclen=256, txd=10, tail=2, slot=10), 0.52, places=2)

    def test_reserve_at_most_1_s(self):
        self.assertAlmostEqual(self._t2(txd=100, tail=50, slot=50), 1.32 + 0.05 + 1.0, places=2)

    def test_no_keying_no_reserve(self):
        self.assertAlmostEqual(self._t2(txd=0, tail=0), 1.32 + 0.05, places=2)       # cable, pty, fast link
        self.assertAlmostEqual(self._t2(parm_kiss_Pers=255), 1.32 + 0.05 + 0.45, places=2)   # no slot
        self.conn._port_cfg['parm_kiss_Pers'] = 80

    def test_digi_in_the_path(self):
        self.conn.via_calls = ['MD3XYZ']
        self.assertAlmostEqual(self._t2(), 2.22 + 7 * 8 * 1.1 / 1200, places=2)

    def test_ports_without_air_keep_the_old_formula(self):
        """ R50-T2-2: INTERN, TELNET, the TNC emulator ... (cfg.port_kind not 'radio') and a radio port type set to
            'ip' get no reserve: the formula of round 49 """
        old = (160 + 16) * 8 / 1200 + 0.45
        for typ in ('INTERN', 'TELNET', 'TNC2-EMU'):
            with self.subTest(typ):
                self.assertAlmostEqual(self._t2(parm_PortTyp=typ), old, places=3)
        self.assertAlmostEqual(self._t2(parm_PortTyp='KISSTCP', parm_port_kind='ip'), old, places=3)
        self.assertAlmostEqual(self._t2(parm_PortTyp='KISSTCP', parm_port_kind='auto'), 2.22, places=2)

    def test_axip_manual_and_full_duplex_unchanged(self):
        with mock.patch.object(self.conn, '_is_axip_link', return_value=True):
            self.assertAlmostEqual(self._t2(), ax25Connection.AXIP_T2_AUTO_MAX, places=3)
        self.assertAlmostEqual(self._t2(parm_T2_auto=False, parm_T2=1500), 1.5, places=3)
        old = (160 + 16) * 8 / 1200 + 0.45                          # the formula up to R49
        self.assertAlmostEqual(self._t2(parm_kiss_F_Duplex=1), old, places=3)
        self.conn._port_cfg['parm_kiss_F_Duplex'] = 0

    def test_t1_block_takes_the_new_t2(self):
        self._t2()
        self.assertGreater(self.conn._t1_block_s(), 2.22)


class _Burst(unittest.TestCase):
    """ A sends I frames to D; the clock runs in ticks, D's port loop by hand, D's TX recorded """

    def setUp(self):
        self.sim, self.port, self.conn = _sim(self)
        self.conn.via_calls = []
        _setup(self.conn)
        self.sent = []
        patcher = mock.patch.object(self.port, 'tx', side_effect=lambda frame: self.sent.append(frame))
        patcher.start()
        self.addCleanup(patcher.stop)
        self.ns = self.sim.a.vs
        self.vr0 = self.conn.vr

    def _i(self, pf=False, ns=None):
        a = self.sim.a
        frame = a._get_new_ax25frame()
        frame.ctl_byte.pf = pf
        frame.ctl_byte.nr = a.vr
        frame.ctl_byte.ns = self.ns if ns is None else ns
        frame.ctl_byte.IcByte()
        frame.pid_byte.text()
        frame.payload = b'x\r'
        frame.encode_ax25frame()
        if ns is None:
            self.ns = (self.ns + 1) % 8
        self.port.rx_handler(decode(bytes(frame.data_bytes)))

    def _run(self, seconds):
        end = self.sim.clock.now + seconds
        while self.sim.clock.now < end:
            self.port._task_Port()
            if self.sim.clock.now > self.port._TXD:
                self.port._tx_handler()
            self.sim.clock.now += TICK

    def _acks(self):
        """ (time handed, N(R)) of D's RR/RNR/REJ and I frames """
        return [int(f.ctl_byte.nr) for f in self.sent if f.ctl_byte.flag in ('RR', 'RNR', 'REJ', 'I')]


class TestBurstWithGaps(_Burst):
    """ section 7 point 2: A keys each frame anew (gap 2.0 s at 1200 Bd, mean of the proposal 2.5 s) """

    def test_one_ack_after_the_burst(self):
        for _ in range(3):
            self._i()
            self._run(2.0)
        self._run(3.0)
        # before R50 (T2 1.62 s): an RR with N(R) = 1 frame after the first gap, then more partial ones
        self.assertEqual(set(self._acks()), {(self.vr0 + 3) % 8})

    def test_one_keying_unchanged(self):
        """ counter check: the gaps of one keying (1.37 s at 1200 Bd / 160) never led to a partial RR """
        for _ in range(3):
            self._i()
            self._run(1.37)
        self._run(3.0)
        self.assertEqual(set(self._acks()), {(self.vr0 + 3) % 8})

    def test_answer_within_3_s_t1_of_the_peer(self):
        """ section 7 point 5: answer handed + RR on air (TXD, tail) before a peer T1 of 3 s """
        self._i()
        start = self.sim.clock.now
        while not self.sent and self.sim.clock.now - start < 5:
            self._run(TICK)
        handed = self.sim.clock.now - start
        self.assertLess(handed + self.conn._airtime(17, txd=True), 3.0)
        self.assertGreater(handed, 2.0)


class TestGapMeasured(_Burst):
    """ section 7 point 3: the next frame of the same burst comes after our RR, too early for a reaction """

    def _gap(self, gap, **kw):
        records = []
        handler = logging.Handler()
        handler.emit = records.append
        log = logging.getLogger(ax25Connection.logger.name)
        log.addHandler(handler)
        self.addCleanup(log.removeHandler, handler)
        old_level = log.level
        log.setLevel(logging.INFO)
        self.addCleanup(log.setLevel, old_level)
        self._i()
        self._run(gap)
        self._i(**kw)
        return [r.getMessage() for r in records if 'next frame of its burst' in r.getMessage()]

    def test_late_frame_of_the_burst_raises_t2(self):
        infos = self._gap(2.6)
        # 1.2 x 2.6 + 0.05 = 3.17 s, capped (R50-T2-1): our answer before a peer T1 of 3 s,
        # 3.0 - 2 x 0.05 - RR on air (TXD 0.3 + 0.154 + tail 0.15) = 2.296 s (full frame + 1.5 s would be 2.82 s)
        self.assertAlmostEqual(self.conn._parm_T2, 3.0 - 0.1 - self.conn._airtime(17, txd=True), places=3)
        self.assertAlmostEqual(self.conn._parm_T2, 2.296, places=2)
        self.assertEqual(len(infos), 1)
        self._run(3.0)
        self._i()
        self._run(3.0)
        self.assertEqual(len(infos), 1)                     # one INFO per link
        self.conn.calc_irtt()                               # a new calculation keeps it
        self.assertAlmostEqual(self.conn._parm_T2, 2.296, places=2)

    def test_highest_measured_t2_answer_within_3_s(self):
        """ R50-T2-1: with the highest measured T2 our RR is on air before a peer T1 of 3 s """
        self.assertTrue(self._gap(2.6))                     # sampled, 1.2 x 2.6 s capped
        answer = self.conn._parm_T2 + ax25Connection.T2_LATENCY_S + self.conn._airtime(17, txd=True)
        self.assertLessEqual(answer, 3.0 - ax25Connection.T2_LATENCY_S + 1e-9)

    def test_stage_1_over_the_limit_stays(self):
        """ R50-T2-1: PacLen 256 at 1200 Bd: stage 1 (2.92 s) is already over the limit; it is never lowered
            and nothing is measured above it """
        self.conn.parm_PacLen = 256
        self.conn.calc_irtt()
        self.assertAlmostEqual(self.conn._parm_T2, 2.92, places=2)
        self._gap(3.2)                                      # RR at 2.92 s, frame 0.28 s later: sampled
        self.assertAlmostEqual(self.conn._parm_T2, 2.92, places=2)

    def test_small_gap_below_the_cap(self):
        self.conn._port_cfg['parm_kiss_Slot'] = 0
        self.conn._parm_Kiss_TXD = 20
        self.conn._parm_Kiss_Tail = 5
        self.conn.calc_irtt()                               # T2 1.32 + 0.05 + 0.25 = 1.62 s
        self._gap(1.9)                                      # RR handed at 1.62, frame 0.28 s later
        self.assertAlmostEqual(self.conn._parm_T2, 1.9 * 1.2 + 0.05, delta=0.03)     # gap in ticks of 10 ms

    def test_reaction_to_our_rr_is_no_sample(self):
        infos = self._gap(2.22 + 0.7)                       # 0.7 s after the RR: a reaction is possible
        self.assertAlmostEqual(self.conn._parm_T2, 2.22, places=2)
        self.assertEqual(infos, [])

    def test_frame_with_p_is_no_sample(self):
        with assert_no_logs(self, ax25Connection.logger.name, logging.INFO):
            self._i()
            self._run(2.6)
            self._i(pf=True)
        self.assertAlmostEqual(self.conn._parm_T2, 2.22, places=2)

    def test_frame_out_of_sequence_is_no_sample(self):
        self._i()
        self._run(2.6)
        self._i(ns=(self.ns + 1) % 8)
        self.assertAlmostEqual(self.conn._parm_T2, 2.22, places=2)

    def test_port_without_air_never_measured(self):
        self.conn._port_cfg['parm_PortTyp'] = 'INTERN'
        self.conn.calc_irtt()
        old = float(self.conn._parm_T2)
        self._gap(old + 0.3)
        self.assertAlmostEqual(self.conn._parm_T2, old, places=3)
        self.conn._port_cfg['parm_PortTyp'] = 'KISSTCP'

    def test_manual_t2_never_measured(self):
        self.conn._port_cfg.update(parm_T2_auto=False, parm_T2=1000)
        self.conn.calc_irtt()
        self._gap(1.3)
        self.assertAlmostEqual(self.conn._parm_T2, 1.0, places=3)


class TestLearnedWins(_Burst):
    """ section 7 point 4: a learned T2 (parm_T2_learn, early repeats of the peer) is the upper limit """

    def test_learned_stays(self):
        self.conn._t2_learned = 1.0
        self.conn.calc_irtt()
        self.assertAlmostEqual(self.conn._parm_T2, 1.0, places=3)
        self._i()
        self._run(1.3)
        self._i()
        self.assertAlmostEqual(self.conn._parm_T2, 1.0, places=3)
        self.conn.calc_irtt()
        self.assertAlmostEqual(self.conn._parm_T2, 1.0, places=3)


if __name__ == '__main__':
    unittest.main()
