"""
R53-REP-1/2 (spec doc/protokolle/AX25_PEER_RESET.md 2a): a SABM less than 3 s after the last one of the peer gets UA
only. Was it a copy (the peer goes on with the old numbers) or a real reset (it counts from 0)? Where the numbers
differ, the next frame of the peer decides (AX25Conn._sabm_repeat_taken / _sabm_pending_rx):
- V(A) not 0: N(R) 0 outside V(A)..V(S) - reset; another N(R) in V(A)..V(S) - copy
- V(R) not 0, I frame: N(S) = V(R) - copy; N(S) 0 - reset; an S frame alone tells nothing about the peer's side
- no time limit (R53-REP-4); N(R) 0 in a window over 0 (R53-REP-3): tests of DEV-Testwache
A reset found that way is done then without a second UA, the frame is taken with the new numbers.
Real PoPT link on a virtual clock (helpers of test_proto_r53_peer_reset_burst, times from the connect SABM).
Calls MD<n>xxx only.
"""
import logging
import unittest
from unittest import mock

import cli  # noqa: F401  (import order)
from ax25.ax25_l3.ax25Connection import PEER_RESET_BUNDLE_MAX_S
from tests.test_proto_r53_peer_reset_burst import flags, i_frames, mk, sabm, up


def setUpModule():
    logging.disable(logging.CRITICAL)


def tearDownModule():
    logging.disable(logging.NOTSET)


class _Base(unittest.TestCase):

    def link(self, acked=True, peer_i=True):
        """ connect at 0; two I frames of ours (N(S) 0, 1); acked: the peer's RR N(R) 2 at 0.5; peer_i: its
            I N(S) 0 'P0' at 0.7 (N(R) 2 or 0). Then its SABM again at 1.2: a repeat, UA only """
        link = up(self, settle_s=0, paclen=128)
        c = link.c
        c.tx_raw += b'o' * 200
        link.after(0.3)
        self.assertEqual(c.vs, 2)
        events = []
        if acked:
            events.append((0.2, mk('RR', nr=2)))
        if peer_i:
            events.append((0.4, mk('I', ns=0, nr=2 if acked else 0, data=b'P0', cmd=True)))
        link.after(0.9, events)
        self.assertEqual(c.vr, 1 if peer_i else 0)
        self.n_sabm = len(link.out)
        link.after(1.0, [(0.0, sabm())])                     # at 1.2 s; the UA after T2 (1200 Bd)
        out = flags(link, self.n_sabm)
        self.assertEqual((out.count('UA'), out.count('I')), (1, 0), out)
        self.assertTrue(c._sabm_repeat)
        return link

    def assert_no_second_ua(self, link):
        self.assertEqual(flags(link, self.n_sabm).count('UA'), 1)


class TestDecide(_Base):

    def test_copy_goes_on(self):
        link = self.link()
        c = link.c
        self.assertIsNotNone(c._sabm_pending)
        link.after(0.5, [(0.1, mk('I', ns=1, nr=2, data=b'P1', cmd=True))])
        self.assertIsNone(c._sabm_pending)
        self.assertEqual(bytes(c.rx_data), b'P0P1')
        self.assertEqual((c.vs, c.vr, c.l3_state_id), (2, 2, 5))
        self.assertFalse(c.__dict__.get('_peer_reset_slow'))
        self.assert_no_second_ua(link)

    def test_copy_by_our_side(self):
        """ an RR with N(R) in V(A)..V(S), not 0: the peer kept our numbers """
        link = self.link()
        link.after(0.5, [(0.1, mk('RR', nr=2))])
        self.assertIsNone(link.c._sabm_pending)
        self.assertEqual((link.c.vs, link.c.vr), (2, 1))

    def test_real_reset_by_i_frame(self):
        """ the scripted Linux/TNN peer: after its reset I N(S) 0 N(R) 0, then N(S) 1 - both taken """
        link = self.link()
        c = link.c
        link.after(0.5, [(0.1, mk('I', ns=0, nr=0, data=b'Q0', cmd=True)),
                         (0.15, mk('I', ns=1, nr=0, data=b'Q1', cmd=True))])
        self.assertEqual(bytes(c.rx_data), b'P0Q0Q1')
        self.assertIsNone(c._sabm_pending)
        self.assertEqual((c.vs, c.vr, c.l3_state_id), (0, 2, 5))
        self.assertTrue(c.__dict__.get('_peer_reset_slow'), 'careful restart as after a SABM taken as reset')
        self.assert_no_second_ua(link)

    def test_real_reset_by_rr_0(self):
        link = self.link()
        c = link.c
        link.after(0.5, [(0.1, mk('RR', nr=0))])
        self.assertIsNone(c._sabm_pending)
        self.assertEqual((c.vs, c.vr, c.l3_state_id), (0, 0, 5))
        self.assert_no_second_ua(link)

    def test_our_side_numbered_alike(self):
        """ V(A) 0 (nothing of ours acknowledged): an RR N(R) 0 fits both, still undecided; the peer's I frame
            decides - here N(S) = V(R): a copy """
        link = self.link(acked=False)
        c = link.c
        link.after(0.5, [(0.1, mk('RR', nr=0))])
        self.assertIsNotNone(c._sabm_pending)
        link.after(0.5, [(0.1, mk('I', ns=1, nr=0, data=b'P1', cmd=True))])
        self.assertIsNone(c._sabm_pending)
        self.assertEqual(bytes(c.rx_data), b'P0P1')

    def test_our_side_numbered_alike_reset(self):
        """ V(A) 0, the peer's I N(S) 0: a reset; our two open frames go out again from N(S) 0 """
        link = self.link(acked=False)
        c = link.c
        n = len(link.out)
        link.after(2.5, [(0.1, mk('I', ns=0, nr=0, data=b'Q0', cmd=True))])    # past T2
        self.assertEqual(bytes(c.rx_data), b'P0Q0')
        self.assertEqual(c.vr, 1)
        sent = i_frames(link, n)
        self.assertTrue(sent and sent[0][2] == 0 and sent[0][4], f'N(S) 0 with P (careful restart): {sent}')
        self.assert_no_second_ua(link)

    def test_numbers_alike_nothing_to_decide(self):
        """ no frame of the peer taken, none of ours acknowledged: both numberings are the same """
        link = self.link(acked=False, peer_i=False)
        self.assertIsNone(link.c.__dict__.get('_sabm_pending'))

    def test_undecided_has_no_time_limit(self):
        """ R53-REP-4: still undecided after more than 60 s of S frames only; the peer's I N(S) 0 then is a reset
            (before: a copy after 60 s, Q0 dropped and acknowledged by our N(R) - lost) """
        link = self.link(acked=False)
        c = link.c
        t = 1.5 + PEER_RESET_BUNDLE_MAX_S + 5
        link.run(t, [(1.5 + PEER_RESET_BUNDLE_MAX_S / 2, mk('RR', nr=0))])
        self.assertIsNotNone(c._sabm_pending)
        link.run(t + 3, [(t + 0.1, mk('I', ns=0, nr=0, data=b'Q0', cmd=True))])
        self.assertIsNone(c._sabm_pending)
        self.assertEqual(bytes(c.rx_data), b'P0Q0')


class TestSideEffects(_Base):

    def test_busy_rnr_state_8(self):
        link = self.link()
        c = link.c
        c.is_RNR = True
        n = len(link.out)
        link.after(0.5, [(0.1, mk('RR', nr=0))])
        self.assertEqual(c.l3_state_id, 8)
        self.assertIn('RNR', flags(link, n))
        self.assert_no_second_ua(link)

    def test_node_told_once(self):
        link = self.link()
        c = link.c
        c.l3_link = mock.Mock()
        link.after(0.5, [(0.1, mk('I', ns=0, nr=0, data=b'Q0', cmd=True))])
        self.assertEqual(c.l3_link.on_l3_link_reset.call_count, 1)

    def test_waiting_ua_kept(self):
        """ the delayed reset before the UA of the repeat went out: the UA stays, one only """
        link = self.link()
        c = link.c
        link.clock.now = link.t0 + 3.0
        c.handle_rx(sabm())                                 # a second repeat, its UA waits ...
        self.assertEqual([f.ctl_byte.flag for f in c.tx_buf_ctl], ['UA'])
        c.handle_rx(mk('RR', nr=0))                         # ... the reset found now keeps it
        self.assertEqual([f.ctl_byte.flag for f in c.tx_buf_ctl], ['UA'])
        self.assertEqual((c.vs, c.vr), (0, 0))


if __name__ == '__main__':
    unittest.main()
