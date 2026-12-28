"""PRIO 128 (user 28.12.): the monthly status report ('PoPT Status <station> 2026-11' to POPTST) had the BID
PS2611<station call> although the BBS sends it; with two stations in one instance the BID could collide. Now the BID
takes the call of the sending BBS (BBS settings 'user'); the station call only without one. A month that went out
before the update with the BID of the station call is never handed in twice after a restart. Fakes of
tests/test_core_notify_status_report, invented calls MD<n>xxx."""
import unittest

import cli  # noqa: F401  (import order: avoids circular imports)
from core.notify import status_report as sr
import test_core_notify_status_report as base
from test_core_notify_status_report import CALL, _ts, FakeBBS


class BoxBBS(FakeBBS):
    def __init__(self, user='MD2BOX', have=()):
        super().__init__()
        self.user = user
        self.have = set(have)

    def get_pms_cfg(self):
        return {'user': self.user}

    def is_bid_in_db(self, bid):
        return '-' if bid in self.have else '+'


class TestReportCall(unittest.TestCase):
    def test_bbs_call_wins(self):
        self.assertEqual(sr.report_call(BoxBBS('MD2BOX'), 'MD1ABC'), 'MD2BOX')
        self.assertEqual(sr.bid(sr.report_call(BoxBBS('MD2BOX-3'), 'MD1ABC'), (2026, 11)), 'PS2611MD2BOX')

    def test_station_call_without_a_bbs_call(self):
        for bbs in (BoxBBS(''), BoxBBS(None), FakeBBS(), None, object()):
            with self.subTest(bbs=bbs):
                self.assertEqual(sr.report_call(bbs, 'MD1ABC'), 'MD1ABC')

    def test_broken_bbs_config(self):
        class Broken(FakeBBS):
            def get_pms_cfg(self):
                raise RuntimeError('x')
        self.assertEqual(sr.report_call(Broken(), 'MD1ABC'), 'MD1ABC')


class TestJobBid(unittest.TestCase):
    setUp = base.TestJob.setUp
    job = base.TestJob.job

    def test_bid_with_the_bbs_call(self):
        self.bbs = BoxBBS('MD2BOX')
        self.core.bbs = self.bbs
        self.job(_ts(2026, 12, 2)).tick()
        self.assertEqual([g[3] for g in self.bbs.got], ['PS2611MD2BOX'])
        self.assertIn(CALL, self.bbs.got[0][1])                     # the subject still names the station

    def test_sent_before_the_update_never_twice(self):
        self.bbs = BoxBBS('MD2BOX', have={'PS2611' + CALL})
        self.core.bbs = self.bbs
        job = self.job(_ts(2026, 12, 2))
        with self.assertLogs(sr.logger, 'INFO') as logs:
            job.tick()
        self.assertEqual(self.bbs.got, [])
        self.assertEqual(job._done, (2026, 11))
        self.assertIn('already handed in', logs.output[0])
        self.now = _ts(2027, 1, 2)                                   # the next month: the new BID
        job.tick()
        self.assertEqual([g[3] for g in self.bbs.got], ['PS2612MD2BOX'])

    def test_same_call_unchanged(self):
        self.bbs = BoxBBS(CALL, have={'PS2611' + CALL})
        self.core.bbs = self.bbs
        self.job(_ts(2026, 12, 2)).tick()
        self.assertEqual([g[3] for g in self.bbs.got], ['PS2611' + CALL])   # the BBS skips it itself


if __name__ == '__main__':
    unittest.main()
