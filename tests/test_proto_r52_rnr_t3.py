"""
DEV-Testwache R52, against doc/protokolle/AX25_RNR_HOEFLICHKEIT.md 3.4a (own T3 while the courtesy lasts):
T3_eff = max(own T3, peer T3 (estimate, usable), max_s + rr_min_s); a running T3 is not shortened; no T3 poll of ours
in a courtesy period; at the end T3 restarts with the own value from that moment; only T3 (T1, N2 untouched); other
reasons keep today's T3. A real PoPT link (virtual clock) of tests/test_ax25_fbb_live_2212.
"""
import logging
import unittest

from tests.test_ax25_fbb_live_2212 import _frame
from tests.test_proto_r52_rnr_reasons import make_link, peer_i


def setUpModule():
    logging.disable(logging.CRITICAL)


def tearDownModule():
    logging.disable(logging.NOTSET)


def _own_polls(link, since=0):
    """ our polls: RR/RNR command with P """
    return [o for o in link.out[since:] if o[1] in ('RR', 'RNR') and o[4] and o[5]]


class _T3(unittest.TestCase):
    def link(self, own_t3=10.0, **kw):
        link = make_link(self, **kw)
        link.c._parm_T3 = float(own_t3)
        link.run(1.0, [peer_i(0, 0.5)])
        self.assertTrue(link.c.t3, 'precondition: idle link, T3 runs')
        self.assertFalse(link.c.t1)
        return link

    def t3(self, link):
        return round(link.c.t3 - link.t0, 2)


class TestT3Value(_T3):

    def test_own_below_the_courtesy_span(self):
        link = self.link(own_t3=30)
        link.run(2.0)
        link.c.courtesy_heard()
        self.assertAlmostEqual(self.t3(link), 2.0 + 120 + 10, delta=0.06)

    def test_own_above_the_courtesy_span(self):
        link = self.link(own_t3=400)
        link.run(2.0)
        link.c.courtesy_heard()
        self.assertGreaterEqual(self.t3(link), 2.0 + 400 - 0.06)

    def test_settings_of_the_link_count(self):
        link = self.link(own_t3=30, parm_rnr_courtesy_max_s=50, parm_rnr_courtesy_rr_min_s=20)
        link.run(2.0)
        link.c.courtesy_heard()
        self.assertAlmostEqual(self.t3(link), 2.0 + 70, delta=0.06)

    def test_no_peer_estimate_in_the_formula(self):
        """ KOORDINATION R52 decision 1: T3_eff = max(own T3, max_s + rr_min_s); courtesy_peer_t3 and
            PeerParamsStore.courtesy_t3() are gone, a value set from outside changes nothing """
        from UserDB import peer_params
        self.assertFalse(hasattr(peer_params.PeerParamsStore, 'courtesy_t3'))
        link = self.link(own_t3=30)
        self.assertNotIn('courtesy_peer_t3', link.c.__dict__)
        for value in (None, 300.0):
            with self.subTest(value):
                link = self.link(own_t3=30)
                link.c.courtesy_peer_t3 = value
                link.run(2.0)
                link.c.courtesy_heard()
                self.assertAlmostEqual(self.t3(link), 2.0 + 130, delta=0.06)

    def test_running_t3_not_shortened(self):
        link = self.link(own_t3=30)
        link.c.t3 = link.t0 + 900.0
        link.c.courtesy_heard()
        self.assertAlmostEqual(self.t3(link), 900.0, delta=0.01)

    def test_peer_frame_during_courtesy_keeps_it_long(self):
        """ a frame of the peer restarts T3 (as today) - with the courtesy value, not the own one """
        link = self.link(own_t3=10)
        link.c.courtesy_heard()
        link.run(5.0, [(4.0, _frame('RR', nr=0, pf=True, cmd=True))])
        self.assertGreaterEqual(self.t3(link), 4.0 + 130 - 0.06)

    def test_other_reasons_keep_todays_t3(self):
        for reason in ('ft', 'app', 'digi', 'user'):
            with self.subTest(reason):
                link = self.link(own_t3=10)
                link.c.set_busy(reason, True)
                self.assertLessEqual(self.t3(link), 1.0 + 10 + 0.06)

    def test_t1_and_n2_untouched(self):
        link = self.link(own_t3=10)
        link.c.tx_raw += b'x' * 300
        link.run(1.5)
        t1, n2 = link.c.t1, link.c.n2
        self.assertTrue(t1)
        link.c.courtesy_heard()
        self.assertEqual((link.c.t1, link.c.n2), (t1, n2))


class TestEnd(_T3):

    def test_t3_from_the_end_with_the_own_value(self):
        link = self.link(own_t3=10)
        link.c.courtesy_heard()                        # t 1.0, hold 10 s
        link.run(11.5)
        self.assertEqual(link.c.busy_reasons(), ())
        self.assertAlmostEqual(self.t3(link), 11.0 + 10, delta=0.16)

    def test_courtesy_removed_while_ft_stays(self):
        """ 3.4a: when the reason 'courtesy' is removed, T3 goes back to the own value (also with 'ft' left) """
        link = self.link(own_t3=10)
        link.c.courtesy_heard()
        link.c.set_busy('ft', True)
        link.run(11.5)
        self.assertEqual(link.c.busy_reasons(), ('ft',))
        self.assertAlmostEqual(self.t3(link), 11.0 + 10, delta=0.16)

    def test_upper_limit_end(self):
        link = self.link(own_t3=10, parm_rnr_courtesy_max_s=30, parm_rnr_courtesy_rr_min_s=10)
        link.c.courtesy_heard()                        # start t 1.0
        for t in range(3, 31, 3):
            link.run(float(t))
            link.c.courtesy_heard()
        link.run(31.3)                                 # upper limit at 31.0
        self.assertEqual(link.c.busy_reasons(), ())
        self.assertEqual(link.c.courtesy_stats()['max_ends'], 1)
        self.assertAlmostEqual(self.t3(link), 31.0 + 10, delta=0.16)

    def test_t1_running_at_the_start_then_ack(self):
        """ T1 runs (own frames out) when the courtesy starts; the ack stops T1, T3 starts: with the courtesy value """
        link = self.link(own_t3=10)
        link.c.tx_raw += b'x' * 100
        link.run(1.5)
        self.assertTrue(link.c.tx_buf_unACK)
        link.c.courtesy_heard()
        ns = max(link.c.tx_buf_unACK)
        link.run(2.5, [(2.0, _frame('RR', nr=(ns + 1) % 8, pf=False, cmd=False))])
        self.assertFalse(link.c.tx_buf_unACK)
        self.assertIn('courtesy', link.c.busy_reasons())
        if link.c.t3:
            self.assertGreaterEqual(self.t3(link), 2.0 + 130 - 0.06)


class TestNoPollStorm(_T3):
    """ 3.4a: no T3 poll of ours falls into a courtesy period; 10.13 """

    def test_silent_peer_long_courtesy(self):
        link = self.link(own_t3=10, parm_rnr_courtesy_max_s=300)
        start = len(link.out)
        for t in range(2, 101, 5):                     # foreign traffic every 5 s up to t 97
            link.run(float(t))
            link.c.courtesy_heard()
        link.run(106.9)                                # the hold ends at 107
        self.assertIn('courtesy', link.c.busy_reasons())
        self.assertEqual(_own_polls(link, start), [], 'own T3 poll in the courtesy period')
        link.run(107.3)
        self.assertEqual(link.c.busy_reasons(), ())
        link.run(116.8)
        self.assertEqual(_own_polls(link, start), [], 'T3 must run the own value from the end (107 + 10)')
        link.run(118.0)
        self.assertEqual(len(_own_polls(link, start)), 1, 'T3 own value after the courtesy')

    def test_peer_polls_only_finals_of_ours(self):
        link = self.link(own_t3=10, parm_rnr_courtesy_max_s=300)
        start = len(link.out)
        events = [(float(t), _frame('RR', nr=0, pf=True, cmd=True)) for t in range(4, 60, 6)]
        link.c.courtesy_heard()
        for t in range(3, 60, 4):
            link.run(float(t), [e for e in events if t - 4 <= e[0] < t])
            link.c.courtesy_heard()
        self.assertEqual(_own_polls(link, start), [])
        finals = [o for o in link.out[start:] if o[1] == 'RNR' and o[4] and not o[5]]
        self.assertEqual(len(finals), len([e for e in events if e[0] < 59]))

    def test_without_courtesy_t3_polls(self):
        """ counter check of the fixture: without the courtesy the own T3 polls after 10 s """
        link = self.link(own_t3=10, on=False)
        start = len(link.out)
        link.run(13.0)
        self.assertEqual(len(_own_polls(link, start)), 1)


if __name__ == '__main__':
    unittest.main()
