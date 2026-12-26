"""R70 PRIO 58 rest L5: 'refused today' in the BBS overview - reject_today of bbs.state, 'rej n' of FWDINFO STATUS
(sysop only), a line of the side frame view. Counted from the hourly ring in memory: 'mail_rx_rej' of all
partners since local midnight (the R/E answers of this box, not the '-' of a known BID). Invented values only.
"""
import time
import unittest

import cli  # noqa: F401
from bbs import bbs_status as bs
from bbs.bbs_main import BBS
from core.statistics.hourly import HourlyCounters
from gui.bbs_gui import bbs_status_view as view
from test_bbs_status import FakeBBS

NOW = 1_800_000_000.0


def bbs_with(counts):
    """ counts: [(epoch, name, n)] in the hourly ring """
    box = BBS.__new__(BBS)
    clock = [0.0]
    box.fwd_hourly = HourlyCounters(clock=lambda: clock[0])
    for ts, name, n in counts:
        clock[0] = ts
        box.fwd_hourly.add(name, n)
    return box


def midnight(now):
    day = time.localtime(now)
    return time.mktime((day.tm_year, day.tm_mon, day.tm_mday, 0, 0, 0, 0, 0, -1))


class Count(unittest.TestCase):
    def test_since_local_midnight_all_partners_rej_only(self):
        m = midnight(NOW)
        box = bbs_with([(m - 3600, 'mail_rx_rej:MD2BBS', 5),        # yesterday
                        (m + 60, 'mail_rx_rej:MD2BBS', 2), (NOW - 10, 'mail_rx_rej:MD3BBS', 3),
                        (NOW - 10, 'mail_rx_no:MD3BBS', 7), (NOW - 10, 'mail_tx_rej:MD3BBS', 4)])
        self.assertEqual(box._reject_today(NOW), 5)

    def test_none_without_the_ring(self):
        self.assertIsNone(BBS.__new__(BBS)._reject_today(NOW))


class Shown(unittest.TestCase):
    def snap(self, rej):
        st = bs.BBSStatus()
        st.set_counts(new=1, hold=0, reject_today=rej)
        return st.snapshot(FakeBBS(), now=NOW)

    def test_snapshot_and_cli_sysop_only(self):
        snap = self.snap(4)
        self.assertEqual(snap['reject_today'], 4)
        self.assertIn('rej 4', bs.format_cli(snap, sysop=True))
        self.assertNotIn('rej', bs.format_cli(snap, sysop=False))
        for line in bs.format_cli(snap, sysop=True).split('\r'):
            self.assertLessEqual(len(line), 79)

    def test_unknown_not_shown(self):
        snap = self.snap(None)
        self.assertNotIn('rej', bs.format_cli(snap, sysop=True))
        text = ' '.join(p for segs, _t in view.build_lines(snap, lambda k: k) for p, _tag in segs)
        self.assertNotIn('bbs_st_reject', text)

    def test_view_line(self):
        text = ' '.join(p for segs, _t in view.build_lines(self.snap(3), lambda k: k + ' {}') for p, _tag in segs)
        self.assertIn('bbs_st_reject 3', text)

    def test_text_in_every_language(self):
        from fnc.str_fnc import get_strTab
        texts = [get_strTab('bbs_st_reject', lang) for lang in range(11)]
        self.assertEqual(len(set(texts)), 11)
        self.assertTrue(all('{}' in t for t in texts))

if __name__ == '__main__':
    unittest.main()
