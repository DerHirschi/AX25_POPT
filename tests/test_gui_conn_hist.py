import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""G3: connect history tables (side bars, MH window) – display limit, reset detection, filter.
Model tests run without Tk; BoundedTree is tested with a real Treeview."""
import tkinter as tk
import unittest
from datetime import datetime, timedelta
from tkinter import ttk
from types import SimpleNamespace

from cfg.constant import CLI_TYP_TASK_FWD
from gui.gui_classes.conn_hist_model import (ConnHistFeed, fetch_conn_hist, mh_filter, mh_row, side_row,
                                             SIDE_MAX_ROWS, MH_MAX_ROWS)
from gui.gui_classes.guiCL_tables import BoundedTree, feed_rows


def ent(n, port=0, typ='SYSOP', disco=False):
    return {'ch_id': n % 10, 'from_call': f'MD1TES-{n % 16}', 'own_call': 'TEST01', 'port_id': port,
            'distance': 1.5, 'locator': 'JO00AA', 'typ': typ, 'via': ['DIGI1', 'DIGI2'],
            'time': datetime(2026, 12, 19, 12, 0, 0), 'duration': timedelta(seconds=75), 'disco': disco,
            'tx_bytes_n': 1234, 'rx_bytes_n': 5, 'tx_pack_n': 3, 'rx_pack_n': 4, 'image_typ': typ, 'n': n}


class TestConnHistFeed(unittest.TestCase):
    def test_first_update_shows_only_the_newest(self):
        hist = [ent(i) for i in range(50000)]
        feed = ConnHistFeed(500)
        rebuild, rows = feed.update(hist)
        self.assertTrue(rebuild)
        self.assertEqual([r['n'] for r in rows], list(range(49500, 50000)))     # oldest first

    def test_only_new_entries_afterwards(self):
        hist = [ent(i) for i in range(10)]
        feed = ConnHistFeed(500)
        feed.update(hist)
        self.assertEqual(feed.update(list(hist)), (False, []))
        hist += [ent(10), ent(11)]
        rebuild, rows = feed.update(list(hist))
        self.assertFalse(rebuild)
        self.assertEqual([r['n'] for r in rows], [10, 11])

    def test_many_new_entries_are_limited_too(self):
        feed = ConnHistFeed(5)
        hist = [ent(0)]
        feed.update(hist)
        hist += [ent(i) for i in range(1, 100)]
        rebuild, rows = feed.update(hist)
        self.assertFalse(rebuild)
        self.assertEqual([r['n'] for r in rows], [95, 96, 97, 98, 99])

    def test_reset_to_empty_list_is_detected(self):
        feed = ConnHistFeed(500)
        feed.update([ent(i) for i in range(10)])
        self.assertEqual(feed.update([]), (True, []))

    def test_reset_and_regrowth_is_detected(self):
        """reset_conn_hist() + new connects: the old code saw only the length and missed the reset."""
        feed = ConnHistFeed(500)
        feed.update([ent(i) for i in range(3)])
        new_hist = [ent(100 + i) for i in range(5)]       # new list, longer than before
        rebuild, rows = feed.update(new_hist)
        self.assertTrue(rebuild)
        self.assertEqual([r['n'] for r in rows], [100, 101, 102, 103, 104])

    def test_filter_change_rebuilds(self):
        hist = [ent(i, port=i % 2) for i in range(10)]
        feed = ConnHistFeed(500)
        feed.update(hist)
        feed.set_filter(mh_filter('1', ''))
        rebuild, rows = feed.update(hist)
        self.assertTrue(rebuild)
        self.assertEqual([r['n'] for r in rows], [1, 3, 5, 7, 9])
        hist = hist + [ent(10, port=0), ent(11, port=1)]
        self.assertEqual([r['n'] for r in feed.update(hist)[1]], [11])

    def test_external_reset(self):
        hist = [ent(i) for i in range(3)]
        feed = ConnHistFeed(500)
        feed.update(hist)
        feed.reset()
        self.assertEqual(feed.update(hist)[0], True)

    def test_fetch_without_mh(self):
        self.assertEqual(fetch_conn_hist(None), [])
        self.assertEqual(fetch_conn_hist(SimpleNamespace(get_conn_hist=lambda: [1])), [1])

    def test_limits(self):
        self.assertEqual(SIDE_MAX_ROWS, 500)
        self.assertGreaterEqual(MH_MAX_ROWS, SIDE_MAX_ROWS)


class TestRowsAndFilter(unittest.TestCase):
    def test_mh_filter(self):
        self.assertIsNone(mh_filter('', ''))
        keep = mh_filter('', 'FWD')
        self.assertTrue(keep(ent(0, typ=CLI_TYP_TASK_FWD)))
        self.assertFalse(keep(ent(0, typ='SYSOP')))
        keep = mh_filter('2', 'SYSOP')
        self.assertTrue(keep(ent(0, port=2)))
        self.assertFalse(keep(ent(0, port=1)))

    def test_rows_like_before(self):
        e = ent(3, disco=True)
        side = side_row(e)
        self.assertEqual(len(side), 8)
        self.assertEqual(side[:6], (3, 'MD1TES-3', 'TEST01', 0, 1.5, 'SYSOP'))
        self.assertNotEqual(side[6], '--:--:--')
        self.assertEqual(side_row(ent(3))[6], '--:--:--')
        row = mh_row(e)
        self.assertEqual(len(row), 14)
        self.assertEqual(row[5:8], ('JO00AA', 'SYSOP', 'DIGI1>DIGI2'))
        self.assertEqual(row[8], side[6])                                  # duration


class TestBoundedTree(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as e:
            self.skipTest(f'no display: {e}')
        self.root.withdraw()
        self.tree = ttk.Treeview(self.root, columns=('a', 'b'))

    def tearDown(self):
        self.root.destroy()

    def test_newest_on_top_and_limit(self):
        bt = BoundedTree(self.tree, 3)
        for i in range(5):
            bt.add((i, 'x'))
        kids = self.tree.get_children()
        self.assertEqual(len(kids), 3)
        self.assertEqual([self.tree.item(k, 'values')[0] for k in kids], ['4', '3', '2'])
        self.assertEqual(len(bt), 3)

    def test_trim_by_insertion_order_after_sort(self):
        bt = BoundedTree(self.tree, 3)
        for i in range(3):
            bt.add((i, 'x'))
        for idx, k in enumerate(reversed(self.tree.get_children())):     # user sorted: oldest on top
            self.tree.move(k, '', idx)
        bt.add((3, 'x'))
        vals = sorted(self.tree.item(k, 'values')[0] for k in self.tree.get_children())
        self.assertEqual(vals, ['1', '2', '3'])                          # the oldest (0) went

    def test_fill_and_clear(self):
        bt = BoundedTree(self.tree, 500)
        hist = [ent(i) for i in range(600)]
        feed = ConnHistFeed(500)
        rebuild, entries = feed.update(hist)
        bt.fill(feed_rows(entries, side_row, {}, lambda e: ''))
        kids = self.tree.get_children()
        self.assertEqual(len(kids), 500)
        self.assertEqual(self.tree.item(kids[0], 'values')[1], 'MD1TES-7')  # newest on top: 599 % 16 = 7
        bt.clear()
        self.assertEqual(self.tree.get_children(), ())
        self.assertEqual(len(bt), 0)


if __name__ == '__main__':
    unittest.main()
