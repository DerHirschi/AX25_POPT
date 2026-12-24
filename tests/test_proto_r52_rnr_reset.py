"""
DEV-Testwache R52, KOORDINATION decision on the end of a link (AX25_RNR_HOEFLICHKEIT 3.5, after 4a5b3ddf5):
- own link reset (FRMR from the peer, N2 polls without final; our SABM, then the peer's UA): the session goes on,
  only 'courtesy' goes, pipe ('app'), file transfer ('ft') and the others keep their reason (RNR after the UA);
- DISC, DM and the N2 failure (link given up): every busy reason goes, nothing is sent for them.
A real PoPT link (state machine, virtual clock) of tests/test_ax25_fbb_live_2212. Calls MD1AAA own, MD1BBB peer.
"""
import unittest

from tests.test_ax25_fbb_live_2212 import _frame
from tests.test_proto_r52_rnr_reasons import active_link, flags, s_frames, setUpModule, tearDownModule  # noqa: F401


class _Base(unittest.TestCase):
    def holding(self, extra=()):
        link = active_link(self)
        link.c.courtesy_heard()
        for reason in extra:
            link.c.set_busy(reason, True)
        link.run(1.5)
        self.assertIn('courtesy', link.c.busy_reasons())
        return link

    def own_reset(self, link, at=1.6):
        """ the peer sends FRMR on the established link: we reset it (SABM, state 2), the session stays """
        n = len(link.out)
        link.run(at + 0.3, [(at, _frame('FRMR', pf=True, cmd=False))])
        self.assertEqual(link.c.l3_state_id, 2)
        self.assertIn('SABM', flags(link, n), 'own link reset sends SABM')
        return n


class TestOwnLinkReset(_Base):
    def test_session_reasons_stay(self):
        for extra in (('ft',), ('app',), ('ft', 'app'), ('user', 'digi')):
            with self.subTest(extra=extra):
                link = self.holding(extra)
                self.own_reset(link)
                n = len(link.out)
                link.run(2.5, [(2.0, _frame('UA', pf=True, cmd=False))])
                self.assertEqual(set(link.c.busy_reasons()), set(extra), 'only courtesy goes')
                self.assertTrue(link.c.is_RNR)
                self.assertEqual(link.c.l3_state_id, 8)
                self.assertFalse(link.c.courtesy_stats()['holding'])
                link.run(200.0)
                self.assertNotIn('RR', flags(link, n), 'no RR while pipe/ft are busy, none for the ended courtesy')

    def test_courtesy_alone_goes(self):
        link = self.holding()
        self.own_reset(link)
        n = len(link.out)
        link.run(2.5, [(2.0, _frame('UA', pf=True, cmd=False))])
        self.assertEqual(link.c.busy_reasons(), ())
        self.assertFalse(link.c.is_RNR)
        self.assertEqual(link.c.l3_state_id, 5)
        link.run(200.0)
        self.assertNotIn('RNR', flags(link, n))
        late = [f for f in s_frames(link, n) if f[1] == 'RR' and not f[4]]
        self.assertEqual(late, [], 'the ended courtesy must not send its RR response later (T3 polls are commands)')

    def test_released_after_reset(self):
        """ the kept reason still works after the reset: release -> RR """
        link = self.holding(('ft',))
        self.own_reset(link)
        link.run(2.5, [(2.0, _frame('UA', pf=True, cmd=False))])
        n = len(link.out)
        link.c.set_busy('ft', False)
        link.run(3.0)
        self.assertEqual(link.c.busy_reasons(), ())
        self.assertIn('RR', flags(link, n))

    def test_unanswered_reset_gives_up_all_reasons_go(self):
        link = self.holding(('ft', 'app'))
        self.own_reset(link)
        link.run(600.0)                     # no UA: N2 SABM, link given up
        self.assertNotIn(link.c.l3_state_id, (5, 8, 2), 'link still up after N2 unanswered SABM')
        # KOORDINATION R52: N2 failure - every busy reason goes (also when the N2 ran out in our own reset)
        self.assertEqual(link.c.busy_reasons(), ())
        self.assertFalse(link.c.is_RNR)


class TestEndAllReasonsGo(_Base):
    def test_disc(self):
        link = self.holding(('ft', 'app', 'user'))
        n = len(link.out)
        link.run(3.0, [(1.6, _frame('DISC', pf=True, cmd=True))])
        self.assertEqual(flags(link, n), ['UA'])
        self.assertEqual(link.c.busy_reasons(), ())
        self.assertFalse(link.c.is_RNR)
        link.run(200.0)
        self.assertEqual(flags(link, n), ['UA'])

    def test_dm(self):
        link = self.holding(('ft', 'digi'))
        n = len(link.out)
        link.run(3.0, [(1.6, _frame('DM', pf=True, cmd=False))])
        self.assertEqual(link.c.busy_reasons(), ())
        link.run(200.0)
        self.assertNotIn('RR', flags(link, n))
        self.assertNotIn('RNR', flags(link, n))

    def test_n2_failure(self):
        """ the peer stays silent: our polls go unanswered N2 times, the link is given up - all reasons go """
        link = self.holding(('ft', 'app'))
        n = len(link.out)
        link.run(1200.0)                    # the peer is gone: T3 (courtesy value) polls, N2 x T1, given up
        self.assertNotIn(link.c.l3_state_id, (2, 5, 8, 7, 9, 10, 15, 16),
                         f'link not given up: state {link.c.l3_state_id}, sent {flags(link, n)}')
        self.assertEqual(link.c.busy_reasons(), ())
        self.assertFalse(link.c.is_RNR)


if __name__ == '__main__':
    unittest.main()
