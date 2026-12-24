"""
DEV-Testwache R53, against doc/protokolle/AX25_PEER_RESET.md 4 (not affected) together with
AX25_RNR_HOEFLICHKEIT.md 3.5 (R52) and foreign_protocols_ax25.md L3 / L11 (R50 auto T2):
- the RNR courtesy ends at the peer reset (no RNR after the UA), the careful restart still sends its one I frame;
- an own busy reason (app, ft, user, digi) stays: UA, RNR, then the one I frame with P (we may send while busy);
- a SABM does not start T2; a T2 still running from an I frame of the peer holds the UA as before;
- a link over digipeaters behaves the same.
Calls: MD1AAA own, MD1BBB the peer, MD9DG0/MD9DG1 digis.
"""
import unittest

from tests.test_proto_r53_peer_reset_burst import (flags, i_frames, loaded, mk, reset, sabm,  # noqa: F401
                                                   setUpModule, tearDownModule, up)

REASONS = ('app', 'ft', 'user', 'digi')


class TestRnrCourtesy(unittest.TestCase):

    def courteous(self, extra=()):
        link = up(self)
        link.c.set_courtesy(True)
        link.after(1.0, [(0.5, mk('I', ns=0, nr=0, cmd=True))])        # the peer is active
        link.c.courtesy_heard()
        for reason in extra:
            link.c.set_busy(reason, True)
        link.c.tx_raw += b'x' * 256 * 20
        link.after(1.0)
        self.assertIn('courtesy', link.c.busy_reasons())
        return link

    def test_courtesy_goes_one_i_with_p(self):
        link = self.courteous()
        n = reset(link)
        self.assertEqual(link.c.busy_reasons(), ())
        self.assertEqual(flags(link, n), ['UA', 'I'], 'no RNR after the UA for the courtesy')
        self.assertTrue(link.out[n + 1][4])
        self.assertEqual(link.c.l3_state_id, 5)

    def test_courtesy_and_app(self):
        link = self.courteous(('app',))
        n = reset(link)
        self.assertEqual(link.c.busy_reasons(), ('app',))
        self.assertEqual(flags(link, n), ['UA', 'RNR', 'I'])
        self.assertEqual(link.c.l3_state_id, 8)


class TestOwnBusy(unittest.TestCase):

    def test_each_reason_stays(self):
        for reason in REASONS:
            with self.subTest(reason):
                link, _k = loaded(self)
                link.c.set_busy(reason, True)
                link.after(1.0)
                self.assertEqual(link.c.l3_state_id, 8)
                n = reset(link)
                self.assertEqual(link.c.busy_reasons(), (reason,))
                out = link.out[n:]
                self.assertEqual([o[1] for o in out], ['UA', 'RNR', 'I'], out)
                self.assertTrue(out[2][4], 'the one I frame carries P')
                link.after(20.0)
                self.assertEqual({o[2] for o in i_frames(link, n)}, {0}, 'busy or not: k = 1 until the ack')

    def test_window_opens_while_busy(self):
        link, k = loaded(self)
        link.c.set_busy('app', True)
        link.after(1.0)
        reset(link)
        n = len(link.out)
        link.after(1.0, [(0.1, mk('RR', nr=1, pf=True))])
        self.assertEqual(len(i_frames(link, n)), k)


class TestAutoT2(unittest.TestCase):
    """ spec 4: 'a SABM does not start T2; the UA goes after a T2 still running from an I frame of the peer' """

    def test_sabm_alone_ua_at_once(self):
        link, _k = loaded(self)
        link.after(5.0)
        t = link.now() + 0.5
        n = len(link.out)
        link.at(t, sabm())
        self.assertEqual(flags(link, n), ['UA'], 'UA in the same instant')
        self.assertLessEqual(link.c.t2, link.clock.now, 'no T2 started by the SABM')

    def test_t2_of_an_i_frame_holds_the_ua(self):
        link, _k = loaded(self)
        link.after(5.0)
        t = link.now() + 0.5
        link.at(t, mk('I', ns=link.c.vr, nr=0, cmd=True))
        t2_end = link.c.t2 - link.t0
        self.assertGreater(t2_end, t, 'T2 runs after the peer\'s I frame (R50 auto T2)')
        n = len(link.out)
        link.at(t + 0.2, sabm())
        self.assertEqual(flags(link, n), [], 'held by T2')
        link.after(t2_end - link.now() + 1.0)
        out = link.out[n:]
        self.assertEqual([o[1] for o in out][:2], ['UA', 'I'], out)
        self.assertGreaterEqual(out[0][0], round(t2_end - 0.06, 2))
        self.assertEqual(len([o for o in out if o[1] == 'I']), 1)


class TestDigipeaters(unittest.TestCase):

    def test_over_two_digis(self):
        link, _k = loaded(self, vias=2)
        self.assertEqual(link.c.via_calls, ['MD9DG0', 'MD9DG1'])
        n = reset(link)
        self.assertEqual(flags(link, n), ['UA', 'I'])
        self.assertTrue(link.out[n + 1][4])
        link.after(30.0)
        self.assertEqual({o[2] for o in i_frames(link, n)}, {0})


if __name__ == '__main__':
    unittest.main()
