"""
Testwache hunt R67 (KOORDINATION: BBS S1 bf357c732, SECURITY>KOORDINATION-405 S1 "a user could flood the sysop
with SB to an unknown distributor"): the NO ROUTE PN comes once per distributor and day. Independent: a user who
varies the distributor (SB X@D1, X@D2, ...) - the sysop PNs of one day must stay bounded, and a distributor told
today must not be told again the same day after many others (NOTES_MAX eviction among same-day keys).
"""
import cli  # noqa: F401
import tempfile
import shutil
import unittest

from bbs.bbs_bl_no_route import NOTES_MAX, NoRouteNotes

NOW = 1798000000.0


class TestNoRouteFloodByDistributor(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix='tw_noroute_')
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.n = NoRouteNotes(self.tmp)

    def test_many_distributors_one_day_bounded(self):
        pns = sum(self.n.first_today(f'D{i}', NOW + i) for i in range(1000))
        self.assertLessEqual(pns, NOTES_MAX, f'{pns} sysop PNs in one day from 1000 made-up distributors')

    def test_told_today_not_again_after_others(self):
        self.assertTrue(self.n.first_today('EU', NOW))
        for i in range(NOTES_MAX + 5):
            self.n.first_today(f'D{i}', NOW + 1 + i)
        self.assertFalse(self.n.first_today('EU', NOW + 500), 'EU told twice the same day')

    def test_baseline_once_per_distributor(self):
        self.assertEqual([self.n.first_today('EU', NOW + i) for i in range(5)], [True] + [False] * 4)


if __name__ == '__main__':
    unittest.main()
