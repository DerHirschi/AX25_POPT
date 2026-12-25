import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""NETROM-84 K (gap audit R42): history_stats.top_flapping and link_availability were built but shown nowhere.
The routing statistics tab now shows them as sub-tabs beside the events, over the chosen range."""
import time
import tkinter as tk
import unittest
from unittest import mock

from core.routing import history_stats as hs
from fnc.str_fnc import get_strTab


def _hours():
    t = time.time() - 3 * 3600
    return hs.merge_hours([
        dict(t=t, counts={}, flaps={'MD2BBB': 4, 'MD1AAA': 3}, flaps_via={'MD1AAA': 'MD5LNK'}, flaps_rest=2,
             link_min={'MD5LNK': [30, 60], 'MD6LNK': [60, 60]}, rtt={'MD5LNK': [150, 5, 50]}),
        dict(t=t + 3600, counts={}, flaps={'MD2BBB': 2}, flaps_rest=1,
             link_min={'MD5LNK': [60, 60], 'MD6LNK': [0, 60]}),
    ])


class TestStatsTop(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as e:
            self.skipTest(f'no display: {e}')
        self.root.withdraw()
        from gui.routing.tab_stats import StatsTab
        self.tab = StatsTab(self.root, mock.MagicMock(engine=None))

    def tearDown(self):
        self.root.destroy()

    def rows(self, sortable):
        tree = sortable.tree
        return {iid: tree.item(iid, 'values') for iid in tree.get_children('')}

    def test_load_fills_both_tables(self):
        """load() hands the hour records to the tables, like the events."""
        window = mock.MagicMock()
        window.history = lambda days, done: done(dict(hours=_hours(), events=[]), None)   # routing.history
        self.tab._win = window
        self.tab.load()
        self.assertIn('MD2BBB', self.rows(self.tab.flaps))
        self.assertIn('MD5LNK', self.rows(self.tab.avail))

    def test_top_flapping(self):
        self.tab._hours = _hours()
        self.tab._fill_flaps()
        rows = self.rows(self.tab.flaps)
        self.assertEqual(rows['MD2BBB'], ('MD2BBB', '6', '2', '–'))
        self.assertEqual(rows['MD1AAA'], ('MD1AAA', '3', '1', 'MD5LNK'))
        self.assertIn('3', self.tab._flaps_info.cget('text'))           # flaps outside the top list

    def test_link_availability(self):
        self.tab._hours = _hours()
        self.tab._fill_avail()
        rows = self.rows(self.tab.avail)
        self.assertEqual(rows['MD5LNK'], ('MD5LNK', '75.0', '90', '120', '300', '500', '5'))
        self.assertEqual(rows['MD6LNK'], ('MD6LNK', '50.0', '60', '120', '–', '–', '0'))

    def test_empty_range(self):
        self.tab._hours = []
        self.tab._fill_flaps()
        self.tab._fill_avail()
        self.assertEqual(self.rows(self.tab.flaps), {})
        self.assertEqual(self.rows(self.tab.avail), {})
        self.assertEqual(self.tab._flaps_info.cget('text'), '')

    def test_strings_in_every_language(self):
        from cfg.string_tab_routing import STR_TABLE_ROUTING as T
        for key in ('rt_sub_events', 'rt_sub_flaps', 'rt_sub_avail', 'rt_col_flaps', 'rt_col_flap_hours',
                    'rt_col_last_link', 'rt_col_up_min', 'rt_col_seen_min', 'rt_col_rtt_num', 'rt_flaps_rest'):
            self.assertEqual(len(T[key]), 11, key)
            self.assertTrue(all(T[key]), key)
        for lang in range(11):
            self.assertIn('7', get_strTab('rt_flaps_rest', lang).format(num=7))


if __name__ == '__main__':
    unittest.main()
