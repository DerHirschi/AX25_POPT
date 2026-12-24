"""
DEV-Testwache R53, against doc/protokolle/AX25_PEER_RESET.md 4 (crossing) and 3.1 (SABME with eax_mode 'off'),
Koordination decisions 3 and 6 (85d0e724d):
- crossing in state 2: our own reset waits (FRMR of the peer -> our SABM, state 2) and the peer's SABM(E) comes
  instead of the UA: UA, careful restart (k = 1 with P), not counted in section 3 (states 5-16 only);
- a SABME while eax_mode is 'off' is ignored and does not count (not even as the 'previous SABM' of a bundle);
  with EAX.25 on (default 'accept') a SABME counts like a SABM.
A real PoPT link (tests/test_ax25_fbb_live_2212 _Link, virtual clock). Calls: MD1AAA own, MD1BBB the peer.
"""
import unittest

from tests.test_proto_r53_peer_reset_bundle import _Base, bundle
from tests.test_proto_r53_peer_reset_burst import (BUNDLE_EVERY, BUNDLES_MAX, flags, i_frames,  # noqa: F401
                                                   loaded, mk, sabm, setUpModule, tearDownModule)


class _Crossing(_Base):

    def own_reset(self, link):
        """ the peer's FRMR: our link reset, SABM out, state 2 """
        m = len(link.out)
        link.after(0.5, [(0.1, mk('FRMR', pf=True))])
        self.assertEqual(link.c.l3_state_id, 2)
        self.assertIn('SABM', flags(link, m))


class TestCrossingInState2(_Crossing):

    def test_peer_sabm_instead_of_ua(self):
        link, k = loaded(self)
        self.own_reset(link)
        n = len(link.out)
        link.after(1.0, [(0.1, sabm())])
        self.assertEqual(link.c.l3_state_id, 5)
        out = link.out[n:]
        self.assertEqual([o[1] for o in out], ['UA', 'I'], out)
        self.assertEqual((out[1][2], out[1][4]), (0, True), 'careful restart: N(S) 0 with P')
        self.assertEqual(link.c.k_max(), 1)
        link.after(10.0)
        self.assertEqual({o[2] for o in i_frames(link, n)}, {0}, 'no second I frame without acknowledgement')

    def test_window_opens_after_the_ack(self):
        link, k = loaded(self)
        self.own_reset(link)
        link.after(1.0, [(0.1, sabm())])
        n = len(link.out)
        link.after(1.0, [(0.1, mk('RR', nr=1, pf=True))])
        self.assertEqual([o[2] for o in i_frames(link, n)], list(range(1, 1 + k)))

    def test_peer_sabme_instead_of_ua(self):
        link, k = loaded(self)
        self.own_reset(link)
        n = len(link.out)
        link.after(1.0, [(0.1, sabm(128))])
        self.assertEqual(link.c.l3_state_id, 5)
        self.assertEqual(link.c.modulo, 128)
        self.assertEqual(flags(link, n), ['UA', 'I'])
        self.assertTrue(link.out[n + 1][4])

    def test_late_ua_of_the_peer_after_the_crossing(self):
        """ the peer's UA to our SABM comes after all (state 5 now): ignored, still one frame """
        link, _k = loaded(self)
        self.own_reset(link)
        n = len(link.out)
        link.after(1.0, [(0.1, sabm()), (0.5, mk('UA', pf=True))])
        self.assertEqual(link.c.l3_state_id, 5)
        self.assertEqual(len(i_frames(link, n)), 1)

    def test_not_counted(self):
        """ 3 counted bundles, then the crossing 120 s later: UA (a counted fourth bundle would be DISC); the next
            SABM of the peer in state 5, 31 s later, is the fourth bundle """
        link, _k = loaded(self)
        t = 10.0
        for _b in range(BUNDLES_MAX):
            self.assertEqual(bundle(link, t), [['UA']] * 3)
            t += BUNDLE_EVERY
        link.at(t, mk('FRMR', pf=True))
        self.assertEqual(link.c.l3_state_id, 2)
        n = len(link.out)
        link.at(t + 0.5, sabm())
        self.assertEqual(flags(link, n)[:1], ['UA'], 'the crossing is not the fourth bundle')
        self.assertEqual(link.c.l3_state_id, 5)
        link.after(1.0)
        n = len(link.out)
        link.at(t + 31.5, sabm())
        self.assert_disc(link, n)


class TestSabmeEaxOff(_Base):
    """ spec 3.1: 'A SABME while EAX.25 is off is ignored as before and does not count' """

    def test_sabme_ignored_never_disc(self):
        link, _k = loaded(self, parm_eax_mode='off')
        self.assertEqual(link.c.eax_mode(), 'off')
        t = 10.0
        n = len(link.out)
        for _b in range(2 * BUNDLES_MAX):
            for i in range(3):
                link.at(t + i * 2.4, sabm(128))
            link.after(1.0)
            t += BUNDLE_EVERY
        self.assertEqual(link.c.l3_state_id != 4, True)
        self.assertNotIn('UA', flags(link, n))
        self.assertNotIn('DISC', flags(link, n))
        self.assertEqual(link.c.modulo, 8)

    def test_sabme_between_sabm_bundles_not_counted(self):
        """ SABM bundles 1-3 with SABME bundles (ignored) between them: the SABM of the fourth SABM bundle is the
            DISC, not one earlier """
        link, _k = loaded(self, parm_eax_mode='off')
        t = 10.0
        for b in range(BUNDLES_MAX):
            self.assertEqual(bundle(link, t), [['UA']] * 3, b)
            link.at(t + 60.0, sabm(128))
            self.assertEqual(link.c.l3_state_id, 5)
            t += BUNDLE_EVERY
        n = len(link.out)
        link.at(t, sabm())
        self.assert_disc(link, n)

    def test_ignored_sabme_does_not_extend_a_bundle(self):
        """ SABM at 0 (bundle 3), SABME at 25 (ignored), SABM at 50: 50 s after the last SABM taken - a new bundle.
            Had the SABME been the 'previous one', 50 would be the same bundle """
        link, _k = loaded(self, parm_eax_mode='off')
        t = 10.0
        for _b in range(BUNDLES_MAX - 1):
            bundle(link, t, count=1)
            t += BUNDLE_EVERY
        link.at(t, sabm())
        link.after(1.0)
        link.at(t + 25.0, sabm(128))
        n = len(link.out)
        link.at(t + 50.0, sabm())
        self.assert_disc(link, n)

    def test_sabme_eax_on_counts(self):
        """ default eax_mode 'accept': SABME counts like SABM (bundles of SABME only) """
        link, _k = loaded(self)
        self.assertNotEqual(link.c.eax_mode(), 'off')
        t = 10.0
        for _b in range(BUNDLES_MAX):
            self.assertEqual(bundle(link, t, modulo=128), [['UA']] * 3)
            t += BUNDLE_EVERY
        n = len(link.out)
        link.at(t, sabm(128))
        self.assert_disc(link, n)

    def test_sabme_eax_on_extends_a_bundle(self):
        """ eax on: SABM 0, SABME 25, SABM 50 (25 s after the SABME, 50 s after the first) are one bundle """
        link, _k = loaded(self)
        t = 10.0
        for _b in range(BUNDLES_MAX - 1):
            bundle(link, t, count=1)
            t += BUNDLE_EVERY
        link.at(t, sabm())
        link.after(1.0)
        link.at(t + 25.0, sabm(128))
        link.after(1.0)
        n = len(link.out)
        link.at(t + 50.0, sabm())
        self.assertEqual(flags(link, n)[:1], ['UA'])
        self.assertEqual(link.c.l3_state_id, 5)

    def test_sabme_in_state_2_eax_off(self):
        """ crossing with a SABME while eax is off: ignored, our reset still waits (state 2) """
        link, _k = loaded(self, parm_eax_mode='off')
        link.after(0.5, [(0.1, mk('FRMR', pf=True))])
        self.assertEqual(link.c.l3_state_id, 2)
        n = len(link.out)
        link.at(link.now() + 0.2, sabm(128))
        self.assertEqual(link.c.l3_state_id, 2)
        self.assertNotIn('UA', flags(link, n))


if __name__ == '__main__':
    unittest.main()
