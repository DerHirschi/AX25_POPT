"""
R41 TX confirmation, stage 1 (doc/protokolle/TX_BESTAETIGUNG.md sections 4/5; source DEV-Direwolf, port part
DEV-TNC): the port reports per written frame conn.on_frame_transmitted(frame_id, t_end, source). With 'ptt' T1 counts
from the real end of transmission instead of from the queueing; 'none' changes nothing.
The real state machine with a virtual clock (the link helper of the FBB replay); the port is played here: each frame
it takes gets a new frame.tx_frame_id, as DEV-TNC's port does before writing.
"""
import itertools
import unittest

import cli  # noqa: F401  (import order)
from tests.test_ax25_fbb_live_2212 import _Link, _frame, setUpModule, tearDownModule  # noqa: F401


class _ConfLink(_Link):
    """ every frame the 'port' takes gets a frame_id; sent: [(frame_id, frame object, t)] """

    def __init__(self, **kw):
        super().__init__(**kw)
        self._ids = itertools.count(1)
        self.taken = []

    def _flush(self):
        c = self.c
        if not c.closed and self.clock.now >= c.t2:
            for f in list(c.tx_buf_ctl) + list(c.tx_buf_2send):
                f.tx_frame_id = next(self._ids)
                self.taken.append((f.tx_frame_id, f, self.clock.now))
        super()._flush()

    def ids(self, flag, **want):
        out = []
        for fid, f, _t in self.taken:
            k = f.ctl_byte
            if k.flag == flag and all(getattr(k, a) == v for a, v in want.items()):
                out.append(fid)
        return out

    def confirm(self, fid, after_s, source='ptt'):
        """ the port: frame fid left the transmitter after_s after now """
        self.c.on_frame_transmitted(fid, self.clock.now + after_s if source == 'ptt' else None, source)


class Base(unittest.TestCase):
    def burst(self, n=360, **kw):
        link = _ConfLink(**kw)
        self.addCleanup(link.stop)
        link.connect_and_send(n)
        link.run(0.1)
        self.assertEqual(len(link.ids('I')), 3)
        return link


class TestRules(Base):
    def test_none_changes_nothing(self):
        """ rule 1: no confirmation, T1 as from the queueing """
        link = self.burst()
        t1 = link.c.t1
        link.confirm(link.ids('I')[-1], 0, source='none')
        self.assertEqual(link.c.t1, t1)

    def test_ptt_moves_t1_to_end_of_transmission(self):
        """ rule 2: T1 = t_end + the duration set_T1 computed (start value: the estimate of today) """
        link = self.burst()
        dur = link.c.t1 - link.taken[-1][2]             # set_T1 when the last I frame was queued
        link.confirm(link.ids('I')[-1], 2.5)            # the TNC sent the burst 2.5 s later (busy channel)
        self.assertAlmostEqual(link.c.t1, link.clock.now + 2.5 + link.c._t1_dur, places=6)
        self.assertGreater(link.c.t1, link.taken[-1][2] + dur)

    def test_no_repeat_while_the_tnc_still_holds_the_frames(self):
        """ the point of it: T1 counted from the queueing ran out while the frames waited in the TNC; with the end of
            transmission it does not, no poll goes out (before: poll at 3.0 s while the frames were not even sent) """
        link = self.burst()
        link.confirm(link.ids('I')[-1], 2.9)
        link.run(3.5)
        self.assertEqual(link.sent('RR'), [])
        self.assertEqual(link.c.l3_state_id, 5)
        without = self.burst()
        without.run(3.5)
        self.assertEqual(len(without.sent('RR')), 1)     # counter-check: the poll of today

    def test_only_the_frame_that_started_t1(self):
        """ rule 3: an earlier I frame of the burst moves nothing, the last one does """
        link = self.burst()
        t1 = link.c.t1
        first, _second, last = link.ids('I')
        link.confirm(first, 1.0)
        self.assertEqual(link.c.t1, t1)
        link.confirm(last, 1.0)
        self.assertNotEqual(link.c.t1, t1)

    def test_once_per_start(self):
        link = self.burst()
        last = link.ids('I')[-1]
        link.confirm(last, 1.0)
        t1 = link.c.t1
        link.confirm(last, 2.0)
        self.assertEqual(link.c.t1, t1)

    def test_response_rr_moves_nothing(self):
        """ rule 3: a confirmed RR response (no P) does not lengthen the wait for an open I frame """
        link = self.burst()
        link.run(0.5, [(0.3, _frame('I', nr=0, ns=0, data=b'hi'))])    # the peer's I frame: our RR (response)
        rr = link.ids('RR', pf=False)
        self.assertTrue(rr)
        t1 = link.c.t1
        link.confirm(rr[-1], 1.0)
        self.assertEqual(link.c.t1, t1)

    def test_stopped_t1_stays_stopped(self):
        """ T1 only moves, it never starts: all acknowledged (t1 0), a late confirmation changes nothing """
        link = self.burst()
        last = link.ids('I')[-1]
        link.run(0.5, [(0.3, _frame('RR', nr=3))])
        self.assertEqual(link.c.t1, 0)
        link.confirm(last, 0.1)
        self.assertEqual(link.c.t1, 0)

    def test_poll_confirmed_moves_t1(self):
        """ rule 3: a command with P (the T1 poll) starts T1 too; its confirmation moves it """
        link = self.burst()
        link.run(3.2)
        poll = link.ids('RR', pf=True, cmd=True)
        self.assertEqual(len(poll), 1)
        t1 = link.c.t1
        link.confirm(poll[0], 1.5)
        self.assertGreater(link.c.t1, t1)

    def test_unknown_or_missing_id_is_harmless(self):
        link = self.burst()
        t1 = link.c.t1
        link.confirm(999999, 1.0)
        link.c.on_frame_transmitted(None, None, 'ptt')
        link.c.on_frame_transmitted(1, 'x', 'ptt')
        self.assertEqual(link.c.t1, t1)


class TestEstimator(Base):
    def test_sample_from_end_of_transmission(self):
        """ the answer time is measured from the confirmed end; T1 from the next end uses 3 x of it, not below the
            floor of the port (rule 5) """
        link = self.burst()                              # T1 (floor 3 s) still runs when the RR comes: no poll
        link.confirm(link.ids('I')[-1], 0.2)
        link.run(1.6, [(1.5, _frame('RR', nr=3))])       # acknowledged 1.2 s after the end (now 1.5 - end 0.3)
        self.assertAlmostEqual(link.c._srtt_end, 1.2, delta=TICK_TOL)
        self.assertAlmostEqual(link.c._t1_from_end_s(), 3 * link.c._srtt_end, delta=1e-9)
        link.c._parm_T1_min = 0.5                       # s
        link.c._srtt_end = 0.05
        self.assertEqual(link.c._t1_from_end_s(), 0.5)  # the floor
        link.c.n2 = 5
        self.assertAlmostEqual(link.c._t1_from_end_s(), 0.5 * 9 / 3)   # retry growth as set_T1

    def test_karn_no_sample_from_a_repeated_frame(self):
        """ rule 4: frames 1 and 2 went out again after the poll; their acknowledgement gives no sample """
        link = self.burst()
        link.run(3.2)
        link.run(3.6, [(3.3, _frame('RR', nr=1, pf=True))])          # final: only frame 0 arrived
        self.assertEqual(len(link.ids('I')), 5)
        for fid in link.ids('I'):
            link.confirm(fid, 0.05)
        link.run(4.0, [(3.9, _frame('RR', nr=3))])
        self.assertIsNone(link.c._srtt_end)
        self.assertEqual(link.c.__dict__.get('_tx_end', {}), {})

    def test_no_sample_from_an_ack_after_our_poll(self):
        """ Plan-Protokoll SOLL: the final to our T1 poll holds the wait for T1; it gives no sample (2.2: SRT only
            with RC = 0). Before: _srtt_end 4.1 s, T1 from the end 12.3 s """
        link = self.burst()
        link.confirm(link.ids('I')[-1], 0.2)
        link.run(3.5)
        self.assertEqual(link.c.l3_state_id, 7)                         # T1 ran out: polled
        link.run(4.5, [(4.4, _frame('RR', nr=3, pf=True))])
        self.assertIsNone(link.c._srtt_end)
        self.assertEqual(link.c.__dict__.get('_tx_end', {}), {})

    def test_no_sample_from_a_report_after_our_poll(self):
        """ Plan-Protokoll NIT: the 'ptt' report of an open frame comes only after our poll (the TNC held it on a
            busy channel): no end time, the final gives no sample """
        link = self.burst()
        link.run(3.5)
        self.assertEqual(link.c.l3_state_id, 7)
        link.confirm(link.ids('I')[-1], 0.0)
        self.assertEqual(link.c.__dict__.get('_tx_end', {}), {})
        link.run(4.5, [(4.4, _frame('RR', nr=3, pf=True))])
        self.assertIsNone(link.c._srtt_end)

    def test_one_sample_per_acknowledgement(self):
        """ Plan-Protokoll KANN: an RR over a burst is one sample, from the newest frame (ends 0.1/0.2/0.3 s, RR at
            1.3 s: 1.0 s), not one per frame (before: 1.2, 1.1, 1.0 averaged to about 1.17) """
        link = self.burst()
        for k, fid in enumerate(link.ids('I')):
            link.confirm(fid, 0.0 + 0.1 * k)
        link.run(1.4, [(1.3, _frame('RR', nr=3))])
        self.assertAlmostEqual(link.c._srtt_end, 1.0, delta=0.02)

    def test_eax_block_is_kept(self):
        """ rule 5: on air with EAX the block time still holds after a move """
        link = self.burst()
        link.c._eax_on_air = lambda: True
        link.c._t1_block_s = lambda: 50.0
        link.confirm(link.ids('I')[-1], 0.1)
        self.assertGreaterEqual(link.c.t1, link.clock.now + 50.0)


class TestPortMapsFrameToLink(unittest.TestCase):
    """ ax25Port (DEV-TNC's interface): each frame of a link carries tx_conn when it goes to the driver """

    def test_tx_connection_buf_marks_frames(self):
        from portgroup_sim import _make_port
        link = _ConfLink()
        self.addCleanup(link.stop)
        link.connect_and_send(10)
        link.c.build_I_fm_raw_buf()
        port = _make_port(1, 9600)
        taken = []
        port.tx = lambda frame: taken.append(frame)
        port.connections = {'x': link.c}
        port._dama_may_send = port._dama_m_may_send = lambda conn, buf: True
        link.c.t2 = 0
        port._tx_connection_buf()
        self.assertTrue(taken)
        self.assertTrue(all(getattr(f, 'tx_conn', None) is link.c for f in taken))



class TestHoldWhileAtTheTnc(Base):
    """ section 5 rule 6 (R42, decision DEV-Plan-Protokoll 22.12.): T1 runs out while its anchor still waits at the
        TNC (port.is_frame_pending True, pull): T1 again 1 s later, no poll, no RC + 1. Default port without the
        method, or False/None: today's behaviour. """

    def held(self, answer=True):
        link = self.burst()
        waiting = {link.ids('I')[-1]}
        asked = []

        def is_frame_pending(frame_id):
            asked.append(frame_id)
            return answer if frame_id in waiting else None
        link.c.own_port.is_frame_pending = is_frame_pending
        return link, waiting, asked

    def test_no_poll_while_the_anchor_waits(self):
        link, _waiting, asked = self.held()
        link.run(10.0)
        self.assertEqual(link.sent('RR'), [])
        self.assertEqual((link.c.l3_state_id, link.c.n2), (5, 0))
        self.assertEqual(set(asked), {link.ids('I')[-1]})       # only the anchor is asked
        self.assertGreater(link.c.t1, link.clock.now)
        self.assertLessEqual(link.c.t1 - link.clock.now, 1.0 + TICK_TOL)

    def test_ptt_ends_the_hold(self):
        """ the frame went: T1 from the end of transmission (rule 2), later its expiry polls as today """
        link, waiting, _asked = self.held()
        link.run(6.0)
        waiting.clear()
        link.confirm(link.ids('I')[-1], 0.0)
        self.assertAlmostEqual(link.c.t1, link.clock.now + link.c._t1_dur, places=6)
        link.run(6.0 + link.c._t1_dur + 0.2)
        self.assertEqual(len(link.sent('RR')), 1)
        self.assertEqual(link.c.l3_state_id, 7)

    def test_none_ends_the_hold(self):
        """ 'none' (the tracker gave up): the port answers None, T1 runs out at the next check, poll as today """
        link, waiting, _asked = self.held()
        link.run(6.0)
        waiting.clear()
        link.confirm(link.ids('I')[-1], 0.0, source='none')
        link.run(7.1)
        self.assertEqual(len(link.sent('RR')), 1)

    def test_false_or_none_is_todays_behaviour(self):
        for answer in (False, None):
            with self.subTest(answer=answer):
                link, _waiting, _asked = self.held(answer)
                link.run(3.5)
                self.assertEqual(len(link.sent('RR')), 1)       # the poll at 3 s, as without the method

    def test_at_most_150_s_per_t1_start(self):
        link, _waiting, _asked = self.held()
        link.run(152.5)                                  # first hold at 3 s (T1), the limit at 153 s
        self.assertEqual(link.sent('RR'), [])
        link.run(154.5)
        self.assertEqual(len(link.sent('RR')), 1)
        self.assertEqual(link.c.n2, 1)

    def test_port_error_is_todays_behaviour(self):
        link = self.burst()

        def broken(_frame_id):
            raise RuntimeError('port gone')
        link.c.own_port.is_frame_pending = broken
        link.run(3.5)
        self.assertEqual(len(link.sent('RR')), 1)

TICK_TOL = 0.06

if __name__ == '__main__':
    unittest.main()
