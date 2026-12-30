"""
PRIO 198 burst guard of T1 on modulo 8 radio links - independent protocol tests of DEV-Testwache from the spec only
(doc/protokolle/AX25_POLL_BURST_SCHUTZ.md, 92ade9a77; KOORDINATION>TESTWACHE-188), not from DEV-AX25's tests.

Spec 2: on a half duplex radio link with keying (our Kiss TXD > 0), modulo 8 and no TX confirmation, every T1 start
after new I frames takes at least
    our block on air (n I frames, one TXD + tail) + max(our TXD, 0.5 s) + max(our T2, 3 s) + air(RR).
Unchanged: AXIP, full duplex, KISS F-duplex, TXD 0, a higher parm_T1_min, timer recovery; with a TX confirmation
the confirmation rule (T1 from the end of transmission). Spec 3: factory 1200 Bd 160/3 bit for bit unchanged.
Spec 4 (test C): 1200 Bd, PacLen 256, MaxFrame 7, TXD 30 / tail 15: no poll and no repeated I frame before the end
of our block + 0.5 s + 3 s + air(RR); the peer's RR arrives in time, N2 stays 0.

The air time is computed here from the spec's own terms (bytes + 4, 8 bits, 10 % flags/stuffing, as
estimate_airtime documents), with the octets PoPT really sent. The real state machine with a virtual clock: the
link helper of the FBB replay (tests/test_ax25_fbb_live_2212._Link). Calls MD<n>xxx.
"""
import unittest

import cli  # noqa: F401  (import order)
from tests.test_ax25_fbb_live_2212 import _Link, _frame, setUpModule, tearDownModule  # noqa: F401

PEER_TXD_MIN_S = 0.5
PEER_T2_S = 3.0
RR_OCTETS = 15              # address (2 calls) + control, no via: a short S frame
TOL = 0.06                  # one tick of the link helper (0.05 s) plus rounding


def air(octets, baud, txd_ms=0.0, tail_ms=0.0) -> float:
    """ spec terms: (TXD + tail) once, then per frame (octets + 4) * 8 bit * 1.1 / baud """
    return (txd_ms + tail_ms) / 1000 + sum((o + 4) * 8 * 1.1 / baud for o in octets)


class Base(unittest.TestCase):
    def link(self, baud=1200, paclen=256, maxframe=7, txd=30, tail=15, port_typ='KISSSER', **cfg):
        cfg.setdefault('parm_PortTyp', port_typ)
        cfg.setdefault('parm_tx_confirm', 'off')
        lk = _Link(port_typ=port_typ, baud=baud, vias=0, txd=txd, tail=tail, paclen=paclen, **cfg)
        lk.c.parm_MaxFrame = maxframe
        lk.c.parm_MaxFrameAuto = False
        self.addCleanup(lk.stop)
        return lk

    @staticmethod
    def send_block(lk, nbytes, n_expected, limit=5.0):
        """ connect, queue nbytes, run until n_expected I frames left; -> (time of the last one, its T1 duration) """
        lk.connect_and_send(nbytes)
        t = 0.0
        while len(lk.sent('I')) < n_expected and t < limit:
            t += 0.05
            lk.run(lk.now() + 0.05)
        i_frames = lk.sent('I')
        assert len(i_frames) == n_expected, (len(i_frames), n_expected)
        t_last = i_frames[-1][0]
        return t_last, round(lk.c.t1 - lk.t0 - t_last, 3)

    def t1_after(self, nbytes, n, **kw):
        lk = self.link(**kw)
        return self.send_block(lk, nbytes, n)[1]

    @staticmethod
    def guard(lk, txd_ms, tail_ms, baud):
        """ the spec's floor from the frames PoPT sent (our T2 counted as 3 s, the spec's minimum) """
        octets = [o[6] for o in lk.sent('I')]
        return (air(octets, baud, txd_ms, tail_ms) + max(txd_ms / 1000, PEER_TXD_MIN_S) + PEER_T2_S
                + air([RR_OCTETS], baud))


class TestC_BpqTrap(Base):
    """ spec 4: 1200 Bd, 256 / 7, TXD 30 / tail 15 (KISS units of 10 ms), modulo 8, no TX confirmation """

    def test_t1_at_least_the_guard(self):
        lk = self.link()
        t_last, dur = self.send_block(lk, 7 * 256, 7)
        need = self.guard(lk, 300, 150, 1200)
        self.assertGreaterEqual(dur + TOL, need, f'T1 {dur:.2f} s < block + peer TXD + T2 + RR {need:.2f} s '
                                f'(I frames {[(o[0], o[6]) for o in lk.sent("I")]})')
        self.assertGreater(need, 17.5)              # spec table: 18.3 s

    def test_no_poll_inside_the_answer_and_rr_in_time(self):
        lk = self.link()
        t_last, _dur = self.send_block(lk, 7 * 256, 7)
        octets = [o[6] for o in lk.sent('I')]
        block = air(octets, 1200, 300, 150)
        answer_at = t_last + block + PEER_TXD_MIN_S + PEER_T2_S + air([RR_OCTETS], 1200)
        n_i = len(lk.sent('I'))
        lk.run(answer_at - 0.05)
        polls = [o for o in lk.sent('RR') + lk.sent('RNR') if o[4]]
        self.assertEqual(polls, [], f'poll before the peer could answer ({answer_at:.2f} s)')
        self.assertEqual(len(lk.sent('I')), n_i, 'I frame repeated inside the answer time')
        lk.run(answer_at + 0.5, [(answer_at, _frame('RR', nr=7, pf=False, cmd=False))])
        self.assertEqual(lk.c.n2, 0)
        self.assertEqual(len(lk.c.tx_buf_unACK), 0)
        lk.run(answer_at + 8)
        self.assertEqual([o for o in lk.sent('RR') + lk.sent('RNR') if o[4]], [], 'poll after the RR came')


class TestUnchanged(Base):
    """ spec 2/3: where the guard does not apply, T1 after a block of 7 x 256 is the T1 of today - the same as after
        one short frame (today's T1 depends on IRTT only, not on the block) """

    def same(self, **kw):
        short = self.t1_after(20, 1, **kw)
        block = self.t1_after(7 * 256, 7, **kw)
        self.assertEqual(block, short, kw)
        return block

    def test_factory_1200_160_3_bit_for_bit(self):
        """ spec 3: 1200 Bd factory (160 / 3): guard 8.0 s < T1 9.7 s - not one bit changed """
        short = self.t1_after(20, 1, paclen=160, maxframe=3)
        block = self.t1_after(3 * 160, 3, paclen=160, maxframe=3)
        self.assertEqual(block, short)
        self.assertGreater(block, 8.0)

    def test_axip(self):
        self.same(port_typ='AXIP')

    def test_full_duplex(self):
        self.same(parm_full_duplex=True)

    def test_kiss_f_duplex(self):
        self.same(parm_kiss_F_Duplex=1)

    def test_txd_0(self):
        self.same(txd=0)

    def test_higher_t1_min(self):
        dur = self.same(parm_T1_min=30000)
        self.assertGreaterEqual(dur, 30.0 - TOL)

    def test_guard_only_lengthens(self):
        """ the radio block's T1 is never below today's T1 """
        self.assertGreaterEqual(self.t1_after(7 * 256, 7), self.t1_after(20, 1))


class TestTimerRecovery(Base):
    """ spec 2: a poll in timer recovery restarts T1 as today - not with the block floor """

    def first_recovery_t1(self, **kw):
        lk = self.link(**kw)
        self.send_block(lk, 7 * 256, 7)
        t = lk.now()
        while not [o for o in lk.sent('RR') if o[4]] and t < 60:
            t += 0.5
            lk.run(t)
        polls = [o for o in lk.sent('RR') if o[4]]
        self.assertTrue(polls, 'no poll without an answer')
        return round(lk.c.t1 - lk.t0 - polls[0][0], 3), lk.c.n2

    def test_recovery_t1_not_the_block_floor(self):
        rec, n2 = self.first_recovery_t1()
        lk = self.link()
        self.send_block(lk, 7 * 256, 7)
        floor = self.guard(lk, 300, 150, 1200)
        self.assertGreaterEqual(n2, 1)
        self.assertLess(rec, floor, f'recovery T1 {rec:.2f} s carries the block floor {floor:.2f} s')

    def test_recovery_t1_is_todays(self):
        """ the first recovery T1 is today's T1 of this link (that after one short frame); TXD 0 is no comparison:
            TXD enters IRTT """
        rec, n2 = self.first_recovery_t1()
        today = self.t1_after(20, 1)
        self.assertEqual(n2, 1)
        self.assertAlmostEqual(rec, today, delta=TOL)


class TestTxConfirmation(Base):
    """ spec 2.3: when a confirmation arrives, T1 runs from the end of transmission as today (R41) """

    def test_confirmation_wins(self):
        import itertools
        lk = self.link(parm_tx_confirm='ptt')
        ids = itertools.count(1)
        taken = []
        flush = lk._flush

        def tagging_flush():
            c = lk.c
            if not c.closed and lk.clock.now >= c.t2:
                for f in list(c.tx_buf_ctl) + list(c.tx_buf_2send):
                    f.tx_frame_id = next(ids)
                    taken.append((f.tx_frame_id, f))
            flush()
        lk._flush = tagging_flush
        self.send_block(lk, 7 * 256, 7)
        last_i = [fid for fid, f in taken if f.ctl_byte.flag == 'I'][-1]
        short = self.t1_after(20, 1)
        t_end = lk.clock.now + 2.0
        lk.c.on_frame_transmitted(last_i, t_end, 'ptt')
        self.assertAlmostEqual(lk.c.t1 - t_end, short, delta=TOL,
                               msg='with a confirmation T1 = end of transmission + T1 of today')


if __name__ == '__main__':
    unittest.main()
