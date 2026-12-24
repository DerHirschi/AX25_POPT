"""
DEV-Testwache R52, against doc/protokolle/AX25_RNR_HOEFLICHKEIT.md 3.1 (busy reasons), 3.5 (end of the link) and
section 9 (users: pipe 'app', file transfer 'ft', GUI 'user', managed digi 'digi'). Written from the spec, not from
the tests of DEV-AX25. A real PoPT link (state machine, virtual clock) of tests/test_ax25_fbb_live_2212 (_Link).
Calls: MD1AAA own station, MD1BBB the peer of the link.

Also the helpers of the other test_proto_r52_rnr_* modules (no test classes are imported from here).
"""
import logging
import unittest

from ax25.ax25_ft.ax25FileTransfer import FileTransport
from ax25.ax25_util.pipe_endpoint import ConnPipeEndpoint
from tests.test_ax25_fbb_live_2212 import _Link, _frame
from ax25.ax25_l3 import ax25Connection  # noqa: E402

REASONS = ('app', 'digi', 'ft', 'user', 'courtesy')


# R53 (AX25_PEER_RESET.md 2a): a SABM less than 3 s after the last one of the peer is a repeat (UA only). These
# tests reset the link by SABM right after the connect: make_link lets the clock run SETTLE_S past the connect
# SABM and counts the test time from there (the rule stays on).
SETTLE_S = 3.05


def setUpModule():
    logging.disable(logging.CRITICAL)


def tearDownModule():
    logging.disable(logging.NOTSET)


def settle(link, secs=SETTLE_S):
    """ the connect SABM secs before the test time 0: run the clock on and move t0 along """
    if secs:
        start = link.now()
        link.run(start + secs)
        link.t0 += secs


# ---------------------------------------------------------------- helpers (also for the other r52 modules)
def make_link(test, on=True, **kw):
    """ an incoming link, up (SABM at t 0, UA sent); on: set_courtesy(on), None = the port's setting """
    link = _Link(**kw)
    test.addCleanup(link.stop)
    link.run(0.01, [(0, _frame('SABM', pf=True, cmd=True))])
    settle(link)
    if on is not None:
        link.c.set_courtesy(on)
    return link


def peer_i(ns, t, pf=False, nr=0):
    return t, _frame('I', ns=ns, nr=nr, pf=pf, cmd=True, data=b'abc')


def rx_now(link, frame):
    link.c.handle_rx(frame)


def s_frames(link, since=0):
    """ S frames sent from index since: (t, flag, nr, pf, cmd) """
    return [(o[0], o[1], o[3], o[4], o[5]) for o in link.out[since:] if o[1] in ('RR', 'RNR', 'REJ')]


def flags(link, since=0):
    return [o[1] for o in link.out[since:]]


def active_link(test, **kw):
    """ a courteous link whose peer just sent an I frame (t 0.5), all answered by t 1.0 """
    link = make_link(test, **kw)
    link.run(1.0, [peer_i(0, 0.5)])
    return link


class TestEachReasonAlone(unittest.TestCase):
    """ 3.1: RNR goes out when the set becomes non-empty, RR when it becomes empty - for every fixed reason """

    def test_every_reason(self):
        for reason in REASONS:
            with self.subTest(reason):
                link = active_link(self)
                n = len(link.out)
                link.c.set_busy(reason, True)
                link.run(1.3)
                self.assertEqual(flags(link, n), ['RNR'])
                self.assertTrue(link.c.is_RNR)
                self.assertEqual(link.c.busy_reasons(), (reason,))
                self.assertEqual(link.c.l3_state_id, 8)
                link.c.set_busy(reason, False)
                link.run(1.6)
                self.assertEqual(flags(link, n), ['RNR', 'RR'])
                self.assertFalse(link.c.is_RNR)
                self.assertEqual(link.c.busy_reasons(), ())
                self.assertEqual(link.c.l3_state_id, 5)

    def test_rnr_and_rr_carry_v_r_and_are_responses(self):
        link = active_link(self)
        n = len(link.out)
        link.c.set_busy('app', True)
        link.run(1.3)
        link.c.set_busy('app', False)
        link.run(1.6)
        out = s_frames(link, n)
        self.assertEqual([(f, nr, pf, cmd) for _t, f, nr, pf, cmd in out], [('RNR', 1, False, False),
                                                                           ('RR', 1, False, False)])


class TestSeveralReasons(unittest.TestCase):
    """ 3.1: adding or removing a reason while others are still set sends nothing """

    def test_all_pairs_independent(self):
        for first in REASONS:
            for second in REASONS:
                if first == second:
                    continue
                with self.subTest(first=first, second=second):
                    link = active_link(self)
                    c = link.c
                    n = len(link.out)
                    c.set_busy(first, True)
                    link.run(1.2)
                    c.set_busy(second, True)
                    link.run(1.4)
                    c.set_busy(first, False)
                    link.run(1.6)
                    self.assertEqual(flags(link, n), ['RNR'], 'the second reason holds the peer')
                    self.assertEqual(c.busy_reasons(), (second,))
                    self.assertTrue(c.is_RNR)
                    c.set_busy(second, False)
                    link.run(1.8)
                    self.assertEqual(flags(link, n), ['RNR', 'RR'])

    def test_same_reason_twice_is_one_reason(self):
        """ a set of reasons: setting 'ft' twice sends one RNR, one removal ends it """
        link = active_link(self)
        n = len(link.out)
        link.c.set_busy('ft', True)
        link.run(1.2)
        link.c.set_busy('ft', True)
        link.run(1.4)
        self.assertEqual(flags(link, n), ['RNR'])
        link.c.set_busy('ft', False)
        link.run(1.6)
        self.assertEqual(flags(link, n), ['RNR', 'RR'])

    def test_removing_a_reason_never_set_sends_nothing(self):
        link = active_link(self)
        n = len(link.out)
        for reason in REASONS:
            link.c.set_busy(reason, False)
        link.c.unset_RNR()
        link.run(1.5)
        self.assertEqual(flags(link, n), [])
        self.assertFalse(link.c.is_RNR)

    def test_status_names_the_reasons(self):
        link = active_link(self)
        link.c.set_busy('courtesy', True)
        link.c.set_busy('ft', True)
        link.c.set_busy('app', True)
        self.assertEqual(set(link.c.busy_reasons()), {'courtesy', 'ft', 'app'})
        self.assertEqual(len(link.c.busy_reasons()), 3)


class TestOldCallersAndApi(unittest.TestCase):
    """ 3.1: set_RNR / unset_RNR stay for old callers as the reason 'user'; request_rnr(reason, on) (3.1, 9) """

    def test_set_rnr_is_user_and_does_not_release_ft(self):
        link = active_link(self)
        c = link.c
        n = len(link.out)
        c.set_busy('ft', True)
        c.set_RNR()
        self.assertEqual(set(c.busy_reasons()), {'ft', 'user'})
        c.unset_RNR()
        link.run(1.5)
        self.assertEqual(flags(link, n), ['RNR'], 'unset_RNR (GUI button off) must not release the file transfer')
        self.assertEqual(c.busy_reasons(), ('ft',))

    def test_request_rnr_order_on_reason(self):
        """ KOORDINATION R52 (RNR-1): the code order request_rnr(on, reason) stays, the spec follows it """
        c = active_link(self).c
        c.request_rnr(True, 'user')
        self.assertEqual(c.busy_reasons(), ('user',))
        c.request_rnr(False, 'user')
        self.assertEqual(c.busy_reasons(), ())
        self.assertFalse(c.is_RNR)

    def test_swapped_call_fails_loudly(self):
        """ R52-RNR-1: a swapped call (spec order of 1de4f6e43) raises TypeError and sets no reason """
        c = active_link(self).c
        calls = [(c.request_rnr, ('user', True)), (c.request_rnr, ('user', False)), (c.request_rnr, ('ft', 1)),
                 (c.set_busy, (True, 'user')), (c.set_busy, ('user', 'on'))]
        for fnc, args in calls:
            with self.subTest(fnc=fnc.__name__, args=args):
                with self.assertRaises(TypeError):
                    fnc(*args)
                self.assertEqual(c.busy_reasons(), ())
                self.assertFalse(c.is_RNR)

    def test_request_rnr_pipe_default_is_app(self):
        """ the pipe (1fa95dea3) calls request_rnr(on): the reason 'app' (spec 9) """
        link = active_link(self)
        link.c.request_rnr(True)
        self.assertEqual(link.c.busy_reasons(), ('app',))
        link.c.request_rnr(False)
        self.assertEqual(link.c.busy_reasons(), ())

    def test_unknown_reason_name(self):
        """ 3.1 names fixed reasons; a typo must not keep the link busy unseen: it is at least shown in the status """
        link = active_link(self)
        link.c.set_busy('ftx', True)
        self.assertIn('ftx', link.c.busy_reasons())
        link.c.set_busy('ftx', False)
        self.assertEqual(link.c.busy_reasons(), ())


class TestPipeUsesApp(unittest.TestCase):
    """ 935306e52 / 1fa95dea3, spec 9: the pipe holds the peer with 'app' """

    def _pipe(self):
        ep = object.__new__(ConnPipeEndpoint)
        ep._rnr = False
        return ep

    def test_pipe_full_then_ft_end(self):
        link = active_link(self)
        ep = self._pipe()
        n = len(link.out)
        ep._set_rnr(link.c, True)
        self.assertEqual(link.c.busy_reasons(), ('app',))
        link.c.set_busy('courtesy', True)
        link.c.set_busy('courtesy', False)
        link.run(1.5)
        self.assertEqual(flags(link, n), ['RNR'], 'the courtesy ending must not release the full pipe')
        ep._set_rnr(link.c, False)
        link.run(1.8)
        self.assertEqual(flags(link, n), ['RNR', 'RR'])

    def test_pipe_release_keeps_user(self):
        link = active_link(self)
        ep = self._pipe()
        link.c.set_RNR()
        ep._set_rnr(link.c, True)
        ep._set_rnr(link.c, False)
        self.assertEqual(link.c.busy_reasons(), ('user',))
        self.assertTrue(link.c.is_RNR)


class TestFileTransferUsesFt(unittest.TestCase):
    """ 935306e52, spec 9: the file transfer holds the peer with 'ft'; the courtesy is a second reason """

    def _ft(self, conn):
        ft = object.__new__(FileTransport)
        ft.connection = conn
        ft.can_rnr = False
        ft._rnr_by_ft = False
        ft.pause = False
        ft._pause_wait_saved = False
        ft.param_wait = 0
        ft.tmp_param_wait = 0
        ft.last_tx = 0
        ft.log_prefix = lambda: 'FT'
        return ft

    def test_pause_courtesy_end_no_rr(self):
        link = active_link(self)
        ft = self._ft(link.c)
        n = len(link.out)
        ft.pause = True
        ft.ft_switch_rnr()
        self.assertEqual(link.c.busy_reasons(), ('ft',))
        link.c.set_busy('courtesy', True)
        link.run(1.2)
        link.c.set_busy('courtesy', False)
        link.run(1.5)
        self.assertEqual(flags(link, n), ['RNR'], 'courtesy end during the FT pause: no RR')
        ft.pause = False
        ft.ft_switch_rnr()
        link.run(1.8)
        self.assertEqual(flags(link, n), ['RNR', 'RR'])

    def test_ft_end_keeps_user_and_digi(self):
        for other in ('user', 'digi', 'app', 'courtesy'):
            with self.subTest(other):
                link = active_link(self)
                ft = self._ft(link.c)
                ft.pause = True
                ft.ft_switch_rnr()
                link.c.set_busy(other, True)
                ft._release_rnr()
                self.assertEqual(link.c.busy_reasons(), (other,))
                self.assertTrue(link.c.is_RNR)

    def test_ft_end_releases_its_own(self):
        link = active_link(self)
        ft = self._ft(link.c)
        n = len(link.out)
        ft.pause = True
        ft.ft_switch_rnr()
        link.run(1.2)
        ft._release_rnr()
        link.run(1.5)
        self.assertEqual(flags(link, n), ['RNR', 'RR'])
        self.assertEqual(link.c.busy_reasons(), ())

    def test_ft_does_not_take_over_a_foreign_rnr(self):
        """ an RNR of the GUI button before the transfer is not the transfer's: its end leaves it """
        link = active_link(self)
        link.c.set_RNR()
        ft = self._ft(link.c)
        ft._release_rnr()
        self.assertEqual(link.c.busy_reasons(), ('user',))


class TestEndOfLink(unittest.TestCase):
    """ 3.5: DISC, DM, link reset, N2 failure - nothing is sent for the courtesy; the courtesy does not survive """

    def _holding(self, extra=()):
        link = active_link(self)
        link.c.courtesy_heard()
        for reason in extra:
            link.c.set_busy(reason, True)
        link.run(1.5)
        self.assertIn('courtesy', link.c.busy_reasons())
        return link

    def test_disc_while_holding(self):
        link = self._holding(('ft',))
        n = len(link.out)
        link.run(3.0, [(1.6, _frame('DISC', pf=True, cmd=True))])
        self.assertEqual(flags(link, n), ['UA'])
        link.run(20.0)
        self.assertNotIn('RR', flags(link, n))
        self.assertNotIn('RNR', flags(link, n))
        self.assertFalse(link.c.courtesy_stats()['holding'], 'courtesy timer left running after DISC')
        self.assertNotIn('courtesy', link.c.busy_reasons())

    def test_dm_while_holding(self):
        link = self._holding()
        n = len(link.out)
        link.run(3.0, [(1.6, _frame('DM', pf=True, cmd=False))])
        link.run(20.0)
        self.assertNotIn('RR', flags(link, n))
        self.assertNotIn('RNR', flags(link, n))
        self.assertFalse(link.c.courtesy_stats()['holding'])

    def test_reset_by_peer_courtesy_only(self):
        link = self._holding()
        n = len(link.out)
        link.run(3.0, [(1.6, _frame('SABM', pf=True, cmd=True))])
        self.assertEqual(flags(link, n), ['UA'])
        self.assertEqual(link.c.busy_reasons(), ())
        self.assertFalse(link.c.is_RNR)
        self.assertEqual(link.c.l3_state_id, 5)
        link.run(20.0)
        self.assertNotIn('RR', flags(link, n), 'the ended courtesy must not send its RR later')

    def test_reset_by_peer_other_reasons_stay(self):
        for other in ('ft', 'app', 'digi', 'user'):
            with self.subTest(other):
                link = self._holding((other,))
                n = len(link.out)
                link.run(3.0, [(1.6, _frame('SABM', pf=True, cmd=True))])
                self.assertEqual(flags(link, n), ['UA', 'RNR'])
                self.assertEqual(link.c.busy_reasons(), (other,))
                self.assertEqual(link.c.l3_state_id, 8)

    def test_courtesy_starts_again_after_reset(self):
        link = self._holding()
        link.run(3.0, [(1.6, _frame('SABM', pf=True, cmd=True))])
        link.run(4.0, [peer_i(0, 3.5)])
        n = len(link.out)
        link.c.courtesy_heard()
        link.run(4.3)
        self.assertEqual(flags(link, n), ['RNR'])


if __name__ == '__main__':
    unittest.main()
