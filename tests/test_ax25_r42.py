"""
R42 (decisions DEV-Plan-Protokoll AX25-26 / AX25-28): the parts after the acceptance of 3205ba62.
* SOLL: a SREJ repeat of a frame that went with P goes without P (and its monitor text without '+'). The I poll itself
  (3205ba62) is withdrawn (radio model 22.12.); every repeat path still clears P.
* An N(R) that would acknowledge an I frame not sent yet is an invalid N(R) (fuzz case 2 of
  test_proto_ax25_disturb: a REJ of the last round of the sequence numbers acknowledged frames still waiting for T2).
* c1: N2 polls and not one frame of the peer since the recovery began - DISC, no link reset with another N2 round.
* c2: parm_T1_max, upper limit of the grown T1 (factory 30 s), never below the base; the random part comes after it.
The real state machine on a virtual clock (tests/test_ax25_fbb_live_2212._Link). Calls MD<n>xxx.
"""
import unittest
from types import SimpleNamespace

from tests.test_ax25_fbb_live_2212 import _Link, _frame, setUpModule, tearDownModule  # noqa: F401


def _three_out(test, **kw):
    link = _Link(**kw)
    test.addCleanup(link.stop)
    link.connect_and_send(360)
    link.run(0.1)
    test.assertEqual([o[2] for o in link.sent('I')], [0, 1, 2])
    return link


def _to_the_i_poll(link):
    """ frame 0 went out with P once (the I poll of 3205ba62 is withdrawn; a P left on a stored frame must still
        not go out again on a repeat), then T1 ran out: we wait for the final in S7 """
    pac = link.c.tx_buf_unACK[0]
    pac.ctl_byte.pf = True
    pac.ctl_byte.IcByte()
    assert pac.ctl_byte.mon_str.endswith('+'), pac.ctl_byte.mon_str
    link.run(3.5)                                               # first expiry: RR P
    assert link.c.l3_state_id == 7


class TestSrejRepeatWithoutP(unittest.TestCase):

    def test_srej_on_the_i_poll_frame(self):
        link = _three_out(self)
        _to_the_i_poll(link)
        c = link.c
        c.modulo = 128                                  # SREJ only on modulo-128 links (R22a)
        c._nr = 0
        mark = len(link.out)
        c.resend_SREJ(False)
        link.run(link.now() + 0.2)
        self.assertEqual([o[1:6] for o in link.out[mark:] if o[1] == 'I'], [('I', 0, 0, False, True)])
        self.assertFalse(c.tx_buf_unACK[0].ctl_byte.mon_str.endswith('+'))

    def test_repeat_after_the_final_has_its_monitor_text_without_p(self):
        link = _three_out(self)
        _to_the_i_poll(link)
        link.c.handle_rx(_frame('RR', nr=0, pf=True))   # final: nothing arrived, everything again
        link.run(link.now() + 0.5)
        self.assertFalse(link.c.tx_buf_unACK[0].ctl_byte.mon_str.endswith('+'))


class TestTwoRejBeforeSending(unittest.TestCase):
    """ AX-D4 (Testwache): two REJ (or a REJ and its copy) arrive before the station sends: the open frames are
        queued for the repeat once, not twice in the same burst """

    def _queued(self, link):
        return sorted(int(f.ctl_byte.ns) for f in link.c.tx_buf_2send if f.ctl_byte.flag == 'I')

    def test_the_same_rej_twice(self):
        link = _three_out(self)
        link.c.handle_rx(_frame('REJ', nr=0))
        link.c.handle_rx(_frame('REJ', nr=0))
        self.assertEqual(self._queued(link), [0, 1, 2])

    def test_rej_0_then_rej_1(self):
        link = _three_out(self)
        link.c.handle_rx(_frame('REJ', nr=0))
        link.c.handle_rx(_frame('REJ', nr=1))
        queued = self._queued(link)
        self.assertEqual(len(queued), len(set(queued)), queued)
        self.assertTrue({1, 2} <= set(queued))

    def test_acknowledged_repeat_does_not_go(self):
        # PLAN-PROTOKOLL>AX25-35 KANN: REJ 0 queues 0..2 again, REJ 2 acknowledges 0 and 1 before we send
        link = _three_out(self)
        link.c.handle_rx(_frame('REJ', nr=0))
        link.c.handle_rx(_frame('REJ', nr=2))
        self.assertEqual(self._queued(link), [2])
        link.c.handle_rx(_frame('RR', nr=3))
        self.assertEqual(self._queued(link), [])


class TestNrOverUnsentFrames(unittest.TestCase):
    """ fuzz case 2, deterministic: frames 3 and 4 are built (V(S) 5) but still wait for T2; a late REJ N(R) 4 from
        the last round must not acknowledge frame 3 """

    def _two_waiting(self):
        link = _three_out(self)
        c = link.c
        c.handle_rx(_frame('RR', nr=3))                 # 0..2 acknowledged
        c.tx_raw += b'y' * 200
        c.set_T2()                                      # the port holds the next frames back
        c.build_I_fm_raw_buf()
        self.assertEqual(sorted(c.tx_buf_unACK), [3, 4])
        return link

    def test_late_rej_acknowledges_nothing(self):
        link = self._two_waiting()
        link.c.handle_rx(_frame('REJ', nr=4))
        self.assertEqual(sorted(link.c.tx_buf_unACK), [3, 4])
        self.assertEqual(link.c.l3_state_id, 5)          # a single one: no reset

    def test_after_sending_the_same_n_r_counts(self):
        link = self._two_waiting()
        link.run(link.now() + 3.0)                      # T2 over, 3 and 4 went out
        self.assertEqual([o[2] for o in link.sent('I')][-2:], [3, 4])
        link.c.handle_rx(_frame('RR', nr=4))
        self.assertEqual(sorted(link.c.tx_buf_unACK), [4])

    def test_valid_n_r_over_sent_frames_still_acknowledges(self):
        link = self._two_waiting()
        link.c.handle_rx(_frame('RR', nr=3))            # acknowledges nothing new, frame 3 is the next
        self.assertEqual(sorted(link.c.tx_buf_unACK), [3, 4])
        self.assertEqual(link.c.l3_state_id, 5)


class TestSilentPeerGivesUp(unittest.TestCase):

    def test_silent_peer_disc_after_one_round(self):
        link = _three_out(self)                         # parm_N2 20 (factory)
        link.run(600)
        kinds = [o[1] for o in link.out]
        self.assertNotIn('SABM', kinds)
        self.assertNotIn('SABME', kinds)
        disc = [o[0] for o in link.out if o[1] == 'DISC']
        self.assertTrue(disc)
        self.assertLess(disc[0], 300)                   # 21 polls, T1 3 s growing to at most 30 s
        self.assertEqual(link.c.l2_end_reason, 'failed')

    def test_peer_answering_without_f_gets_the_reset(self):
        link = _three_out(self)
        link.c.parm_N2 = 3
        link.peer = lambda lk, sent: (sent[1] == 'RR' and sent[4] and sent[5] and
                                      lk.c.handle_rx(_frame('RR', nr=0)))
        link.run(60)
        self.assertIn('SABM', [o[1] for o in link.out])

    def test_answer_after_the_first_poll_counts(self):
        """ the peer sends one frame (no final) during the recovery, then nothing: alive, the reset follows """
        link = _three_out(self)
        link.c.parm_N2 = 3
        link.run(3.5)
        link.c.handle_rx(_frame('RR', nr=0))
        link.run(60)
        self.assertIn('SABM', [o[1] for o in link.out])


class TestT1Max(unittest.TestCase):

    def _conn(self, srtt_ms=1000, floor_s=3.0, max_s=30.0, jitter=0.0):
        from ax25.ax25_l3.ax25Connection import AX25Conn
        c = AX25Conn.__new__(AX25Conn)
        c.__dict__.update(my_call_str='MD1AAA', to_call_str='MD3CCC', _parm_T1_jitter=jitter, _parm_T1_min=floor_s,
                          _parm_T1_max=max_s, n2=0, IRTT=srtt_ms, tx_buf_unACK={}, tx_buf_ctl=[], tx_buf_2send=[],
                          diag=None)
        c._get_rtt = lambda: srtt_ms
        c._eax_on_air = lambda: False
        c.own_port = SimpleNamespace(port_id=0)
        return c

    def _t1(self, c, n2):
        import ax25.ax25_l3.ax25Connection as mod
        c.n2 = n2
        now = mod.time.time()
        c.set_T1()
        return c.t1 - now

    def test_growth_stops_at_the_limit(self):
        c = self._conn(srtt_ms=4000, max_s=30.0)        # base 12 s
        values = [round(self._t1(c, n2), 1) for n2 in range(0, 21)]
        self.assertEqual(values[:4], [12.0] * 4)
        self.assertEqual(values[4], 30.0)               # 12 x 8/3 = 32 -> 30
        self.assertEqual(max(values), 30.0)

    def test_base_over_the_limit_stays(self):
        c = self._conn(srtt_ms=20000, max_s=30.0)       # base 60 s, over the limit
        self.assertEqual(round(self._t1(c, 10), 1), 60.0)

    def test_random_part_after_the_limit(self):
        c = self._conn(srtt_ms=4000, max_s=30.0, jitter=0.5)
        values = [self._t1(c, 12) for _ in range(40)]
        self.assertTrue(all(30.0 - 0.01 <= v <= 45.0 + 0.01 for v in values))
        self.assertGreater(max(values), 33.0)

    def test_t1_from_the_end_of_transmission_has_the_limit_too(self):
        c = self._conn(max_s=30.0)
        c._srtt_end = 4.0                               # base 12 s
        c.n2 = 12
        self.assertEqual(round(c._t1_from_end_s(), 1), 30.0)
        c._srtt_end = 20.0                              # base 60 s stays
        self.assertEqual(round(c._t1_from_end_s(), 1), 60.0)

    def test_limits_default_schema(self):
        from ax25.ax25_l3.ax25Connection import t1_max_s, T1_MAX_MS_DEFAULT
        from ax25.ax25_ports.port_limits import PORT_LIMITS
        from cfg.default_config import getNew_port_cfg
        self.assertEqual(T1_MAX_MS_DEFAULT, 30000)
        self.assertEqual(PORT_LIMITS['parm_T1_max'], (5000, 300000))
        self.assertEqual(getNew_port_cfg()['parm_T1_max'], 30000)
        self.assertEqual(t1_max_s({}), 30.0)
        self.assertEqual(t1_max_s({'parm_T1_max': 1000}), 5.0)
        self.assertEqual(t1_max_s({'parm_T1_max': 10 ** 7}), 300.0)
        self.assertEqual(t1_max_s({'parm_T1_max': 'x'}), 30.0)
        import cfg.schema.ax25 as schema
        self.assertIn('parm_T1_max', repr(schema.ENTRIES))


if __name__ == '__main__':
    unittest.main()
