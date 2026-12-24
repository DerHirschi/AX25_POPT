"""
DEV-Testwache R52, against doc/protokolle/AX25_RNR_HOEFLICHKEIT.md 3.4 (while the courtesy lasts) and 3.4a (T2: "RNR F
and RR F answers to a poll go out at once"). A real PoPT link at 1200 Bd (T2 automatic, R50) of
tests/test_ax25_fbb_live_2212; frames leave only after T2 (the port's rule). Edge cases: poll and courtesy change in
the same port loop, out-of-sequence I, REJ of the peer, the peer busy itself, T1 expiry while holding.
Calls: MD1AAA own station, MD1BBB the peer.
"""
import logging
import unittest

from tests.test_ax25_fbb_live_2212 import _frame
from tests.test_proto_r52_rnr_reasons import flags, make_link, peer_i, s_frames


def setUpModule():
    logging.disable(logging.CRITICAL)


def tearDownModule():
    logging.disable(logging.NOTSET)


def _radio_link(test, **kw):
    """ courteous link at 1200 Bd with a real T2 (about 2 s), peer active (I frame at t 0.5), all sent by t 4 """
    kw.setdefault('baud', 1200)
    kw.setdefault('txd', 30)
    kw.setdefault('tail', 15)
    link = make_link(test, **kw)
    link.run(4.0, [peer_i(0, 0.5)])
    test.assertGreater(link.c._parm_T2, 1.0, 'precondition: a real T2')
    return link


def _hold(test, link, t=None):
    link.c.courtesy_heard()
    link.run(t if t is not None else link.now() + 0.2)
    test.assertIn('courtesy', link.c.busy_reasons())


class TestPollDuringCourtesy(unittest.TestCase):
    """ 3.4: a poll of the peer (RR, RNR or I with P) is answered RNR F, N(R) = V(R), at once (3.4a) """

    def test_rr_p_after_an_i_frame_t2_running(self):
        link = _radio_link(self)
        _hold(self, link)
        link.run(5.0, [peer_i(1, 4.5)])                 # an I frame (the RNR was lost): T2 runs from 4.5
        n = len(link.out)
        link.run(5.2, [(5.0, _frame('RR', nr=0, pf=True, cmd=True))])
        out = s_frames(link, n)
        self.assertTrue(out, 'the poll must be answered at once, not after T2')
        t, flag, nr, pf, cmd = out[0]
        self.assertEqual((flag, nr, pf, cmd), ('RNR', 2, True, False))
        self.assertLess(t, 5.15)
        self.assertEqual(link.c.l3_state_id, 8)

    def test_i_with_p(self):
        link = _radio_link(self)
        _hold(self, link)
        n = len(link.out)
        link.run(4.7, [peer_i(1, 4.5, pf=True)])
        out = s_frames(link, n)
        self.assertEqual([(f, nr, pf, cmd) for _t, f, nr, pf, cmd in out], [('RNR', 2, True, False)])
        self.assertEqual(bytes(link.c.rx_data), b'abcabc', 'the I frame in sequence is taken')

    def test_rnr_p_of_a_busy_peer(self):
        link = _radio_link(self)
        _hold(self, link)
        n = len(link.out)
        link.run(4.7, [(4.5, _frame('RNR', nr=0, pf=True, cmd=True))])
        out = s_frames(link, n)
        self.assertEqual([(f, nr, pf, cmd) for _t, f, nr, pf, cmd in out], [('RNR', 1, True, False)])
        self.assertEqual(link.c.l3_state_id, 10, 'both busy: state 10 (3.4)')

    def test_poll_after_the_end_rr_f(self):
        link = _radio_link(self, parm_rnr_courtesy_hold_s=2)
        _hold(self, link)
        link.run(7.0)
        self.assertEqual(link.c.busy_reasons(), ())
        n = len(link.out)
        link.run(7.2, [(7.0, _frame('RR', nr=0, pf=True, cmd=True))])
        out = s_frames(link, n)
        self.assertEqual([(f, nr, pf, cmd) for _t, f, nr, pf, cmd in out], [('RR', 1, True, False)])

    def test_no_courtesy_poll_of_ours(self):
        """ section 2: PoPT sends no RR/RNR command with P for the courtesy (start, hold, end) """
        link = _radio_link(self, parm_rnr_courtesy_hold_s=2)
        n = len(link.out)
        _hold(self, link)
        link.run(10.0)
        self.assertEqual([o for o in link.out[n:] if o[5]], [], 'no command frame of ours')
        self.assertEqual(flags(link, n), ['RNR', 'RR'])


class TestPollAndCourtesyInOneLoop(unittest.TestCase):
    """ the port takes all frames it got, then runs the links' cron, then sends (AX25Port: rx, _task_Port, tx). A poll
        of the peer and a change of the courtesy in the same loop: the final of the poll must not get lost (3.4: the
        poll is answered with F; 2.2: a response with F to every poll) """

    def _finals(self, link, n):
        return [o for o in s_frames(link, n) if o[3] and not o[4]]

    def test_poll_then_courtesy_starts(self):
        link = _radio_link(self)
        n = len(link.out)
        link.c.handle_rx(_frame('RR', nr=0, pf=True, cmd=True))     # the peer polls (its T1)
        link.c.courtesy_heard()                                       # then a foreign frame, same loop
        link.c.exec_cron()
        link._flush()
        out = s_frames(link, n)
        self.assertTrue(out)
        self.assertEqual(len(self._finals(link, n)), 1, f'poll unanswered: {out}')
        self.assertEqual(out[-1][1], 'RNR', 'the link is busy now: the peer must learn it')

    def test_poll_then_courtesy_ends(self):
        link = _radio_link(self, parm_rnr_courtesy_hold_s=2)
        _hold(self, link)
        timer = link.c.__dict__['_courtesy']
        link.clock.now = timer.hold_until + 0.001                    # the hold runs out in this loop
        n = len(link.out)
        link.c.handle_rx(_frame('RR', nr=0, pf=True, cmd=True))
        link.c.exec_cron()
        link._flush()
        self.assertEqual(link.c.busy_reasons(), ())
        out = s_frames(link, n)
        self.assertEqual(len(self._finals(link, n)), 1, f'poll unanswered: {out}')
        self.assertEqual(out[-1][1], 'RR', 'not busy any more: RR')


class TestIFramesDuringCourtesy(unittest.TestCase):
    """ 3.4: in sequence taken, RNR N(R) = V(R); out of sequence RNR again, no REJ, not kept """

    def test_out_of_sequence(self):
        link = _radio_link(self, parm_rnr_courtesy_hold_s=3)
        _hold(self, link)
        n = len(link.out)
        link.run(7.0, [peer_i(2, 4.5)])                    # N(S) 2, V(R) 1: frame 1 lost
        out = s_frames(link, n)
        self.assertNotIn('REJ', [o[1] for o in out])
        self.assertEqual([(o[1], o[2]) for o in out][:1], [('RNR', 1)])
        self.assertEqual(bytes(link.c.rx_data), b'abc', 'the frame out of sequence is not kept')
        link.run(9.0)
        self.assertEqual(link.c.busy_reasons(), ())
        link.run(15.0, [peer_i(1, 10.0), peer_i(2, 10.5)])
        self.assertEqual(bytes(link.c.rx_data), b'abcabcabc', 'repeated after the RR: each frame once')

    def test_in_sequence_burst_answered_once_after_t2(self):
        link = _radio_link(self)
        _hold(self, link)
        n = len(link.out)
        link.run(9.0, [peer_i(1, 4.5), peer_i(2, 5.0), peer_i(3, 5.5)])
        out = s_frames(link, n)
        self.assertEqual([(o[1], o[2]) for o in out], [('RNR', 4)], 'one RNR for the burst, N(R) = V(R)')
        self.assertGreaterEqual(out[0][0], 5.5 + link.c._parm_T2 - 0.06)


class TestPeerFramesDuringCourtesy(unittest.TestCase):

    def _with_own_frames(self, **kw):
        link = _radio_link(self, **kw)
        link.c.tx_raw += b'x' * 300
        link.run(4.5)
        self.assertTrue(link.c.tx_buf_unACK, 'precondition: own I frames outstanding')
        return link

    def test_rej_of_the_peer_go_back_n(self):
        """ 3.4 own sending unchanged: a REJ of the peer still makes our frames go again """
        link = self._with_own_frames()
        _hold(self, link)
        n = len(link.out)
        link.run(5.5, [(4.9, _frame('REJ', nr=0, pf=False, cmd=False))])
        resent = [o for o in link.out[n:] if o[1] == 'I']
        self.assertTrue(resent, 'REJ while we hold the peer: our I frames go again')
        self.assertEqual(resent[0][2], 0)
        self.assertIn('courtesy', link.c.busy_reasons())
        self.assertIn(link.c.l3_state_id, (8, 11))

    def test_rej_with_p(self):
        link = self._with_own_frames()
        _hold(self, link)
        n = len(link.out)
        link.run(5.2, [(4.9, _frame('REJ', nr=0, pf=True, cmd=True))])
        out = s_frames(link, n)
        self.assertTrue(out and out[0][1] == 'RNR' and out[0][3] and not out[0][4], out)

    def test_peer_busy_then_courtesy(self):
        link = _radio_link(self, parm_rnr_courtesy_hold_s=2)
        link.run(4.5, [(4.2, _frame('RNR', nr=0, pf=False, cmd=False))])
        self.assertEqual(link.c.l3_state_id, 9)
        n = len(link.out)
        _hold(self, link)
        self.assertEqual(link.c.l3_state_id, 10)
        link.run(8.0)
        self.assertEqual(flags(link, n)[:2], ['RNR', 'RR'])
        self.assertEqual(link.c.l3_state_id, 9, 'the peer is still busy')
        link.run(8.5, [(8.2, _frame('RR', nr=0, pf=False, cmd=False))])
        self.assertEqual(link.c.l3_state_id, 5)

    def test_t1_expiry_while_holding(self):
        """ 3.4: T1 and N2 untouched: T1 runs out -> our poll (timer recovery, RNR P because we are busy), N2 + 1 """
        link = self._with_own_frames(parm_rnr_courtesy_hold_s=120)
        t1 = link.c.t1
        n2 = link.c.n2
        _hold(self, link)
        self.assertEqual((link.c.t1, link.c.n2), (t1, n2), 'starting the courtesy must not touch T1/N2')
        n = len(link.out)
        until = t1 - link.t0 + 3.0
        for _ in range(4):
            link.c.courtesy_heard()                     # foreign traffic goes on
            link.run(min(link.now() + until / 4, until))
        polls = [o for o in link.out[n:] if o[1] == 'RNR' and o[4] and o[5]]
        self.assertTrue(polls, 'T1 ran out: poll RNR P')
        self.assertEqual(link.c.n2, n2 + 1)
        self.assertEqual(link.c.l3_state_id, 11)
        last_ns = max(link.c.tx_buf_unACK)
        k = len(link.out)
        link.run(link.now() + 0.3, [(link.now() + 0.05, _frame('RR', nr=(last_ns + 1) % 8, pf=True, cmd=False))])
        self.assertEqual(link.c.l3_state_id, 8, 'final received: back to self busy')
        self.assertFalse(link.c.tx_buf_unACK)
        self.assertNotIn('RR', flags(link, k))


if __name__ == '__main__':
    unittest.main()
