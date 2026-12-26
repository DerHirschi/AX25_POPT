"""BBS hunt R67 H1: the NO ROUTE PN for an own bulletin came once per distributor and day - but the distributor is the
user's choice. SB to @X1, @X2 ... gave one sysop PN each, and after NOTES_MAX distributors the oldest were forgotten
and the PN came again. Now at most DAY_MAX PNs per local day over all distributors (remembered over a restart).
Calls invented (MD<n>xxx)."""
import cli  # noqa: F401  (import order)
import shutil
import tempfile
import unittest
from unittest import mock

from bbs import bbs_bl_no_route as nr
from bbs import bbs_main

NOON = 1_798_286_400.0          # 2026-12-26 local-ish noon; only the day matters
DAY_MAX = getattr(nr, 'DAY_MAX', 10)     # 10: the counter-check on the old code fails, not errors


class DayCap(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        p = mock.patch.object(nr, 'BBS_LOG')
        p.start()
        self.addCleanup(p.stop)

    def test_many_distributors_one_day_capped(self):
        notes = nr.NoRouteNotes(self.tmp)
        told = sum(notes.first_today(f'X{n}', now=NOON) for n in range(500))
        self.assertEqual(told, DAY_MAX)

    def test_cap_over_a_restart_and_next_day_again(self):
        notes = nr.NoRouteNotes(self.tmp)
        for n in range(DAY_MAX):
            notes.first_today(f'X{n}', now=NOON)
        self.assertFalse(nr.NoRouteNotes(self.tmp).first_today('NEW', now=NOON))
        self.assertTrue(nr.NoRouteNotes(self.tmp).first_today('NEW', now=NOON + 86400))

    def test_same_distributor_still_once(self):
        notes = nr.NoRouteNotes(self.tmp)
        self.assertTrue(notes.first_today('EU', now=NOON))
        self.assertFalse(notes.first_today('EU', now=NOON))

    def test_box_flood_of_sb(self):
        b = bbs_main.BBS.__new__(bbs_main.BBS)
        b._logTag = 't: '
        b.send_sysop_msg = mock.Mock()
        b._bl_no_route_notes = nr.NoRouteNotes(self.tmp)
        with mock.patch.object(bbs_main, 'BBS_LOG'):
            for n in range(300):
                b._bl_no_route('t: ', n, {'recipient_bbs': f'X{n}', 'receiver': 'ALL'})
        self.assertLessEqual(b.send_sysop_msg.call_count, DAY_MAX)


if __name__ == '__main__':
    unittest.main()
