"""
TX confirmation section 7a / rule 6, total cap per link (PLAN-PROTOKOLL>AX25-37 b, MUSS R42): T1 is held while its
anchor still waits at the TNC, at most TX_HOLD_MAX_S per T1 start - and now at most TX_HOLD_TOTAL_S per link since
the peer was heard last. A permanent carrier with a silent peer held N2 x 150 s (about 1 h with N2 20) before the
link gave up; with the cap about 300 s + the normal N2 round (about 10 min).
Calls MD<n>xxx (tests/test_ax25_fbb_live_2212).
"""
import logging
import unittest

from ax25.ax25_l3 import ax25Connection
from tests.test_ax25_fbb_live_2212 import _frame, setUpModule, tearDownModule  # noqa: F401
from tests.test_ax25_tx_confirm_r41 import Base


class TestTotalCap(Base):
    def carrier(self, n2=20):
        """ every frame stays at the TNC (permanent carrier), the peer is silent """
        link = self.burst()
        link.c.parm_N2 = n2
        link.c.own_port.is_frame_pending = lambda frame_id: True
        return link

    def polls(self, link, t0, t1):
        return [fid for fid, f, t in link.taken
                if f.ctl_byte.flag == 'RR' and f.ctl_byte.pf and t0 <= t - link.t0 < t1]

    def test_gives_up_in_time(self):
        link = self.carrier()
        logging.disable(logging.NOTSET)         # the module turns logging off (test_ax25_fbb_live_2212)
        self.addCleanup(logging.disable, logging.CRITICAL)
        with self.assertLogs('PoPT', 'INFO') as cm:
            link.run(1000.0)
        self.assertTrue(link.c.closed or link.c.l3_state_id < 5, 'the link still runs after 1000 s')
        told = [line for line in cm.output if 'TX_HOLD_TOTAL_S' in line]
        self.assertEqual(len(told), 1)

    def test_first_hold_as_before(self):
        """ the cap per T1 start is still the first limit: no poll before 153 s """
        link = self.carrier()
        link.run(152.5)
        self.assertEqual(self.polls(link, 0, 152.5), [])

    def test_held_at_most_the_total(self):
        link = self.carrier()
        link.run(330.0)
        self.assertGreaterEqual(link.c._hold_total_s, ax25Connection.TX_HOLD_TOTAL_S)
        self.assertLess(link.c._hold_total_s, ax25Connection.TX_HOLD_TOTAL_S + 2.0)
        self.assertTrue(self.polls(link, 307.0, 330.0), 'T1 should run again after the total')

    def test_progress_gives_a_new_budget(self):
        link = self.carrier()
        link.run(330.0)
        link.run(331.0, [(330.5, _frame('RR', nr=0))])          # the peer is heard (no acknowledgement)
        link.run(420.0)
        self.assertEqual(self.polls(link, 340.0, 420.0), [])     # held again (up to 150 s per T1 start)
        silent = self.carrier()
        silent.run(420.0)
        self.assertTrue(self.polls(silent, 340.0, 420.0))        # counter-check: without the frame T1 runs

    def test_short_foreign_carrier_unchanged(self):
        """ 10 s carrier, then the burst goes: held, then T1 from the end of transmission as before """
        link = self.burst()
        waiting = set(link.ids('I'))
        link.c.own_port.is_frame_pending = lambda frame_id: frame_id in waiting
        link.run(10.0)
        self.assertEqual(self.polls(link, 0, 10.0), [])
        waiting.clear()
        link.confirm(link.ids('I')[-1], 0.0)
        link.run(10.0 + link.c._t1_dur + 0.2)
        self.assertEqual(len(self.polls(link, 10.0, 20.0)), 1)
        self.assertLess(link.c._hold_total_s, ax25Connection.TX_HOLD_TOTAL_S)


if __name__ == '__main__':
    unittest.main()
