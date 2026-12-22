"""
Test case from a real capture (DEV-Koordination 22.12., described only; AXIP, modulo 8): a node (A) and a node of
unknown software (B). B answered polls with the same REJ for minutes; A sent every repeated I frame twice, first
P=0, then the same frame with P=1; B's N(R) then jumped back (7 -> 1), A answered FRMR (Z) and B reset the link.
What PoPT does in each role (the real state machine on a virtual clock, tests/test_ax25_fbb_live_2212._Link):
1. PoPT as A, N(R) jumps out of V(A)..V(S): an N(R) error (AX.25 2.2 6.4.11) - after the late copy tolerance
   (NR_ERROR_IN_ROW frames over NR_ERROR_HOLD_S) a link reset that keeps the data; no hang, the peer's data goes
   up once, the open frame is not acknowledged by the bad N(R) and goes again after the UA.
2. PoPT as B, the peer polls instead of repeating and then sends every repeat twice (P0, P1): one REJ, no REJ
   loop; every poll gets a final; every byte goes up once, in order.
3. The duplicate with P=1 (N(S) = V(R) - 1): dropped, answered by one RR F=1 with the current N(R), no REJ.
Calls MD<n>xxx, invented.
"""
import unittest

from tests.test_ax25_fbb_live_2212 import _Link, _frame, setUpModule, tearDownModule  # noqa: F401


def _between(link, t0, t1, flag=None):
    return [o for o in link.out if t0 <= o[0] < t1 and (flag is None or o[1] == flag)]


class TestNrJumpsBack(unittest.TestCase):
    """ role A: PoPT sent I 0..2, the peer acknowledged 0 and 1 (REJ 2), then its N(R) jumps to 4 (V(S) 3) """

    def setUp(self):
        link = self.link = _Link()
        self.addCleanup(link.stop)
        link.connect_and_send(360)                      # paclen 128: 128 + 128 + 104 octets
        link.run(0.1)
        ev = [(1.0, _frame('REJ', nr=2)),
              (2.0, _frame('RR', nr=4, pf=True)),
              (2.05, _frame('I', ns=0, nr=4, pf=True, cmd=True, data=b'hello'))]
        ev += [(2.0 + 15 * k, _frame('RR', nr=4, pf=True, cmd=True)) for k in range(1, 5)]   # every 15 s
        ev += [(70.0, _frame('UA', pf=True))]
        link.run(90, ev)

    def test_link_reset_after_the_tolerance(self):
        sabm = self.link.sent('SABM')
        self.assertTrue(sabm, 'no link reset: the link would hang')
        self.assertGreaterEqual(sabm[0][0], 2.0 + 10)   # NR_ERROR_HOLD_S: two bad frames are no error yet
        self.assertLess(sabm[0][0], 2.0 + 16)           # the third one (the first poll) is
        self.assertEqual(self.link.sent('FRMR'), [])

    def test_peer_data_up_once(self):
        self.assertEqual(bytes(self.link.c.rx_data), b'hello')

    def test_open_frame_kept_and_sent_after_the_ua(self):
        c = self.link.c
        self.assertGreaterEqual(c.l3_state_id, 5)
        self.assertEqual([len(p.payload) for p in c.tx_buf_unACK.values()], [104])   # frame 2, not acknowledged
        after = _between(self.link, 70.0, 90.0, 'I')
        self.assertEqual([o[2] for o in after], [0])    # again from N(S) 0 after the reset


class TestRejLoopAndDoubles(unittest.TestCase):
    """ role B: I 0..4 arrive, 5 is lost, 6 makes PoPT send REJ 5. The peer polls twice (15 s) instead of
        repeating, then sends 5, 6 and 7 each twice: P=0, then the same frame with P=1 """

    def setUp(self):
        link = self.link = _Link()
        self.addCleanup(link.stop)
        link.run(0.01, [(0, _frame('SABM', pf=True, cmd=True))])
        ev = [(1.0 + 0.1 * k, _frame('I', ns=k, nr=0, data=b'%d' % k)) for k in range(5)]
        ev += [(2.0, _frame('I', ns=6, nr=0, data=b'6'))]
        ev += [(17.0, _frame('RR', nr=0, pf=True, cmd=True)), (32.0, _frame('RR', nr=0, pf=True, cmd=True))]
        for t, ns in ((40.0, 5), (45.0, 6), (50.0, 7)):
            ev += [(t, _frame('I', ns=ns, nr=0, data=b'%d' % ns)),
                   (t + 0.2, _frame('I', ns=ns, nr=0, pf=True, cmd=True, data=b'%d' % ns))]
        link.run(70, ev)

    def test_every_byte_once_in_order(self):
        self.assertEqual(bytes(self.link.c.rx_data), b'01234567')

    def test_one_rej_no_loop(self):
        self.assertEqual([o[3] for o in self.link.sent('REJ')], [5])

    def test_every_poll_of_the_peer_gets_a_final(self):
        for t, nr in ((17.0, 5), (32.0, 5)):
            finals = [o for o in _between(self.link, t, t + 1.0) if o[4] and not o[5]]
            self.assertEqual([(o[1], o[3]) for o in finals], [('RR', nr)], t)

    def test_the_duplicate_with_p_gets_one_rr_f(self):
        for t, nr in ((40.2, 6), (45.2, 7), (50.2, 0)):
            answer = _between(self.link, t, t + 1.0)
            finals = [(o[1], o[3]) for o in answer if o[4] and not o[5]]
            self.assertEqual(finals, [('RR', nr)], t)
            self.assertEqual([o for o in answer if o[1] == 'REJ'], [], t)


if __name__ == '__main__':
    unittest.main()
