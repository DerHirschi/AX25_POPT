import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""R69 (KOORDINATION, user wish): the bounded tables of the MH window (MH list, DX alarms, connect history) show
a page of rows and load the next one when scrolled to the end - from the rows the window already has, so the
Tk thread waits for nothing. PagedTree with a real Treeview; then the real MH window over the real facade.
Calls invented (MD<n>xxx). Needs a display."""
import os
import tkinter as tk
import unittest
from tkinter import ttk
from unittest import mock

from gui.gui_classes.guiCL_tables import PAGE_ROWS, PagedTree
import test_gui_mh_leak_r69 as world
from tests.display_ok import display_ok


def rows(n: int, start: int = 0) -> list:
    return [((f'MD{i}ABC', str(i)), None, ()) for i in range(start, start + n)]


@unittest.skipUnless(display_ok(), 'needs a display (xvfb-run)')
class TestPagedTree(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as ex:
            self.skipTest(f'no display: {ex}')
        self.addCleanup(self.root.destroy)
        self.tree = ttk.Treeview(self.root, columns=('call', 'n'), show='headings', height=5)
        self.tree.pack()
        self.bar = []
        self.pages = PagedTree(self.tree, page=50, scroll_set=lambda *a: self.bar.append(a), key='call')

    def to_end(self):
        self.tree.yview_moveto(1.0)
        self.root.update()

    def calls(self) -> list:
        return [self.tree.set(i, 'call') for i in self.tree.get_children()]

    def test_a_page_then_one_more_at_each_end(self):
        self.pages.show(rows(120))
        self.root.update()
        self.assertEqual((self.pages.shown, len(self.pages)), (50, 120))
        self.assertTrue(self.bar)                               # the scrollbar still gets its positions
        self.to_end()
        self.assertEqual(self.pages.shown, 100)
        self.to_end()
        self.assertEqual(self.pages.shown, 120)
        self.to_end()
        self.assertEqual(self.pages.shown, 120)
        self.assertEqual(self.calls(), [f'MD{i}ABC' for i in range(120)])     # in order, nothing twice

    def test_not_at_the_end_nothing_more(self):
        self.pages.show(rows(120))
        self.root.update()
        self.tree.yview_moveto(0.3)
        self.root.update()
        self.assertEqual(self.pages.shown, 50)

    def test_rows_that_fit_fill_the_view(self):
        """ the shown rows fit into the view (no scrolling possible): pages follow until it can scroll """
        pages = PagedTree(self.tree, page=2)
        pages.show(rows(40))
        self.root.update()
        self.assertGreater(pages.shown, 5)              # height 5: more than one view full
        self.assertLess(pages.shown, 40)                # but not everything
        self.assertLess(self.tree.yview()[1], 1.0)

    def test_new_rows_keep_pages_selection_and_view(self):
        self.pages.show(rows(120))
        self.root.update()
        self.to_end()
        self.tree.selection_set(self.tree.get_children()[70])
        self.tree.yview_moveto(0.5)
        self.root.update()
        top = self.tree.yview()[0]
        self.pages.show(rows(1, start=500) + rows(120))             # a new row on top, a refresh
        self.root.update()
        self.assertEqual(self.pages.shown, 100)
        self.assertEqual([self.tree.set(i, 'call') for i in self.tree.selection()], ['MD70ABC'])
        self.assertAlmostEqual(self.tree.yview()[0], top, places=2)

    def test_first_page_again(self):
        self.pages.show(rows(120))
        self.root.update()
        self.to_end()
        self.pages.show(rows(120), first_page=True)
        self.assertEqual((self.pages.shown, self.tree.yview()[0]), (50, 0.0))

    def test_fewer_rows_than_shown(self):
        self.pages.show(rows(120))
        self.root.update()
        self.to_end()
        self.pages.show(rows(30))
        self.root.update()
        self.assertEqual((self.pages.shown, len(self.tree.get_children())), (30, 30))
        self.pages.show(rows(120))                              # the pages loaded before stay wanted
        self.assertEqual(self.pages.shown, 100)

    def test_table_gone_before_the_idle_moment(self):
        self.pages.show(rows(120))
        self.root.update()
        self.pages._on_yscroll('0.9', '1.0')                    # end reached, the next page waits for idle
        self.tree.destroy()
        self.root.update()                                      # no error

    def test_images_looked_up_for_shown_rows_only(self):
        looked = []
        self.pages.show([((f'MD{i}ABC', str(i)), lambda i=i: looked.append(i), ()) for i in range(120)])
        self.root.update()
        self.assertEqual(looked, list(range(50)))
        self.to_end()
        self.assertEqual(looked, list(range(100)))

    def test_default_page(self):
        self.assertEqual(PagedTree(self.tree).page, PAGE_ROWS)


class TestStationIndex(unittest.TestCase):
    """ MHWin._station: an index per mh.list read (was a search through all stations per call - per row of the
        MH table and per map marker: 2000 stations took ~150 ms per rebuild) """

    def test_index_per_list_read(self):
        from types import SimpleNamespace
        from gui.guiMH.guiMH import MHWin
        first = SimpleNamespace(own_call='MD1ABC', n=1)
        heard = {0: first, 1: SimpleNamespace(own_call='MD2ABC', n=2), 2: SimpleNamespace(own_call='MD1ABC', n=3)}
        asked = []
        mh = SimpleNamespace(get_sort_mh_entry=lambda: heard, mh_get_data_fm_call=lambda c: asked.append(c))
        win = SimpleNamespace(get_mh=lambda: mh)
        self.assertIs(MHWin._station(win, 'MD1ABC'), first)              # the first one, as the search was
        self.assertEqual(MHWin._station(win, 'MD2ABC').n, 2)
        self.assertIsNone(MHWin._station(win, 'MD9XYZ'))                 # not heard: asked as before
        self.assertEqual(asked, ['MD9XYZ'])
        index = win._station_idx
        MHWin._station(win, 'MD2ABC')
        self.assertIs(win._station_idx, index)                           # same list: same index
        heard = {0: SimpleNamespace(own_call='MD2ABC', n=4)}             # a new read
        self.assertEqual(MHWin._station(win, 'MD2ABC').n, 4)
        self.assertIsNone(MHWin._station(win, 'MD1ABC'))


@unittest.skipUnless(display_ok(), 'needs a display (xvfb-run)')
class TestMhWindowPages(world.MhWindowWorld, unittest.TestCase):
    STATIONS = PAGE_ROWS + 130
    HISTORY = PAGE_ROWS + 90

    def to_end(self, win, tree):
        """ the tab with tree in front (a hidden tab's table is not drawn), then scrolled to its end """
        nb = win._tabclt
        for tab in nb.tabs():
            if str(tree).startswith(str(tab) + '.'):
                nb.select(tab)
        self.root.update()
        tree.yview_moveto(1.0)
        self.root.update()

    def no_core(self):
        """ from here on any question to the core fails the test (scrolling must not ask) """
        return mock.patch.object(self.rw.ui_client, 'query', side_effect=AssertionError('asked the core'))

    def read_all(self, win):
        """ A15 (020799937): the MH list comes without waiting, page by page (LIST_MAX) - the window reads again in
        the tasker round after each answer (_on_rounds); here the rounds one after the other until all came """
        for _ in range(6):
            self.refresh(win, new=0)
            if len(win._tree_data) >= self.STATIONS:
                break

    def test_mh_list_one_page_then_the_rest_without_asking(self):
        win = self.window()
        self.read_all(win)
        self.assertEqual((len(win._tree.get_children()), len(win._tree_data)), (PAGE_ROWS, self.STATIONS))
        with self.no_core():
            self.to_end(win, win._tree)
        self.assertEqual(len(win._tree.get_children()), self.STATIONS)
        self.refresh(win, new=0)                                 # the refresh keeps what was loaded
        win._old_mh_data = None
        win._update_mh()
        self.assertEqual(len(win._tree.get_children()), self.STATIONS)

    def test_history_page_and_sort_over_all_rows(self):
        win = self.window()
        self.refresh(win, new=0)
        tab = win._conn_his_tab
        self.assertEqual((len(tab.get_children()), len(win._conn_his_data)), (PAGE_ROWS, self.HISTORY))
        self.assertEqual(win._conn_hist_label_var.get(), f'Total: {self.HISTORY}')
        self.assertEqual(tab.set(tab.get_children()[0], 'time'), win._conn_his_data[0][0][-1])   # newest on top
        win._rev_conn_his = False
        win._sort_conn_his('dauer')                               # ascending: the shortest of all rows on top
        self.assertEqual(tab.set(tab.get_children()[0], 'dauer'), '00:01:00')
        self.add_hist(1)                                          # a new connect: the sort holds
        win._update_conn_his()
        self.settle()                                             # R69 V2: it comes over query_async
        self.assertEqual(tab.set(tab.get_children()[0], 'dauer'), '00:01:00')
        with self.no_core():
            self.to_end(win, tab)
        self.assertEqual(len(tab.get_children()), self.HISTORY + 1)
        durations = [tab.set(i, 'dauer') for i in tab.get_children()]
        self.assertEqual(durations, sorted(durations))

    def test_new_filter_back_to_the_first_page(self):
        win = self.window()
        self.refresh(win, new=0)
        self.to_end(win, win._conn_his_tab)
        self.assertEqual(len(win._conn_his_tab.get_children()), self.HISTORY)
        win._on_filter_select()
        self.root.update()
        self.assertEqual(len(win._conn_his_tab.get_children()), PAGE_ROWS)


if __name__ == '__main__':
    unittest.main()
