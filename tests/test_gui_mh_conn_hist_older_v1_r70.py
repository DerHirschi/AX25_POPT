import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
from tests.display_ok import display_ok
"""V1 (R70, KOORDINATION>GUI-209): the connect history of the MH window goes back past the core's memory - when the
view reaches the end of every row the window asks mh.conn_hist_page (DEV-Core, R69) for the next older page over
query_async (before_id 0, then 'next', until 'more' is False); the Tk thread never waits. ConnHistPager Tk-free with
a fake ask_async, PagedTree's on_end with a real Treeview, then the real window over the real facade on a core
with a real MH list whose database part is faked (MHList.conn_hist_older). Calls invented (MD<n>xxx)."""
import os
import time
import tkinter as tk
import unittest
from tkinter import ttk
from unittest import mock

from gui.gui_classes.guiCL_tables import PagedTree
from gui.guiMH.mh_facade import ConnHistPager
import test_gui_mh_leak_r69 as world


class Core:
    """ mh.conn_hist_page as the core answers it: ids n..1 older than memory, `page` per answer at deliver() """

    def __init__(self, n=7, page=3):
        self.ids, self.page = list(range(n, 0, -1)), page
        self.asked, self.waiting, self.tickets, self.cancelled = [], [], 0, []

    def ask(self, args, done):
        self.tickets += 1
        self.asked.append(args['before_id'])
        self.waiting.append((args, done))
        return self.tickets

    def deliver(self):
        while self.waiting:
            args, done = self.waiting.pop(0)
            older = [i for i in self.ids if not args['before_id'] or i < args['before_id']]
            part = older[:self.page]
            more = len(older) > self.page
            done(True, '', {'entries': [{'id': i, 'n': i} for i in part], 'next': part[-1] if more else None,
                            'more': more})


class TestPager(unittest.TestCase):
    def setUp(self):
        self.core = Core()
        self.got = []
        self.pager = ConnHistPager(self.core.ask, self.core.cancelled.append, limit=3)

    def load(self):
        return self.pager.load(lambda entries: self.got.append([e['n'] for e in entries]))

    def test_pages_until_no_more(self):
        for _ in range(4):
            self.load()
            self.core.deliver()
        self.assertEqual(self.core.asked, [0, 5, 2])                # below memory, then 'next'
        self.assertEqual(self.got, [[7, 6, 5], [4, 3, 2], [1]])
        self.assertFalse(self.pager.more)
        self.assertFalse(self.load())                               # nothing older: not asked again

    def test_one_at_a_time(self):
        self.assertTrue(self.load())
        self.assertFalse(self.load())
        self.assertEqual(self.core.asked, [0])
        self.assertTrue(self.pager.busy)

    def test_reset_drops_the_answer_on_its_way(self):
        self.load()
        self.pager.reset()
        self.assertEqual(self.core.cancelled, [1])
        self.core.deliver()
        self.assertEqual(self.got, [])                              # not for the new list
        self.load()
        self.core.deliver()
        self.assertEqual((self.core.asked, self.got), ([0, 0], [[7, 6, 5]]))

    def test_refused_logged_and_asked_again_after_the_wait(self):
        failed, clock = [], [50.0]
        with mock.patch('gui.guiMain.ask_again.time.monotonic', lambda: clock[0]):
            pager = ConnHistPager(lambda a, done: done(False, 'query timed out', None) or 1,
                                  lambda t: None, on_failed=failed.append)
            pager.load(self.got.append)
            self.assertEqual((failed, pager.more, self.got), (['query timed out'], True, []))
            self.assertFalse(pager.load(self.got.append), 'not at once: the wait first')
            clock[0] += 60
            self.assertTrue(pager.load(self.got.append), 'NETMAP-LEER: asked again, not ended for good')
        self.assertEqual(len(failed), 2)

    def test_without_query_async_nothing(self):
        pager = ConnHistPager(lambda a, done: 0, lambda t: None)
        self.assertFalse(pager.load(self.got.append))
        self.assertFalse(pager.more)

    def test_close_cancels(self):
        self.load()
        self.pager.close()
        self.assertEqual(self.core.cancelled, [1])


@unittest.skipUnless(display_ok(), 'needs a display (xvfb-run)')
class TestOnEnd(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as ex:
            self.skipTest(f'no display: {ex}')
        self.addCleanup(self.root.destroy)
        self.tree = ttk.Treeview(self.root, columns=('call',), show='headings', height=5)
        self.tree.pack()
        self.ends = []
        self.pages = PagedTree(self.tree, page=20, on_end=lambda: self.ends.append(self.pages.shown))

    def test_only_when_every_row_is_shown(self):
        self.pages.show([((f'MD{i}ABC',), None, ()) for i in range(30)])
        self.root.update()
        self.tree.yview_moveto(1.0)
        self.root.update()
        self.assertEqual((self.pages.shown, self.ends), (30, []))  # first the window's own rows
        self.tree.yview_moveto(1.0)
        self.root.update()
        self.assertEqual(self.ends[-1:], [30])

    def test_rows_that_fit_ask_at_once(self):
        self.pages.show([(('MD1ABC',), None, ())])
        self.root.update()
        self.assertTrue(self.ends)

    def test_not_at_the_end_not_asked(self):
        self.pages.show([((f'MD{i}ABC',), None, ()) for i in range(20)])
        self.root.update()
        self.ends.clear()
        self.tree.yview_moveto(0.2)
        self.root.update()
        self.assertEqual(self.ends, [])


@unittest.skipUnless(display_ok(), 'needs a display (xvfb-run)')
class TestWindow(world.MhWindowWorld, unittest.TestCase):
    HISTORY = 40
    OLDER = 600                     # entries in the database below memory: three pages (HIST_PAGE 250)

    def setUp(self):
        super().setUp()
        self.older = [(rid, world.hist_entry(rid - self.OLDER - 1)) for rid in range(self.OLDER, 0, -1)]
        self.db_asked = []

        def conn_hist_older(before_id=None, limit=250):
            self.db_asked.append(before_id)
            return [(rid, e) for rid, e in self.older if before_id is None or rid < before_id][:limit]
        self.mh.conn_hist_older = conn_hist_older

    def wait(self, cond, timeout=5.0):
        end = time.time() + timeout
        while time.time() < end and not cond():
            self.settle()
            self.root.update()
            time.sleep(0.01)

    def test_older_pages_without_waiting(self):
        win = self.window()
        sync = []
        real = self.rw.ui_client.query

        def query(name, **args):
            if name == 'mh.conn_hist_page':
                sync.append(args)
            return real(name, **args)
        with mock.patch.object(self.rw.ui_client, 'query', side_effect=query):
            self.refresh(win, new=0)
            for want in (250, 500, 600):
                win._load_older_hist()
                self.wait(lambda: len(win._conn_his_older) >= want)
                self.assertEqual(len(win._conn_his_older), want)
            self.assertFalse(win._mh.conn_hist_older_more())
            win._load_older_hist()
            self.settle()
        self.assertEqual(sync, [])                                   # never the waiting query
        self.assertEqual(self.db_asked, [None, 351, 101])
        self.assertEqual(win._conn_hist_label_var.get(), f'Total: {self.HISTORY + self.OLDER}')
        times = [row[0][-1] for row in win._conn_his_data + win._conn_his_older]
        first, last = win._conn_his_older[0][0], win._conn_his_older[-1][0]
        self.assertEqual(len(times), self.HISTORY + self.OLDER)
        self.assertEqual((first[1], last[1]), (world.hist_entry(-1)['from_call'], world.hist_entry(-600)['from_call']))

    def test_scrolled_to_the_end_loads_the_next_page(self):
        win = self.window()
        self.refresh(win, new=0)
        with mock.patch.object(win._conn_his_tab, 'yview', return_value=(0.9, 1.0)):
            win._conn_his_rows._at_end()
        self.wait(lambda: len(win._conn_his_older) >= 250)
        self.assertEqual(len(win._conn_his_older), 250)

    def test_filter_or_reset_starts_again_and_nothing_twice(self):
        win = self.window()
        self.refresh(win, new=0)
        self.older.insert(0, (self.OLDER + 1, world.hist_entry(self.HISTORY - 1)))   # one memory also holds
        win._load_older_hist()
        self.wait(lambda: win._conn_his_older)
        self.assertEqual(len(win._conn_his_older), 249)              # the known one is not shown twice
        win._port_filter_var.set('1')
        win._on_filter_select()
        self.assertEqual(win._conn_his_older, [])
        win._load_older_hist()
        self.wait(lambda: win._conn_his_older)
        self.assertTrue(all(row[0][3] == 1 for row in win._conn_his_older))     # the filter of the window
        self.assertEqual(self.db_asked[-1], None)                    # from the newest page again


if __name__ == '__main__':
    unittest.main()
