"""
Testwache R48 (NETROM>TESTWACHE-17, NETROM-107): several node programs behind one AXIP address.

Own checks next to DEV-NetRom's tests (test_routing_axip_share_r48.py), same simulator. Detection counts only
neighbours that send broadcasts themselves (condition a); these tests check that the recheck and the lock follow
the same rule, and the edges of window and relapse. Addresses RFC 5737; calls invented (MD<n>xxx).
"""
import unittest

from test_routing_axip_share_r48 import ADDR, NODE1, NODE2, T0, _Base

USER = 'MD5USR'            # a user station connecting our node call through the remote node (no broadcasts)
KEY = (0,) + ADDR


class TestRecheckCountsNodesOnly(_Base):

    def _locked(self):
        self.both_broadcast()
        self.anomalies(3)
        self.assertTrue(self.share.locked(self.peer(NODE1)))
        return dict(self.share.locks[KEY])

    def test_users_through_the_node_do_not_keep_the_lock(self):
        """second program gone: only NODE1 and a user (SABM to our node call, no broadcasts) sent there.
        Detection would never count the user (condition a); the recheck must not either"""
        lock = self._locked()
        self.share.heard(NODE1, 0, ADDR, lock['next_check'] - 5)
        self.share.heard(USER, 0, ADDR, lock['next_check'] - 4)
        self.share.tick(lock['next_check'])
        self.assertFalse(self.share.locked(self.peer(NODE1)),
                         'lock kept by a user station that is no node program (counts in the recheck only)')

    def test_two_programs_still_there_keep_the_lock(self):
        """counter-check: both node programs still send -> next step"""
        lock = self._locked()
        self.share.heard(NODE1, 0, ADDR, lock['next_check'] - 5)
        self.share.heard(NODE2, 0, ADDR, lock['next_check'] - 4)
        self.share.tick(lock['next_check'])
        self.assertTrue(self.share.locked(self.peer(NODE1)))
        self.assertEqual(self.share.locks[KEY]['stage'], 1)

    def test_ssid_of_the_same_node_does_not_keep_the_lock(self):
        """counter-check: NODE1 and NODE1-7 are one base call"""
        lock = self._locked()
        self.share.heard(NODE1, 0, ADDR, lock['next_check'] - 5)
        self.share.heard(NODE1 + '-7', 0, ADDR, lock['next_check'] - 4)
        self.share.tick(lock['next_check'])
        self.assertFalse(self.share.locked(self.peer(NODE1)))


class TestAnomaliesBeforeTheSecondCall(_Base):

    def test_old_anomalies_of_one_node_do_not_lock_at_once(self):
        """one node alone on the address, a flaky link (3 L3RTT timeouts); 10 min later a second base call sends
        one broadcast. Anomalies from before there were two calls are no sign of two programs: the second
        call may warn, but must not lock at once"""
        self.share.broadcast(NODE1, 0, ADDR, T0)
        for i in range(3):
            self.share.anomaly(NODE1, 0, 'l3rtt_timeout', T0 + 60 + i)
        self.share.broadcast(NODE2, 0, ADDR, T0 + 600)
        # one crossing anomaly after the second call (since 1e8dcb11e a lock needs one): old + new would be 4
        self.share.anomaly(NODE1, 0, 'foreign_l3', T0 + 610)
        self.assertEqual(self.share.snapshot(self.peer(NODE1))['share_state'], 'warn',
                         'locked at once by anomalies from before the second call appeared')

    def test_anomalies_outside_the_window_do_not_count(self):
        """counter-check: anomalies older than the window (30 min) never count"""
        self.both_broadcast()
        self.anomalies(2)
        self.both_broadcast(T0 + 31 * 60)
        self.share.anomaly(NODE1, 0, 'foreign_l3', T0 + 31 * 60 + 5)     # crossing: only the window may stop it
        self.assertFalse(self.share.locked(self.peer(NODE1)))


class TestOff(_Base):

    def test_switching_off_releases_and_on_again_starts_fresh(self):
        self.both_broadcast()
        self.anomalies(3)
        self.share.configure(dict(enabled=False))
        self.assertFalse(self.share.locked(self.peer(NODE1)))
        self.share.configure(dict(enabled=True))
        self.share.broadcast(NODE1, 0, ADDR, T0 + 100)
        self.share.broadcast(NODE2, 0, ADDR, T0 + 101)
        self.share.anomaly(NODE1, 0, 'foreign_l3', T0 + 102)
        self.assertFalse(self.share.locked(self.peer(NODE1)), 'old anomalies survived switching off')


if __name__ == '__main__':
    unittest.main()
