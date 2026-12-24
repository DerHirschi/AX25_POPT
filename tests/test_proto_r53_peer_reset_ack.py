"""
DEV-Testwache R53, against doc/protokolle/AX25_PEER_RESET.md 3.4: 'The count goes back to 0 when a frame of ours is
acknowledged by a valid N(R). An I frame of the peer alone is no progress here.'
Observable: after progress three more bundles get UA, the fourth DISC; without progress the DISC stays at the
fourth bundle. Calls: MD1AAA own, MD1BBB the peer.
"""
import unittest

from tests.test_proto_r53_peer_reset_bundle import _Base, bundle
from tests.test_proto_r53_peer_reset_burst import (BUNDLE_EVERY, BUNDLES_MAX, PEER_T1, flags, i_frames,  # noqa: F401
                                                   loaded, mk, sabm, setUpModule, tearDownModule)


class _Ack(_Base):
    def bundles(self, link, t, count):
        for _b in range(count):
            self.assertEqual(bundle(link, t), [['UA']] * 3)
            self.assertEqual(link.c.l3_state_id, 5)
            t += BUNDLE_EVERY
        return t

    def frame_at(self, link, t, frame, run=3.0):
        link.at(t, frame)
        link.after(run)

    def disc_at(self, link, t):
        n = len(link.out)
        link.at(t, sabm())
        self.assert_disc(link, n)

    def ua_at(self, link, t):
        n = len(link.out)
        link.at(t, sabm())
        self.assertEqual(flags(link, n)[:1], ['UA'])
        self.assertEqual(link.c.l3_state_id, 5)
        link.after(1.0)


class TestProgressClears(_Ack):

    def _clears(self, frame_fn):
        link, _k = loaded(self)
        t = self.bundles(link, 10.0, BUNDLES_MAX)
        self.frame_at(link, t - BUNDLE_EVERY + 60.0, frame_fn(link))
        t = self.bundles(link, t, BUNDLES_MAX)          # three more bundles: UA
        self.disc_at(link, t)                           # the fourth after the progress: DISC

    def test_rr_final(self):
        self._clears(lambda link: mk('RR', nr=1, pf=True))

    def test_rr_without_f(self):
        self._clears(lambda link: mk('RR', nr=1, pf=False))

    def test_rnr(self):
        self._clears(lambda link: mk('RNR', nr=1, pf=True))

    def test_rej(self):
        self._clears(lambda link: mk('REJ', nr=1, pf=True))

    def test_i_frame_with_ack(self):
        """ the peer's I frame whose N(R) acknowledges our frame: progress (by the N(R), not by its data) """
        self._clears(lambda link: mk('I', ns=link.c.vr, nr=1, pf=False, cmd=True))

    def test_ack_after_long_silence(self):
        """ the acknowledgement comes long after the last bundle (no time limit for progress) """
        link, _k = loaded(self)
        t = self.bundles(link, 10.0, BUNDLES_MAX)
        self.frame_at(link, t + 3000.0, mk('RR', nr=1, pf=True))
        t = self.bundles(link, t + 3100.0, BUNDLES_MAX)
        self.disc_at(link, t)


class TestNoProgress(_Ack):

    def _no_progress(self, frame_fn, run=3.0):
        link, _k = loaded(self)
        t = self.bundles(link, 10.0, BUNDLES_MAX)
        self.frame_at(link, t - BUNDLE_EVERY + 60.0, frame_fn(link), run=run)
        self.disc_at(link, t)

    def test_rr_final_without_progress(self):
        """ the peer hears our poll and answers, but acknowledges nothing """
        self._no_progress(lambda link: mk('RR', nr=0, pf=True))

    def test_invalid_nr(self):
        self._no_progress(lambda link: mk('RR', nr=5, pf=True))

    def test_rej_0(self):
        self._no_progress(lambda link: mk('REJ', nr=0, pf=False))

    def test_rnr_0(self):
        self._no_progress(lambda link: mk('RNR', nr=0, pf=True))

    def test_i_frames_of_the_peer_alone(self):
        """ 3.4: the peer sends data, but its N(R) never acknowledges ours - no progress, DISC at bundle 4 """
        link, _k = loaded(self)
        t = 10.0
        for _b in range(BUNDLES_MAX):
            bundle(link, t)
            for j in range(3):
                link.at(t + 20.0 + 5 * j, mk('I', ns=link.c.vr, nr=0, pf=False, cmd=True))
                link.after(4.0)
            self.assertIn(link.c.l3_state_id, range(5, 17), 'connected (S7 after our T1 poll is fine)')
            t += BUNDLE_EVERY
        self.assertGreater(len(link.c.rx_data), 0, 'the peer data was taken')
        self.disc_at(link, t)


class TestAckInsideABundle(_Ack):
    """ an acknowledgement between two SABM of the same bundle: count 0; the next SABM 2.4 s later still belongs to
        that bundle ('less than 30 s after the previous one') and is not counted - three new bundles until DISC """

    def test_ack_between_sabm_of_one_bundle(self):
        link, _k = loaded(self)
        t = self.bundles(link, 10.0, BUNDLES_MAX - 1)
        link.at(t, sabm())                          # bundle 3, first SABM
        link.after(1.0)
        link.at(t + 1.5, mk('RR', nr=1, pf=True))   # progress
        link.at(t + PEER_T1, sabm())                # same bundle
        link.after(1.0)
        link.at(t + 2 * PEER_T1, sabm())
        link.after(1.0)
        self.assertEqual(link.c.l3_state_id, 5)
        t = self.bundles(link, t + BUNDLE_EVERY, BUNDLES_MAX)
        self.disc_at(link, t)


if __name__ == '__main__':
    unittest.main()
