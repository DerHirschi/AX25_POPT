"""
DEV-Testwache R53, against doc/protokolle/AX25_PEER_RESET.md 2a with 2 and 3 (written from the spec, not from the
tests of DEV-AX25). The live pattern (anonymised): 3 SABM per bundle, 2.4 s apart, a bundle every 2 minutes, our
data open. With 2a the 2nd and 3rd SABM of a bundle get UA only (2a, third bullet).

- the first SABM of a bundle: UA + one I frame with P (careful restart, 2); the 2nd/3rd: UA only, V(S), V(R),
  the open frames, the careful restart and the counters stay
- DISC exactly at the first SABM of the 4th bundle (3.5); the repeats never count (2a)
- 2.99 s: repeat; 3.0 s: reset (2a "less than 3 s"); SABM after SABME and SABME after SABM (2a "the same kind")
- own busy: UA then RNR (2a); no NET/ROM reset event for a repeat (2a)
- a chain of SABMs less than 3 s apart for longer than the bundle limit (3.2: "the next SABM after that starts a new
  bundle even with shorter gaps")

A real PoPT link (virtual clock) of tests/test_proto_r53_peer_reset_burst (helpers only, with settle_s=0: the times
here count from the connect SABM; rule 2a is on). Calls MD1AAA own station, MD1BBB the peer.
"""
import logging
import unittest
from unittest import mock

import cli  # noqa: F401  (import order)
from tests.test_proto_r53_peer_reset_burst import flags, i_frames, loaded, mk, sabm, up

# spec values; deliberately not imported from the code
REPEAT_S = 3.0          # 2a
BUNDLE_S = 30.0         # 3.2
BUNDLE_MAX_S = 60.0     # 3.2
BUNDLES_MAX = 3         # 3.5
PEER_T1 = 2.4           # live
BUNDLE_EVERY = 120.0    # live
FIRST = 10.0            # first bundle: well after the connect SABM at 0


def setUpModule():
    logging.disable(logging.CRITICAL)


def tearDownModule():
    logging.disable(logging.NOTSET)


def sabm_at(link, t, modulo=8, settle=0.3):
    """ run to t, the peer's SABM(E) at exactly t; returns what we sent in the next settle s (T1 polls left out) """
    link.run(t)
    n = len(link.out)
    link.at(t, sabm(modulo))
    link.run(t + settle)
    return [f for f in flags(link, n) if f != 'RR']


def snapshot(c):
    return (c.vs, c.vr, sorted(c.tx_buf_unACK), bool(c.__dict__.get('_peer_reset_slow')),
            c.__dict__.get('_peer_reset_bundles', 0))


class TestLiveBundle(unittest.TestCase):

    def test_first_resets_second_and_third_ua_only(self):
        link, _k = loaded(self, settle_s=0)
        first = sabm_at(link, FIRST)
        self.assertEqual(first, ['UA', 'I'])
        self.assertTrue(i_frames(link)[-1][4], 'careful restart: P')
        state = snapshot(link.c)
        self.assertEqual(state[0], 1)                       # one frame out, N(S) 0
        self.assertTrue(state[3])
        for j in (1, 2):
            with self.subTest(sabm=j + 1):
                out = sabm_at(link, FIRST + j * PEER_T1)
                self.assertEqual(out, ['UA'], 'repeat: UA only, no I frame, no requeue')
                self.assertEqual(snapshot(link.c), state, 'numbers, open frames, careful restart, count stay')

    def test_no_second_i_frame_until_the_ack(self):
        """ k = 1 stays after the repeats: nothing but N(S) 0 (and polls) until the peer acknowledges """
        link, _k = loaded(self, settle_s=0)
        n = len(link.out)
        for j in range(3):
            sabm_at(link, FIRST + j * PEER_T1)
        link.run(FIRST + 60)
        self.assertEqual({o[2] for o in i_frames(link, n)}, {0})
        self.assertEqual(len(link.c.tx_buf_unACK), 1)
        # the acknowledgement ends the careful restart: the normal window again
        link.after(2.0, [(0.0, mk('RR', nr=1, pf=True))])
        self.assertFalse(link.c.__dict__.get('_peer_reset_slow'))
        self.assertGreater(len(link.c.tx_buf_unACK), 1)

    def test_disc_at_the_first_sabm_of_the_fourth_bundle(self):
        link, _k = loaded(self, settle_s=0)
        for b in range(BUNDLES_MAX):
            t = FIRST + b * BUNDLE_EVERY
            with self.subTest(bundle=b + 1):
                self.assertEqual(sabm_at(link, t), ['UA', 'I'])
                self.assertEqual(sabm_at(link, t + PEER_T1), ['UA'])
                self.assertEqual(sabm_at(link, t + 2 * PEER_T1), ['UA'])
                self.assertEqual(link.c._peer_reset_bundles, b + 1)
        out = sabm_at(link, FIRST + BUNDLES_MAX * BUNDLE_EVERY)
        self.assertEqual(out, ['DISC'])
        self.assertEqual(link.c.l3_state_id, 4)
        self.assertEqual(link.c.l2_end_cause, 'peer resets without progress')

    def test_repeats_do_not_count_on_an_idle_link_either(self):
        link = up(self, settle_s=0)
        for j in range(3):
            sabm_at(link, FIRST + j * PEER_T1)
        self.assertEqual(link.c.__dict__.get('_peer_reset_bundles', 0), 0)


class TestBoundary(unittest.TestCase):

    def test_2_99_repeat_3_0_reset(self):
        for dt, want in ((2.99, ['UA']), (REPEAT_S, ['UA', 'I'])):
            with self.subTest(dt=dt):
                link, _k = loaded(self, settle_s=0)
                self.assertEqual(sabm_at(link, FIRST), ['UA', 'I'])
                link.c.tx_buf_unACK.clear()                 # pretend acknowledged: a reset shows as a new I N(S) 0
                link.c._peer_reset_slow = False
                vs = link.c.vs
                out = sabm_at(link, FIRST + dt)
                self.assertEqual(out[:len(want)], want)
                self.assertEqual(link.c.vs, vs if dt < REPEAT_S else 1)

    def test_measured_from_the_connect_sabm(self):
        """ 2a: "also the one that set the link up" """
        link, _k = loaded(self, settle_s=0)
        self.assertEqual(sabm_at(link, 2.5), ['UA'])
        self.assertEqual(link.c.vs, 7)

    def test_sabm_after_sabme_is_a_reset(self):
        """ 2a: "(the same kind ...)": SABM 1 s after the connect SABME resets (modulo 8) """
        link, _k = loaded(self, settle_s=0, modulo=128, paclen=128)
        out = sabm_at(link, 1.0, modulo=8)
        self.assertEqual(out, ['UA', 'I'])
        self.assertEqual((link.c.modulo, link.c.vs), (8, 1))

    def test_sabme_after_sabm_is_a_reset(self):
        link, _k = loaded(self, settle_s=0)
        out = sabm_at(link, 1.0, modulo=128)
        self.assertEqual(out, ['UA', 'I'])
        self.assertEqual((link.c.modulo, link.c.vs), (128, 1))

    def test_sabme_repeat(self):
        link, k = loaded(self, settle_s=0, modulo=128, paclen=128)
        out = sabm_at(link, 1.0, modulo=128)
        self.assertEqual(out, ['UA'])
        self.assertEqual((link.c.modulo, link.c.vs), (128, k))


class TestSideEffects(unittest.TestCase):

    def test_busy_ua_then_rnr(self):
        link, _k = loaded(self, settle_s=0)
        link.c.is_RNR = True
        out = sabm_at(link, 1.0)
        self.assertEqual(out[:2], ['UA', 'RNR'])
        self.assertNotIn('I', out)

    def test_one_ua_while_one_waits(self):
        """ 2 copies in the same instant (port round): one UA (commit: "no second UA while one waits") """
        link, _k = loaded(self, settle_s=0)
        link.run(1.0)
        n = len(link.out)
        link.clock.now = link.t0 + 1.0
        link.c.handle_rx(sabm())
        link.c.handle_rx(sabm())
        link._flush()
        self.assertEqual(flags(link, n).count('UA'), 1)

    def test_no_netrom_reset_event_for_a_repeat(self):
        link, _k = loaded(self, settle_s=0)
        link.c.l3_link = mock.Mock()
        sabm_at(link, FIRST)
        self.assertEqual(link.c.l3_link.on_l3_link_reset.call_count, 1)
        sabm_at(link, FIRST + PEER_T1)
        self.assertEqual(link.c.l3_link.on_l3_link_reset.call_count, 1)


class TestChain(unittest.TestCase):
    """ a peer stuck in its connect loop, SABM every 2.4 s without end, our data open (no answer to our polls).
        3.2: a bundle lasts at most 60 s from its first SABM, "the next SABM after that starts a new bundle even
        with shorter gaps"; 3.5: DISC at the 4th bundle - about 3 x 60 s after the first. With 2a every SABM of
        the chain is a repeat of the one before (measured from the LAST SABM of the peer) and never reaches 3 """

    def test_chain_still_ends(self):
        link, _k = loaded(self, settle_s=0)
        t = FIRST
        while t < FIRST + (BUNDLES_MAX + 1) * BUNDLE_MAX_S + 10 and link.c.l3_state_id >= 5:
            sabm_at(link, t, settle=0.05)
            t += PEER_T1
        self.assertEqual(link.c.l3_state_id, 4, f'bundles {link.c.__dict__.get("_peer_reset_bundles")}, '
                                                 f'no DISC after {t - FIRST:.0f} s of SABM every {PEER_T1} s')

    def test_chain_with_a_normal_n2(self):
        """ N2 10: nothing ends the chain either - the repeats change nothing, and every frame of the peer (also
            a SABM copy) renews the poll budget (rx_frame_count) """
        link, _k = loaded(self, settle_s=0, n2=10)
        t = FIRST
        while t < FIRST + 900 and link.c.l3_state_id >= 5:
            sabm_at(link, t, settle=0.05)
            t += PEER_T1
        self.assertLess(link.c.l3_state_id, 5, f'still up (state {link.c.l3_state_id}) after {t - FIRST:.0f} s, '
                                               f'bundles {link.c.__dict__.get("_peer_reset_bundles")}')

    def test_pause_after_repeats(self):
        """ Ist-Verhalten (spec question): SABM, repeats at +2.4/+4.8, next SABM 27 s after the last repeat (31.8 s
            after the first). 3.2 "less than 30 s after the previous one: same bundle" - with 2a the gap counts from
            the first SABM of the bundle (repeats do not reach 3): a new bundle """
        link, _k = loaded(self, settle_s=0)
        for j in range(3):
            sabm_at(link, FIRST + j * PEER_T1)
        out = sabm_at(link, FIRST + 2 * PEER_T1 + 27.0)
        self.assertEqual(out, ['UA', 'I'])
        self.assertEqual(link.c._peer_reset_bundles, 2)


if __name__ == '__main__':
    unittest.main()
