"""
DEV-Testwache R53, against doc/protokolle/AX25_PEER_RESET.md 2.3/2.4: when does the window open again after a peer
reset? Only when a frame of ours is acknowledged by a valid N(R) (RR/RNR/REJ/I, F answer or not). An answer without
progress (N(R) 0), an invalid N(R), REJ 0 or RNR 0 keep k = 1. Afterwards the normal window (MaxFrame / modulo-128
air time window) again, MaxFrame itself unchanged.
A real PoPT link (tests/test_ax25_fbb_live_2212 _Link, virtual clock). Calls: MD1AAA own, MD1BBB the peer.
"""
import unittest

from tests.test_proto_r53_peer_reset_burst import (flags, i_frames, loaded, mk, reset, setUpModule,  # noqa: F401
                                                   tearDownModule)


class _Base(unittest.TestCase):
    modulo = 8
    paclen = 256

    def after_reset(self, **kw):
        link, k = loaded(self, modulo=self.modulo, paclen=self.paclen, **kw)
        reset(link, modulo=self.modulo)
        self.assertEqual(len(link.c.tx_buf_unACK), 1)
        return link, k

    def answer(self, link, kind, nr, pf=True, cmd=False, dt=1.0):
        n = len(link.out)
        if kind == 'I':
            frame = mk('I', ns=link.c.vr, nr=nr, pf=pf, cmd=True, modulo=self.modulo)
        else:
            frame = mk(kind, nr=nr, pf=pf, cmd=cmd, modulo=self.modulo)
        link.after(dt, [(0.1, frame)])
        return n

    def assert_still_one(self, link, since):
        new = [o for o in i_frames(link, since) if o[2] != 0]
        self.assertEqual(new, [], 'no I frame beyond N(S) 0 before a valid acknowledgement')
        self.assertEqual(link.c.k_max(), 1)


class TestOpens(_Base):
    """ 2.3: the mark goes with the first frame of ours acknowledged by a valid N(R) """

    def test_rr_final_opens_full_window(self):
        link, k = self.after_reset()
        n = self.answer(link, 'RR', 1)
        self.assertEqual(link.c.k_max(), k)
        out = i_frames(link, n)
        self.assertEqual([o[2] for o in out], list(range(1, 1 + k)))
        self.assertEqual([o[4] for o in out], [False] * k, 'normal window: no P')

    def test_rr_without_f_opens_too(self):
        """ 'acknowledged by a valid N(R)' - an RR without F counts as well """
        link, k = self.after_reset()
        n = self.answer(link, 'RR', 1, pf=False)
        self.assertEqual(len(i_frames(link, n)), k)

    def test_rr_command_opens(self):
        link, k = self.after_reset()
        n = self.answer(link, 'RR', 1, pf=True, cmd=True)
        self.assertIn('RR', flags(link, n), 'poll answered')
        self.assertEqual(len(i_frames(link, n)), k)

    def test_rnr_with_progress_opens_after_rr(self):
        """ RNR N(R) 1: acknowledged (mark gone), but the peer is busy: nothing until its RR, then the full window """
        link, k = self.after_reset()
        n = self.answer(link, 'RNR', 1)
        self.assertEqual(i_frames(link, n), [])
        self.assertEqual(link.c.k_max(), k)
        n = self.answer(link, 'RR', 1, pf=False)
        self.assertEqual(len(i_frames(link, n)), k)

    def test_rej_with_progress_opens(self):
        link, k = self.after_reset()
        n = self.answer(link, 'REJ', 1)
        self.assertEqual(link.c.k_max(), k)
        self.assertEqual(len([o for o in i_frames(link, n) if o[2] != 0]), k)

    def test_i_frame_of_the_peer_with_progress_opens(self):
        link, k = self.after_reset()
        n = self.answer(link, 'I', 1, pf=False, dt=5.0)
        self.assertEqual(link.c.k_max(), k)
        self.assertEqual(len(i_frames(link, n)), k)

    def test_maxframe_unchanged(self):
        link, k = self.after_reset()
        self.assertEqual(link.c.parm_MaxFrame, 7, 'k = 1 is a mark, MaxFrame stays')
        self.answer(link, 'RR', 1)
        self.assertEqual(link.c.parm_MaxFrame, 7)

    def test_second_reset_marks_again(self):
        """ 2.4: a further SABM of the peer marks the link again """
        link, k = self.after_reset()
        self.answer(link, 'RR', 1)
        link.after(1.0)                         # the SABM 3 s after the last one: no repeat (spec 2a)
        n = reset(link)
        self.assertEqual(flags(link, n), ['UA', 'I'])
        self.assertEqual(link.c.k_max(), 1)


class TestStaysClosed(_Base):

    def test_rr_final_without_progress(self):
        link, _k = self.after_reset()
        n = self.answer(link, 'RR', 0)
        self.assert_still_one(link, n)
        link.after(20.0)
        self.assert_still_one(link, n)

    def test_invalid_nr(self):
        """ N(R) 5 with V(S) 1: no valid N(R), no progress (one frame alone is no N(R) error yet) """
        link, _k = self.after_reset()
        n = self.answer(link, 'RR', 5)
        self.assert_still_one(link, n)

    def test_rej_without_progress_repeats_frame_0_only(self):
        link, _k = self.after_reset()
        n = self.answer(link, 'REJ', 0, pf=False, dt=2.0)
        self.assert_still_one(link, n)
        self.assertEqual({o[2] for o in i_frames(link, n)}, {0})

    def test_rnr_without_progress(self):
        link, _k = self.after_reset()
        n = self.answer(link, 'RNR', 0)
        self.assertEqual(i_frames(link, n), [])
        n = self.answer(link, 'RR', 0, pf=False, dt=2.0)
        self.assert_still_one(link, n)

    def test_i_frame_of_the_peer_without_progress(self):
        link, _k = self.after_reset()
        n = self.answer(link, 'I', 0, pf=False, dt=5.0)
        self.assert_still_one(link, n)
        self.assertIn('RR', flags(link, n), 'its I frame is acknowledged as usual')

    def test_then_valid_ack_opens(self):
        link, k = self.after_reset()
        self.answer(link, 'RR', 0)
        n = self.answer(link, 'RR', 1)
        self.assertEqual(len([o for o in i_frames(link, n) if o[2] != 0]), k)


class TestModulo128(_Base):
    """ SABME: after the acknowledgement the modulo-128 window (air time on radio) again """
    modulo = 128
    paclen = 128

    def test_rr_opens_the_eax_window(self):
        link, k = self.after_reset()
        self.assertGreater(k, 1)
        n = self.answer(link, 'RR', 1)
        self.assertEqual(link.c.k_max(), k)
        self.assertEqual(len(i_frames(link, n)), k)

    def test_rr_0_keeps_it_closed(self):
        link, _k = self.after_reset()
        n = self.answer(link, 'RR', 0)
        self.assert_still_one(link, n)


if __name__ == '__main__':
    unittest.main()
