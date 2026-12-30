import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""R69 V2 (KOORDINATION): the MH window reads the connect history without waiting - ConnHistMirror keeps it on the
window side and asks mh.conn_hist over query_async, page after page; get_conn_hist_seq answers at once. Reading all
4000 entries had held the Tk thread 100-170 ms at each opening, filter change or reset (ws / vps). Tk-free part with
a fake ask_async; then the real window over the real facade with the sync query forbidden. Calls invented."""
import os
import unittest
from unittest import mock

from gui.guiMH.mh_facade import ConnHistMirror
import test_gui_mh_leak_r69 as world
from tests.display_ok import display_ok


class Core:
    """ mh.conn_hist as the core answers it (pages of `page`), answered at deliver() (the core's later round) """

    def __init__(self, page=3):
        self.gen, self.start, self.hist, self.page = 1, 0, [], page
        self.asked, self.waiting, self.tickets = [], [], 0
        self.cancelled = []

    def add(self, n):
        base = self.start + len(self.hist)
        self.hist += [{'n': base + i} for i in range(n)]

    def drop(self, n):              # memory cut back: the oldest go
        del self.hist[:n]
        self.start += n

    def reset(self):
        self.gen, self.start, self.hist = self.gen + 1, 0, []

    def ask(self, name, args, done):
        self.tickets += 1
        self.asked.append(args['since'])
        self.waiting.append((args['since'], done))
        return self.tickets

    def answer(self, since):
        part = self.hist[max(0, since - self.start):]
        nxt = self.start + len(self.hist)
        more = len(part) > self.page
        if more:
            nxt -= len(part) - self.page
            part = part[:self.page]
        return {'gen': self.gen, 'seq': nxt, 'entries': part, 'more': more, 'store': {'in_db': False}}

    def deliver(self, all_=True):
        while self.waiting:
            since, done = self.waiting.pop(0)
            done(True, '', self.answer(since))
            if not all_:
                break


class TestMirror(unittest.TestCase):
    def setUp(self):
        self.core = Core()
        self.news = []
        self.mirror = ConnHistMirror(self.core.ask, self.core.cancelled.append, keep=8)
        self.mirror.on_new = lambda: self.news.append(1)

    def ns(self, entries):
        return [e['n'] for e in entries]

    def test_answers_at_once_then_page_after_page(self):
        self.core.add(7)
        self.assertEqual(self.mirror.read(0), (None, 0, []))     # nothing yet, nothing waited for
        self.core.deliver()                                       # 3 + 3 + 1: the pages follow each other
        self.assertEqual(self.core.asked, [0, 3, 6])
        gen, seq, entries = self.mirror.read(0)
        self.assertEqual((gen, seq, self.ns(entries)), (1, 7, list(range(7))))
        self.assertEqual(self.ns(self.mirror.read(5)[2]), [5, 6])
        self.assertEqual(self.mirror.store, {'in_db': False})
        self.assertEqual(len(self.news), 3)

    def test_one_question_at_a_time(self):
        self.core.add(2)
        for _ in range(5):
            self.mirror.read(0)
        self.assertEqual(self.core.asked, [0])

    def test_new_entries_and_nothing_new(self):
        self.core.add(2)
        self.mirror.read(0)
        self.core.deliver()
        self.news.clear()
        self.mirror.read(2)
        self.core.deliver()
        self.assertEqual(self.news, [])                           # nothing new: the window is not bothered
        self.core.add(2)
        self.mirror.read(2)
        self.core.deliver()
        self.assertEqual((self.ns(self.mirror.read(0)[2]), self.news), ([0, 1, 2, 3], [1]))

    def test_reset_reads_again_from_zero(self):
        self.core.add(4)
        self.mirror.read(0)
        self.core.deliver()
        self.core.reset()
        self.core.add(1)
        self.mirror.read(4)                                       # asks from 4 - the new list has no 4
        self.core.deliver()
        self.assertEqual(self.core.asked[-2:], [4, 0])
        self.assertEqual(self.mirror.read(0)[:2], (2, 1))
        self.assertEqual(self.ns(self.mirror.read(0)[2]), [0])

    def test_keeps_the_newest_and_follows_a_cut(self):
        self.core.add(12)
        self.mirror.read(0)
        self.core.deliver()
        gen, seq, entries = self.mirror.read(0)
        self.assertEqual((seq, self.ns(entries)), (12, list(range(4, 12))))    # keep=8
        self.core.drop(10)                                        # the core forgot entries before 10
        self.core.add(1)
        self.mirror.read(12)
        self.core.deliver()
        self.assertEqual(self.ns(self.mirror.read(0)[2]), list(range(5, 13)))

    def test_failed_answer_logged_asked_again(self):
        failed = []
        mirror = ConnHistMirror(lambda n, a, done: done(False, 'refused', None) or 1, lambda t: None,
                                on_failed=lambda name, err: failed.append((name, err)))
        mirror.read(0)
        mirror.read(0)
        self.assertEqual(failed, [('mh.conn_hist', 'refused')] * 2)
        self.assertFalse(mirror.disabled)

    def test_without_query_async_disabled(self):
        mirror = ConnHistMirror(lambda n, a, done: 0, lambda t: None)
        mirror.read(0)
        self.assertTrue(mirror.disabled)

    def test_close_cancels_the_open_question(self):
        self.core.add(1)
        self.mirror.read(0)
        self.mirror.close()
        self.assertEqual(self.core.cancelled, [1])


@unittest.skipUnless(display_ok(), 'needs a display (xvfb-run)')
class TestWindowWithoutWaiting(world.MhWindowWorld, unittest.TestCase):
    HISTORY = 1200          # three pages of mh.conn_hist (HIST_MAX 500)

    def test_history_comes_without_a_waiting_query(self):
        win = self.window()
        sync = []
        real = self.rw.ui_client.query

        def query(name, **args):
            if name == 'mh.conn_hist':
                sync.append(args)
            return real(name, **args)
        with mock.patch.object(self.rw.ui_client, 'query', side_effect=query):
            self.refresh(win, new=0)
            self.assertEqual(len(win._conn_his_data), self.HISTORY)
            win._on_filter_select()                               # a rebuild: from the mirror
            self.assertEqual(len(win._conn_his_data), self.HISTORY)
            self.add_hist(2)
            self.refresh(win, new=0)
            self.assertEqual(len(win._conn_his_data), self.HISTORY + 2)
        self.assertEqual(sync, [])
        self.assertEqual(win._conn_hist_label_var.get(), f'Total: {self.HISTORY + 2}')

    def test_hidden_window_not_refreshed_by_answers(self):
        win = self.window()
        self.refresh(win, new=0)
        win.destroy_win()
        with mock.patch.object(win, '_update_conn_his') as upd:
            self.add_hist(1)
            win._mh.get_conn_hist_seq(self.HISTORY)
            self.settle()
        upd.assert_not_called()
        win.lift()
        self.settle()
        self.assertEqual(len(win._conn_his_data), self.HISTORY + 1)


if __name__ == '__main__':
    unittest.main()
