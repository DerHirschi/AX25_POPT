"""
DEV-Testwache R53, against doc/protokolle/AX25_PEER_RESET.md 3 (give up after resets without progress):
- a SABM less than 30 s after the previous one belongs to the same bundle, only the first SABM of a bundle counts;
  a bundle ends 60 s after its first SABM (Koordination decision 1, 85d0e724d): SABM every 25 s -> DISC at 225 s;
- counted only while frames of ours wait; on an idle link never;
- 3 bundles counted, then the first SABM of a fourth: no UA, no reset, DISC, T1, state 4, WARNING
  'peer resets without progress', l2_end_reason 'failed', l2_end_cause 'peer resets without progress'.
Live pattern: 3 SABM 2.4 s apart, a bundle every 2 minutes, never an acknowledgement.
The DISC is the observable count: no internal counter is read. Gaps are binary-exact (29.75 / 30.0) so the virtual
clock does not round across the border. Calls: MD1AAA own, MD1BBB the peer.
"""
import logging
import unittest

from ax25.ax25_l3 import ax25Connection
from tests.log_assert import assert_no_logs
from tests.test_proto_r53_peer_reset_burst import (BUNDLE_EVERY, BUNDLE_S, BUNDLES_MAX, PEER_T1, flags,  # noqa: F401
                                                   i_frames, loaded, mk, sabm, setUpModule, tearDownModule, up)

CAUSE = 'peer resets without progress'


def bundle(link, start, count=3, gap=PEER_T1, modulo=8):
    """ count SABM from t start, gap apart; after each the cron runs 1 s (the I frame with P goes).
        Returns per SABM the first frame we answered with right away """
    first = []
    for i in range(count):
        n = len(link.out)
        link.at(start + i * gap, sabm(modulo))
        first.append(flags(link, n)[:1])
        if link.c.l3_state_id >= 5:
            link.after(1.0)
    return first


class _Base(unittest.TestCase):
    def logs_on(self):
        logging.disable(logging.NOTSET)
        self.addCleanup(logging.disable, logging.CRITICAL)

    def assert_disc(self, link, n):
        self.assertEqual(flags(link, n), ['DISC'], 'no UA, no I or S frame, only DISC')
        self.assertEqual(link.c.l3_state_id, 4)
        self.assertGreater(link.c.t1, link.clock.now, 'T1 runs for the DISC')
        self.assertEqual(link.c.l2_end_reason, 'failed')
        self.assertEqual(link.c.l2_end_cause, CAUSE)


class TestLivePattern(_Base):

    def test_disc_exactly_at_the_fourth_bundle(self):
        self.logs_on()
        link, _k = loaded(self)
        t = 10.0
        with assert_no_logs(self, ax25Connection.logger, 'WARNING'):
            for b in range(BUNDLES_MAX):
                self.assertEqual(bundle(link, t), [['UA']] * 3, f'bundle {b + 1}: three UA')
                self.assertEqual(link.c.l3_state_id, 5)
                t += BUNDLE_EVERY
        self.assertEqual(flags(link).count('UA'), 1 + 3 * BUNDLES_MAX)
        n = len(link.out)
        with self.assertLogs(ax25Connection.logger, 'WARNING') as cm:
            link.at(t, sabm())
        self.assertEqual(len(cm.output), 1)
        self.assertIn(CAUSE, cm.output[0])
        self.assert_disc(link, n)

    def test_disc_repeated_by_t1_then_ua_ends(self):
        link, _k = loaded(self)
        t = 10.0
        for _b in range(BUNDLES_MAX):
            bundle(link, t)
            t += BUNDLE_EVERY
        n = len(link.out)
        link.at(t, sabm())
        link.after(15.0)
        self.assertEqual(set(flags(link, n)), {'DISC'}, 'nothing but DISC after the give up')
        self.assertEqual(i_frames(link, n), [])
        link.after(1.0, [(0.1, mk('UA', pf=True))])
        self.assertLess(link.c.l3_state_id, 4)

    def test_sabme_bundles_count_the_same(self):
        link, _k = loaded(self, modulo=128, paclen=128)
        t = 10.0
        for _b in range(BUNDLES_MAX):
            self.assertEqual(bundle(link, t, modulo=128), [['UA']] * 3)
            t += BUNDLE_EVERY
        n = len(link.out)
        link.at(t, sabm(128))
        self.assert_disc(link, n)

    def test_mixed_sabm_sabme_one_bundle(self):
        link, _k = loaded(self)
        t = 10.0
        for _b in range(BUNDLES_MAX):
            link.at(t, sabm(8))
            link.after(1.0)
            link.at(t + PEER_T1, sabm(128))
            link.after(1.0)
            link.at(t + 2 * PEER_T1, sabm(8))
            link.after(1.0)
            self.assertEqual(link.c.l3_state_id, 5)
            t += BUNDLE_EVERY
        n = len(link.out)
        link.at(t, sabm(128))
        self.assert_disc(link, n)


class TestBundleBorder(_Base):
    """ 3.2: 'less than 30 s after the previous one' = same bundle; 30 s and more = a new one """

    def three_bundles(self, link):
        t = 10.0
        for _b in range(BUNDLES_MAX):
            bundle(link, t, count=1)
            t += BUNDLE_EVERY
        return t - BUNDLE_EVERY         # time of the last SABM

    def test_just_under_30_s_same_bundle(self):
        link, _k = loaded(self)
        last = self.three_bundles(link)
        n = len(link.out)
        link.at(last + BUNDLE_S - 0.25, sabm())
        self.assertEqual(flags(link, n)[:1], ['UA'])
        self.assertEqual(link.c.l3_state_id, 5)

    def test_exactly_30_s_new_bundle(self):
        link, _k = loaded(self)
        last = self.three_bundles(link)
        n = len(link.out)
        link.at(last + BUNDLE_S, sabm())
        self.assert_disc(link, n)

    def test_29_75_s_steps_end_at_the_60_s_limit(self):
        """ Koordination decision 1 (replaces the old reading 'a chain of 29.75 s steps is one bundle for ever'):
            29.75 s steps stay in the bundle up to 59.5 s after its first SABM; the next step (89.25 s after the
            first) opens the fourth bundle """
        link, _k = loaded(self)
        last = self.three_bundles(link)
        for i in (1, 2):
            n = len(link.out)
            link.at(last + i * (BUNDLE_S - 0.25), sabm())
            self.assertEqual(flags(link, n)[:1], ['UA'], i)
            link.after(1.0)
        n = len(link.out)
        link.at(last + 3 * (BUNDLE_S - 0.25), sabm())
        self.assert_disc(link, n)


class TestBundleLimit60(_Base):
    """ Koordination decision 1 / spec 3.2: a bundle ends after a 30 s pause OR 60 s after its first SABM """

    def chain(self, link, start, gap, stop_at_disc=True, most=40):
        """ SABM from start every gap s until DISC (or most); returns (index of the DISC SABM, its time) """
        for i in range(most):
            t = start + i * gap
            n = len(link.out)
            link.at(t, sabm())
            if link.c.l3_state_id == 4:
                self.assert_disc(link, n)
                return i, t - start
            self.assertEqual(flags(link, n)[:1], ['UA'], f'SABM {i} at +{t - start} s')
            self.assertEqual(link.c.l3_state_id, 5)
            link.after(1.0)
        self.fail(f'no DISC after {most} SABM')

    def all_ua(self, link, times):
        """ SABM at the times (s), each answered by UA; the cron runs in between, never past the next SABM """
        for i, t in enumerate(times):
            n = len(link.out)
            link.at(t, sabm())
            self.assertEqual(flags(link, n)[:1], ['UA'], t)
            self.assertEqual(link.c.l3_state_id, 5)
            if i + 1 < len(times):
                link.after(min(1.0, times[i + 1] - t - 0.1))

    def test_every_25_s_disc_at_the_fourth_bundle_start(self):
        """ bundles begin at 0, 75, 150 s; the SABM at 225 s (first of the fourth) gets the DISC - not at 200 s,
            not at 250 s """
        self.logs_on()
        link, _k = loaded(self)
        with self.assertLogs(ax25Connection.logger, 'WARNING') as cm:
            i, dt = self.chain(link, 10.0, 25.0)
        self.assertEqual((i, dt), (9, 225.0))
        self.assertEqual([CAUSE in o for o in cm.output], [True])

    def test_every_10_s(self):
        """ bundles begin at 0, 60, 120 s (the SABM 60.0 s after the first is a new one); DISC at 180 s """
        link, _k = loaded(self)
        self.assertEqual(self.chain(link, 10.0, 10.0), (18, 180.0))

    def test_every_29_75_s(self):
        """ 0, 29.75, 59.5 one bundle; 89.25 a new one (89.25 - 0 >= 60): bundles at 0, 89.25, 178.5, DISC at
            267.75 """
        link, _k = loaded(self)
        self.assertEqual(self.chain(link, 10.0, 29.75), (9, 267.75))

    def test_every_30_s_each_sabm_a_bundle(self):
        link, _k = loaded(self)
        self.assertEqual(self.chain(link, 10.0, BUNDLE_S), (3, 90.0))

    def three_bundles_then(self, link, offsets):
        """ two counted bundles, then a third whose SABM come at the offsets (s after its first); returns its
            start """
        t = 10.0
        for _b in range(BUNDLES_MAX - 1):
            bundle(link, t, count=1)
            t += BUNDLE_EVERY
        for off in offsets:
            n = len(link.out)
            link.at(t + off, sabm())
            self.assertEqual(flags(link, n)[:1], ['UA'], off)
            link.after(1.0)
        return t

    def test_59_75_s_after_the_first_same_bundle(self):
        link, _k = loaded(self)
        start = self.three_bundles_then(link, (0.0, 20.0, 40.0))
        n = len(link.out)
        link.at(start + 59.75, sabm())                  # gap 19.75 s, 59.75 s after the first: still bundle 3
        self.assertEqual(flags(link, n)[:1], ['UA'])
        self.assertEqual(link.c.l3_state_id, 5)

    def test_exactly_60_s_after_the_first_new_bundle(self):
        link, _k = loaded(self)
        start = self.three_bundles_then(link, (0.0, 20.0, 40.0))
        n = len(link.out)
        link.at(start + 60.0, sabm())                   # gap 20 s, 60.0 s after the first: bundle 4
        self.assert_disc(link, n)

    def test_pause_then_limit(self):
        """ mixed: 0, 25, 50 | 75 (60 s limit) 100 | 130 (30 s pause) 155, 180, 186.9 (56.9 s after 130) |
            190 (60.0 s after 130): the fourth bundle (3.1 s after the SABM before: no repeat, spec 2a) """
        link, _k = loaded(self)
        self.all_ua(link, [10.0 + t for t in (0.0, 25.0, 50.0, 75.0, 100.0, 130.0, 155.0, 180.0, 186.9)])
        n = len(link.out)
        link.at(10.0 + 190.0, sabm())
        self.assert_disc(link, n)

    def test_the_limit_starts_again_after_a_pause(self):
        """ the 60 s run from the first SABM of the bundle, not of an earlier one: 0, 20 | 50 (pause 30) 70, 90,
            106.9 | 110 (60 s after 50; 3.1 s after the SABM before: no repeat, spec 2a) | 140 (pause 30): the
            fourth bundle """
        link, _k = loaded(self)
        self.all_ua(link, [10.0 + t for t in (0.0, 20.0, 50.0, 70.0, 90.0, 106.9, 110.0)])
        n = len(link.out)
        link.at(10.0 + 140.0, sabm())
        self.assert_disc(link, n)

    def test_live_bundles_unchanged(self):
        """ the live pattern (3 SABM 2.4 s apart) is far inside 60 s: still one bundle each """
        link, _k = loaded(self)
        t = 10.0
        for _b in range(BUNDLES_MAX):
            self.assertEqual(bundle(link, t, count=10), [['UA']] * 10)     # 10 x 2.4 s = 21.6 s
            t += BUNDLE_EVERY
        n = len(link.out)
        link.at(t, sabm())
        self.assert_disc(link, n)

    def test_single_sabms_31_s_apart(self):
        link, _k = loaded(self)
        for i in range(BUNDLES_MAX):
            n = len(link.out)
            link.at(10.0 + i * 31.0, sabm())
            self.assertEqual(flags(link, n)[:1], ['UA'])
            link.after(1.0)
        n = len(link.out)
        link.at(10.0 + BUNDLES_MAX * 31.0, sabm())
        self.assert_disc(link, n)

    def test_bundles_an_hour_apart_still_count(self):
        """ the spec knows no decay of the count: only progress clears it """
        link, _k = loaded(self)
        t = 10.0
        for _b in range(BUNDLES_MAX):
            bundle(link, t)
            t += 3600.0
        n = len(link.out)
        link.at(t, sabm())
        self.assert_disc(link, n)


class TestDuplicates(_Base):

    def test_copies_of_one_sabm(self):
        """ two copies of the same SABM (AXIP, port groups): one bundle, still only one I frame with P """
        link, _k = loaded(self)
        t = 10.0
        for _b in range(BUNDLES_MAX):
            n = len(link.out)
            link.at(t, sabm())
            link.at(t + 0.05, sabm())
            link.after(1.0)
            self.assertEqual(len(i_frames(link, n)), 1)
            self.assertIn(flags(link, n).count('UA'), (1, 2))
            self.assertEqual(link.c.l3_state_id, 5)
            t += BUNDLE_EVERY
        n = len(link.out)
        link.at(t, sabm())
        self.assert_disc(link, n)

    def test_many_sabm_in_one_bundle(self):
        """ a peer with N2 10 and T1 2.4 s: 10 SABM are still one bundle. Spec 2a: the 2nd to 10th are repeats
            (UA only), our T1 may run out meanwhile: timer recovery (7) """
        link, _k = loaded(self)
        self.assertEqual(bundle(link, 10.0, count=10), [['UA']] * 10)
        t = 10.0 + BUNDLE_EVERY
        for _b in range(BUNDLES_MAX - 1):
            bundle(link, t, count=10)
            t += BUNDLE_EVERY
        self.assertIn(link.c.l3_state_id, (5, 7))
        n = len(link.out)
        link.at(t, sabm())
        self.assert_disc(link, n)


class TestOnlyWhileFramesWait(_Base):
    """ 3.3: on an idle link a reset costs nothing and is not counted """

    def test_idle_link_never_disc(self):
        link = up(self)
        t = 10.0
        for _b in range(2 * BUNDLES_MAX + 2):
            self.assertEqual(bundle(link, t), [['UA']] * 3)
            t += BUNDLE_EVERY
        self.assertEqual(link.c.l3_state_id, 5)
        self.assertEqual(i_frames(link), [])

    def test_counting_starts_with_waiting_data(self):
        link = up(self)
        t = 10.0
        for _b in range(BUNDLES_MAX):
            bundle(link, t)
            t += BUNDLE_EVERY
        link.c.tx_raw += b'x' * 256 * 10            # from now on frames of ours wait
        link.after(1.0)
        for _b in range(BUNDLES_MAX):
            self.assertEqual(bundle(link, t), [['UA']] * 3)
            t += BUNDLE_EVERY
        n = len(link.out)
        link.at(t, sabm())
        self.assert_disc(link, n)

    def test_bundle_begun_idle_stays_uncounted(self):
        """ spec 3.3 / Koordination decision 2: the idle SABM's time is noted; data come during that bundle: its
            later SABM (gaps < 30 s, < 60 s from the first) stay uncounted. Then 3 counted bundles, DISC at the
            fifth bundle overall """
        link = up(self)
        link.at(10.0, sabm())
        link.after(1.0)
        self.assertEqual(i_frames(link), [])
        link.c.tx_raw += b'x' * 256 * 30            # data come during the bundle
        link.after(1.0)
        self.assertTrue(i_frames(link))
        for t in (20.0, 30.0, 40.0):
            n = len(link.out)
            link.at(t, sabm())
            self.assertEqual(flags(link, n)[:1], ['UA'], t)
            link.after(1.0)
        t = 40.0 + BUNDLE_EVERY
        for b in range(BUNDLES_MAX):
            self.assertEqual(bundle(link, t, count=1), [['UA']], f'counted bundle {b + 1}')
            t += BUNDLE_EVERY
        n = len(link.out)
        link.at(t, sabm())
        self.assert_disc(link, n)

    def test_idle_bundle_ends_at_60_s_too(self):
        """ the idle bundle lasts 60 s from its first SABM as well: a SABM 60 s after it, data waiting, is a new
            (counted) bundle: 10 idle | 70, 190, 310 counted | 430 DISC """
        link = up(self)
        link.at(10.0, sabm())
        link.after(1.0)
        link.c.tx_raw += b'x' * 256 * 30
        link.after(1.0)
        for t in (30.0, 50.0):                      # same (idle) bundle
            link.at(t, sabm())
            link.after(1.0)
        for t in (70.0, 190.0, 310.0):
            n = len(link.out)
            link.at(t, sabm())
            self.assertEqual(flags(link, n)[:1], ['UA'], t)
            link.after(1.0)
        n = len(link.out)
        link.at(430.0, sabm())
        self.assert_disc(link, n)

    def test_data_still_to_send_only(self):
        """ 'unacknowledged or still to send': at every SABM our only frame is acknowledged already, but more data
            waits in the send buffer - counted (the ack in between is progress, so it must come before bundle 1) """
        link = up(self)
        link.c.tx_raw += b'x' * 256 * 40
        link.after(1.0)
        link.after(1.0, [(0.1, mk('RR', nr=link.c.vs, pf=False))])    # everything acknowledged, more waits
        link.after(0.1, [(0.0, mk('RNR', nr=link.c.vs, pf=False))])   # peer busy: nothing goes, all acked
        self.assertEqual(link.c.tx_buf_unACK, {})
        t = link.now() + 10.0
        for _b in range(BUNDLES_MAX):
            bundle(link, t, count=1)
            t += BUNDLE_EVERY
        n = len(link.out)
        link.at(t, sabm())
        self.assert_disc(link, n)


if __name__ == '__main__':
    unittest.main()
