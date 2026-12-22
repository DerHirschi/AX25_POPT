"""
R41b (DEV-Koordination 22.12., AX.25 2.2 as the measure; findings of DEV-Testwache and DEV-Plan-Protokoll): the parts
that tests/test_proto_ax25_spec20.py and tests/test_proto_ax25_disturb.py do not pin on their own.
* Timer recovery: RC (n2) goes back to 0 only with the final to our poll (2.2, TNN manual 2.4.4.9). Before, every RR
  in S7 reset it and a peer sending RR without F was polled for ever.
* Peer busy (RNR): T1 polls it; a final RNR shows the peer is alive (RC 0), so a long busy peer does not end the link.
* N2 polls without a final: link reset that keeps the user's data (before the UA went through S2 _accept, which
  cleared the send buffer).
The real state machine on a virtual clock (tests/test_ax25_fbb_live_2212._Link). Calls MD<n>xxx.
"""
import unittest

from test_ax25_fbb_live_2212 import _Link, _frame, setUpModule, tearDownModule  # noqa: F401


def _three_out(test, **kw):
    link = _Link(**kw)
    test.addCleanup(link.stop)
    link.connect_and_send(360)
    link.run(0.1)
    test.assertEqual([o[2] for o in link.sent('I')], [0, 1, 2])
    return link


def _polls(link):
    return [o for o in link.out if o[1] in ('RR', 'RNR') and o[4] and o[5]]


class TestRcOnlyWithFinal(unittest.TestCase):

    def test_rr_without_f_keeps_rc(self):
        link = _three_out(self)
        link.run(3.5)                                   # T1 (3 s floor) ran out: one poll, S7
        self.assertEqual(len(_polls(link)), 1)
        self.assertEqual((link.c.l3_state_id, link.c.n2), (7, 1))
        t = link.now() + 0.1
        link.run(t + 0.1, [(t, _frame('RR', nr=1))])    # response, no F: frame 0 acknowledged, still waiting
        self.assertEqual((link.c.l3_state_id, link.c.n2), (7, 1))
        t = link.now() + 0.1
        link.run(t + 0.1, [(t, _frame('RR', nr=1, pf=True, cmd=True))])     # the peer's poll: answered, no final
        self.assertEqual((link.c.l3_state_id, link.c.n2), (7, 1))
        self.assertEqual(link.out[-1][1:6], ('RR', None, 0, True, False))
        t = link.now() + 0.1
        link.run(t + 0.1, [(t, _frame('RR', nr=3, pf=True))])                # the final
        self.assertEqual((link.c.l3_state_id, link.c.n2), (5, 0))

    def test_peer_answering_without_f_ends_after_n2(self):
        """ a peer that answers every poll with RR without F (a broken one): N2 polls, then the link reset """
        link = _three_out(self, parm_N2=3)
        link.c.parm_N2 = 3
        link.peer = lambda lk, sent: (sent[1] == 'RR' and sent[4] and sent[5] and
                                      lk.c.handle_rx(_frame('RR', nr=0)))
        link.run(40)
        self.assertIn('SABM', [o[1] for o in link.out])
        self.assertLessEqual(len(_polls(link)), 3 + 1)


class TestBusyPeerIsPolled(unittest.TestCase):

    def test_long_busy_peer_keeps_the_link(self):
        """ the peer stays busy for more than N2 polls, each answered with RNR F: no reset, then RR F -> data """
        link = _three_out(self)
        link.c.parm_N2 = 3
        t = link.now() + 0.1
        link.run(t + 0.1, [(t, _frame('RNR', nr=3))])                       # all arrived, the peer is busy
        self.assertEqual(link.c.l3_state_id, 9)
        link.c.tx_raw += b'y' * 100
        answers = {'n': 0}

        def peer(lk, sent):
            if sent[1] == 'RR' and sent[4] and sent[5]:
                answers['n'] += 1
                lk.c.handle_rx(_frame('RNR' if answers['n'] <= 5 else 'RR', nr=3, pf=True))
        link.peer = peer
        link.run(link.now() + 30)
        self.assertGreater(answers['n'], 5)
        self.assertNotIn('SABM', [o[1] for o in link.out])
        # the new data goes after the RR F (the stand-in never acknowledges it: it is polled and repeated then)
        self.assertEqual([o[2] for o in link.sent('I')][:4], [0, 1, 2, 3])
        first_i = link.sent('I')[3][0]
        self.assertFalse([o for o in link.out if o[0] < first_i and o[1] == 'RR' and not o[4] and not o[5]])


class TestN2ResetKeepsData(unittest.TestCase):

    def test_user_data_survives_the_reset(self):
        link = _three_out(self)
        link.c.parm_N2 = 2
        link.c.tx_raw += b'z' * 50                                          # still to send behind the window
        for _ in range(60):
            link.run(link.now() + 0.5)
            if link.c.l3_state_id == 2:
                break
        self.assertEqual(link.c.l3_state_id, 2)
        self.assertEqual(link.out[-1][1], 'SABM')
        t = link.now() + 0.1
        link.run(t + 1, [(t, _frame('UA', pf=True))])
        self.assertEqual(link.c.l3_state_id, 5)
        after = [o for o in link.out if o[0] >= t and o[1] == 'I']
        self.assertEqual([o[2] for o in after], [0, 1, 2])                  # the three open frames, from N(S) 0
        link.run(link.now() + 6, [(link.now() + 0.1, _frame('RR', nr=3))])
        self.assertEqual(bytes(link.c.tx_raw), b'')                         # the 50 octets behind them, too
        self.assertEqual(link.sent('I')[-1][2], 3)


if __name__ == '__main__':
    unittest.main()
