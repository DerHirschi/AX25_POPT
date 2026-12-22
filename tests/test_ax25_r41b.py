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

from tests.test_ax25_fbb_live_2212 import _Link, _frame, setUpModule, tearDownModule  # noqa: F401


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


class TestIFrameAsTheSecondPoll(unittest.TestCase):
    """ R42 (Plan-Protokoll AX25-26 b): the first T1 expiry polls with RR P (2.2), every further one in S7 sends the
        oldest open I frame with P = 1 (2.0); its final ends the wait, the repeats after it go without P """

    def _polls(self, link, mark=0):
        return [o[1:6] for o in link.out[mark:] if o[4] and o[5]]

    def test_first_rr_then_the_oldest_i(self):
        link = _three_out(self)
        link.run(3.5)                                       # T1 (3 s floor) ran out once
        self.assertEqual(self._polls(link), [('RR', None, 0, True, True)])
        self.assertEqual((link.c.l3_state_id, link.c.n2), (7, 1))
        link.run(link.now() + link.c.t1 - link.clock.now + 0.5)     # second expiry
        self.assertEqual(self._polls(link)[1:], [('I', 0, 0, True, True)])
        self.assertEqual((link.c.l3_state_id, link.c.n2), (7, 2))
        self.assertEqual([o for o in link.out if o[1] == 'I'][3:], [o for o in link.out if o[1] == 'I' and o[4]])

    def test_the_final_ends_it_and_the_repeat_has_no_p(self):
        link = _three_out(self)
        link.run(3.5)
        link.run(link.now() + link.c.t1 - link.clock.now + 0.5)
        mark = len(link.out)
        t = link.now() + 0.1
        link.c.handle_rx(_frame('RR', nr=1, pf=True))                # final: frame 0 arrived, 1 and 2 not
        self.assertEqual((link.c.l3_state_id, link.c.n2), (5, 0))
        link.run(t + 0.5)
        self.assertEqual([o[1:6] for o in link.out[mark:] if o[1] == 'I'],
                         [('I', 1, 0, False, True), ('I', 2, 0, False, True)])

    def test_the_i_poll_starts_t1(self):
        link = _three_out(self)
        link.run(3.5)
        link.run(link.now() + link.c.t1 - link.clock.now + 0.5)
        self.assertIs(link.c._t1_anchor, link.c.tx_buf_unACK[0])

    def test_no_i_while_the_peer_is_busy(self):
        for state in (12, 13):
            with self.subTest(state=state):
                link = _three_out(self)
                link.run(3.5)
                link.c.change_l3_state(state)
                if state == 13:
                    link.c.is_RNR = True
                mark = len(link.out)
                link.run(link.now() + 25)
                self.assertEqual([o for o in link.out[mark:] if o[1] == 'I'], [])


class TestDisconnectWishKeepsT1(unittest.TestCase):
    """ R42 (Testwache AX-D1/D2 rest, radio model text seed 2): conn_disco with I frames open stopped T1; S5 took
        the stopped T1 as run out and sent every open frame again after T2, without REJ or poll """

    def test_no_repeat_after_the_wish(self):
        link = _three_out(self)
        mark = len(link.out)
        link.c.conn_disco()
        self.assertTrue(link.c.t1)                          # T1 runs on for the open frames
        link.run(link.now() + 2.5)                          # T2 over, T1 (floor 3 s) not yet
        self.assertEqual([o for o in link.out[mark:] if o[1] == 'I'], [])

    def test_disc_after_the_acknowledgement(self):
        link = _three_out(self)
        link.c.conn_disco()
        t = link.now() + 0.5
        link.run(t + 1.0, [(t, _frame('RR', nr=3))])
        self.assertIn('DISC', [o[1] for o in link.out])


class TestOwnBusyWaitsForTheFinal(unittest.TestCase):
    """ S11 / S13 (we are busy, our poll is open): a poll of the peer is no final (Plan-Protokoll R41b SOLL 1) """

    def _in(self, state, kind, nr=1, pf=True, cmd=True):
        link = _three_out(self)
        link.c.is_RNR = True
        link.c.n2 = 1
        link.c.set_T1()
        link.c.change_l3_state(state)
        mark = len(link.out)
        t = link.now() + 0.05
        link.run(t + 0.1, [(t, _frame(kind, nr=nr, pf=pf, cmd=cmd))])
        return link, [o[1:6] for o in link.out[mark:]]

    def test_poll_of_the_peer_keeps_the_wait(self):
        for state, kind, after in ((13, 'RR', 11), (13, 'REJ', 11), (11, 'REJ', 11), (11, 'RR', 11)):
            with self.subTest(state=state, kind=kind):
                link, sent = self._in(state, kind)
                self.assertEqual(link.c.l3_state_id, after)
                self.assertEqual(link.c.n2, 1)
                self.assertEqual(sent[0], ('RNR', None, 0, True, False))
                if kind == 'REJ':
                    self.assertEqual([o[1] for o in sent[1:]], [1, 2])          # go back N from N(R)
                else:
                    self.assertNotIn('I', [o[0] for o in sent])

    def test_final_ends_the_wait(self):
        for state, kind in ((11, 'RR'), (13, 'RR'), (11, 'REJ'), (13, 'REJ')):
            with self.subTest(state=state, kind=kind):
                link, sent = self._in(state, kind, cmd=False)
                self.assertEqual(link.c.l3_state_id, 8)
                # no answer to a final; the open frames from N(R) go again (S8 with T1 stopped, as S7 -> S5)
                self.assertEqual([(o[0], o[1]) for o in sent], [('I', 1), ('I', 2)])

    def test_rr_command_without_p_gets_no_f(self):
        link, sent = self._in(11, 'RR', pf=False)
        self.assertEqual(sent, [])
        self.assertEqual(link.c.l3_state_id, 11)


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
        link.run(3.5)                                                       # first poll
        link.c.handle_rx(_frame('RR', nr=0))        # R42 c1: the peer is alive (answers without F), so a reset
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
