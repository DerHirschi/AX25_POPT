import cli  # noqa: F401  (import order: avoids circular imports)
""" F6 (KOORDINATION>GUI-246): with a big MH the MH window read the whole MH list every 2 s - profile at a test
instance (3000 stations, 30 frames/s, ws2): with the window open 7 'GUI-Tasker: overload' in 30 s, the time in the
core's mh.list round and the window's table; without the window none. Now the MH table reads after
mh_refresh_s(stations): 2 s up to 500, then one second per 250, at most 10 s; the other tabs stay at 2 s; sort click
and port filter read at once. Stand-in window, no Tk. """
import unittest
from types import SimpleNamespace
from unittest import mock

from gui.guiMH import guiMH
from gui.guiMH.guiMH import MHWin, mh_refresh_s


class TestInterval(unittest.TestCase):
    def test_small_lists_as_before(self):
        for rows in (0, 1, 499, 500):
            self.assertEqual(mh_refresh_s(rows), guiMH.TAB_REFRESH_S, rows)

    def test_grows_with_the_list_and_is_bounded(self):
        self.assertEqual(mh_refresh_s(1000), 4.0)
        self.assertEqual(mh_refresh_s(2000), 8.0)
        self.assertEqual(mh_refresh_s(3000), guiMH.MH_REFRESH_MAX_S)
        self.assertEqual(mh_refresh_s(100000), guiMH.MH_REFRESH_MAX_S)

    def test_odd_input(self):
        self.assertEqual(mh_refresh_s(None), guiMH.TAB_REFRESH_S)
        self.assertEqual(mh_refresh_s(-5), guiMH.TAB_REFRESH_S)


class FakeMH:
    def __init__(self, n):
        self.n, self.reads = n, 0

    def get_sort_mh_entry(self, flag_str='last', reverse=False):
        self.reads += 1
        return {i: i for i in range(self.n)}


def stand_in(n, tab=0):
    mh = FakeMH(n)
    win = SimpleNamespace(_tab_task_timer=0.0, _mh_sort=('last', False), get_mh=lambda: mh,
                          _format_tree_ent=lambda ents: None, _update_mh=lambda: None,
                          _tabclt=SimpleNamespace(select=lambda: 'x', index=lambda _t: tab))
    win._refresh_mh = lambda: MHWin._refresh_mh(win)
    win._tasker_dict = {0: win._refresh_mh, 1: lambda: None}
    return win, mh


class TestTabTasker(unittest.TestCase):
    def run_at(self, win, now):
        with mock.patch('gui.guiMH.guiMH.time.time', return_value=now):
            return MHWin._tab_tasker(win)

    def test_big_list_read_less_often(self):
        win, mh = stand_in(3000)
        self.assertTrue(self.run_at(win, 1000.0))            # the first read: 3000 stations -> 10 s
        self.assertEqual(win._mh_refresh_s, 10.0)
        self.assertFalse(self.run_at(win, 1003.0))           # within 2 s the old window read again
        self.assertFalse(self.run_at(win, 1009.0))
        self.assertEqual(mh.reads, 1)
        self.assertTrue(self.run_at(win, 1010.0))
        self.assertEqual(mh.reads, 2)

    def test_small_list_every_two_seconds(self):
        win, mh = stand_in(100)
        for now in (1000.0, 1002.0, 1004.0):
            self.assertTrue(self.run_at(win, now))
        self.assertEqual(mh.reads, 3)

    def test_other_tabs_stay_at_two_seconds(self):
        win, _mh = stand_in(3000, tab=1)
        win._mh_refresh_s = 10.0
        self.assertTrue(self.run_at(win, 1000.0))
        self.assertEqual(win._tab_task_timer, 1000.0 + guiMH.TAB_REFRESH_S)

    def test_sort_click_reads_at_once(self):
        win, mh = stand_in(3000)
        self.run_at(win, 1000.0)
        win._rev_ent = True
        MHWin._sort_entry(win, 'call')
        self.assertEqual(mh.reads, 2)                        # not waiting for the 10 s


class TestPageSize(unittest.TestCase):
    def test_pages_small_enough_for_one_core_round(self):
        """ a page of 1000 rows took ~0.16 s in one core round on ws2 (over the 0.05 s budget of the fast jobs);
            the window asks pages of at most 250 rows and still gets every station """
        from core.ui_port import jobs
        from gui.guiMH import mh_facade
        asked = []
        facade = mh_facade.FacadeMH.__new__(mh_facade.FacadeMH)

        def ask(name, default, offset=0, limit=0, **args):
            asked.append(limit)
            rows = [{'call': f'MD1A{i}'} for i in range(offset, min(offset + limit, 600))]
            return {'rows': rows, 'total': 600, 'next': offset + len(rows) if offset + len(rows) < 600 else None}
        facade._ask = ask
        rows = facade._pages('mh.list')
        self.assertEqual(len(rows), 600)
        self.assertLessEqual(max(asked), 250)
        self.assertLessEqual(jobs.FAST_BUDGET_S, 0.05 + 1e-9)


if __name__ == '__main__':
    unittest.main()
