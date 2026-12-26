"""R68 review K3 (DEV-Core, KOORDINATION; doc/protokolle/ROUTING_STABILITAET.md §6.3): an improvement the smoothing
does not store (within report_min_s) still renews the way's timeout and its time of the last report; only the
quality stays the stored one. Before, update_route returned without it: with report_min_s at its top (3600 s) and
ROUTE_TIMEOUT 60 min (THENETMOD) a way that a neighbour kept reporting slightly better timed out at the minute its
next improvement would have been taken, and was dropped.
Counter check: on the old routing_db.py test_way_reported_better_stays_alive and test_suppressed_renews_timeout fail.
Calls made up: MD1NOD own node, MD3NBB neighbour (NET/ROM: routes with a timeout), MD4DST destination."""
import cli  # noqa: F401  (import order)
import time
import unittest
from unittest import mock

from core.routing.constants import ROUTE_TIMEOUT
from tests.l3_replay import Replay

T0 = (int(time.time()) // 3600 + 2) * 3600 + 30


class TestSmoothedWayStaysAlive(unittest.TestCase):
    def setUp(self):
        self.t = T0
        p = mock.patch('time.time', lambda: self.t)
        p.start()
        self.addCleanup(p.stop)
        self.rp = Replay(node='MD1NOD', peers=[('MD3NBB', 'N')])
        self.db = self.rp.e.db
        self.peer = self.rp.peer('MD3NBB')
        self.assertFalse(self.peer.secured)
        self.db.stability.configure(dict(mode='active', hyst_pct=0, hyst_min=0, echo_hold_s=0, report_min_s=3600,
                                         demote_factor=1))
        self.db.stability._clock = lambda: self.t

    def entry(self):
        return self.peer.routes.get('MD4DST')

    def report(self, quality):
        with self.db.lock:
            self.db.update_route(self.peer, 'MD4DST', quality)

    def test_suppressed_renews_timeout(self):
        self.report(800)
        self.t += 1
        self.report(700)                    # the first improvement: stored
        self.t += 1
        with self.db.lock:
            self.db.minute_tick(30)
        self.assertEqual(self.entry().timeout, ROUTE_TIMEOUT - 1)
        self.t += 59
        self.report(600)                    # within report_min_s: not stored
        e = self.entry()
        self.assertEqual(e.quality, 700, 'the quality stays the stored one (6.3)')
        self.assertEqual(e.timeout, ROUTE_TIMEOUT, 'the report renews the timeout')
        self.assertEqual(e.updated, self.t)

    def test_way_reported_better_stays_alive(self):
        q = 900
        self.report(q)
        for _minute in range(ROUTE_TIMEOUT + 4):     # each minute a slightly better report
            self.t += 60
            with self.db.lock:
                self.db.minute_tick(30)
            e = self.entry()
            self.assertTrue(e is not None and e.quality, f'timed out after {_minute + 1} min, reported every minute')
            q -= 5
            self.report(q)
        e = self.entry()
        self.assertTrue(e is not None and e.quality, 'a way reported every minute never times out')
        self.assertEqual(e.quality, 595, 'stored: the first improvement and the one after report_min_s')

    def test_worsening_still_at_once(self):
        self.report(800)
        self.t += 1
        self.report(700)
        self.t += 1
        self.report(900)
        self.assertEqual(self.entry().quality, 900)


if __name__ == '__main__':
    unittest.main()
