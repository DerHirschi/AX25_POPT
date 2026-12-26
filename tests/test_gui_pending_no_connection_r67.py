"""
R67 (GUI-2 bug hunt "core closes during a query", KOORDINATION): the client of the GUI is closed and made anew (or
gone) while slow queries (core_query_then, beat gui/guiMain/slow_takt.py) and commands (core_call_then) wait for
their answer. Before, SlowTakt.clear() and the collector dropped them without done: a window that keeps one query
at a time (planner _hist_job, routing window tickets) never asked again. Now every open one ends with exactly one
done(False, 'no connection to the core'[, None]) - the same text and rule as core LocalClient.close for query_async
(KOORDINATION>CORE-120) - and a late answer of the old client is dropped.
On the real core side: LocalClient, UiEvents and JobRunner of a fake core (tests/test_ui_port_s2_facade.fake_core),
the real TkUiCollector. Tk-free.
"""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import threading
import time
import unittest
from types import SimpleNamespace
from unittest import mock

from core.ui_port import LocalClient
from core.ui_port import commands, queries
from gui.guiMain import ui_access, ui_events_tk
from gui.guiMain.ui_events_tk import NO_CONNECTION, TkUiCollector
from test_ui_port_s2_facade import fake_core

SLOW = 'test.pend_slow'
CMD = 'test.pend_cmd'


class Window:
    """ a window of the main window: client and collector over its root; may be closed """

    def __init__(self, gui):
        self._gui_root = gui
        self.open = True

    def winfo_exists(self):
        return self.open


class PendingCase(unittest.TestCase):
    def setUp(self):
        self.release = threading.Event()
        self.ran = []
        reg_q = mock.patch.dict(queries.QUERIES)
        reg_c = mock.patch.dict(commands.COMMANDS)
        reg_q.start()
        reg_c.start()
        self.addCleanup(reg_c.stop)
        self.addCleanup(reg_q.stop)

        def slow(core, n=0):
            self.release.wait(5)
            self.ran.append(n)
            return f'slow:{n}'
        queries.query(SLOW, role='viewer', args={'n': int}, slow=True)(slow)
        commands.command(CMD, role='viewer')(lambda core: 'done')
        self.core = fake_core()
        self.addCleanup(self.core.ui_jobs.stop, 2.0)
        self.addCleanup(self.release.set)
        self.client = LocalClient(self.core)
        self.gui = SimpleNamespace(ui_client=self.client)
        self.col = TkUiCollector(self.gui, self.core.ui_events)
        self.gui.ui_collector = self.col
        self.addCleanup(self.col.close)
        self.win = Window(self.gui)

    def drain(self, rounds=20, wait=0.01):
        for _ in range(rounds):
            self.core.ui_jobs.run_fast()
            self.core.ui_events.drain_owned()
            self.col.drain()
            time.sleep(wait)

    def ask(self, got, n=1, owner=None):
        return ui_access.core_query_try(owner or self.win, SLOW, lambda *a: got.append(a), n=n)

    def new_client(self):
        """ what a reconnect does: the old client closes, the GUI makes a new one """
        old = self.gui.ui_client
        self.gui.ui_client = LocalClient(self.core)
        old.close()
        return old


class TestSlowQueries(PendingCase):
    def test_counter_check_answer_without_a_change(self):
        got = []
        job, why = self.ask(got, n=1)
        self.assertTrue(job > 0, why)
        self.release.set()
        self.drain(60)
        self.assertEqual(got, [(True, '', 'slow:1')])

    def test_open_query_ends_once_and_the_late_answer_is_dropped(self):
        got = []
        self.assertTrue(self.ask(got, n=1)[0] > 0)
        self.drain(3)
        self.assertEqual(got, [])                               # still on its way
        self.new_client()
        self.drain(3)
        self.assertEqual(got, [(False, NO_CONNECTION, None)])
        self.release.set()                                      # the old job ends now: its answer is late
        self.drain(60)
        self.assertEqual(got, [(False, NO_CONNECTION, None)])   # exactly once
        self.assertEqual((self.col.slow_takt.waiting, self.col.slow_takt.out), (0, 0))
        self.assertEqual(self.col.result_waiters, {})

    def test_the_window_asks_again_and_gets_data(self):
        """ the frozen planner of the hunt: one query at a time, the next only after done """
        got = []
        self.ask(got, n=1)
        self.new_client()
        self.drain(3)
        self.assertEqual(got[-1][:2], (False, NO_CONNECTION))
        self.release.set()
        self.drain(30)
        self.assertTrue(self.ask(got, n=2)[0] > 0)              # over the new client
        self.drain(60)
        self.assertEqual(got[-1], (True, '', 'slow:2'))

    def test_first_query_over_the_new_client_before_the_next_round(self):
        """ a window asks over the new client before the collector's next round: the old query ends, the new one
        is not ended by that round """
        old_got, new_got = [], []
        self.ask(old_got, n=1)
        self.new_client()
        self.release.set()
        self.assertTrue(self.ask(new_got, n=2)[0] > 0)
        self.assertEqual(old_got, [(False, NO_CONNECTION, None)])
        self.drain(60)
        self.assertEqual(new_got, [(True, '', 'slow:2')])
        self.assertEqual(old_got, [(False, NO_CONNECTION, None)])

    def test_waiting_ones_too_in_order(self):
        """ more than the beat sends at once: the waiting ones end as well, each window in the order it asked """
        got = []
        width = self.col.slow_takt.width if self.ask(got, n=0)[0] else 0
        for n in range(1, width + 3):
            self.ask(got, n=n)
        self.assertGreater(self.col.slow_takt.waiting, 0)
        self.new_client()
        self.drain(3)
        self.assertEqual(len(got), width + 3)
        self.assertTrue(all(a == (False, NO_CONNECTION, None) for a in got), got)

    def test_closed_window_gets_nothing(self):
        got, other = [], []
        gone = Window(self.gui)
        self.ask(got, n=1, owner=gone)
        self.ask(other, n=2)
        gone.open = False
        self.new_client()
        self.drain(3)
        self.assertEqual(got, [])
        self.assertEqual(other, [(False, NO_CONNECTION, None)])

    def test_client_gone_without_a_new_one(self):
        got = []
        self.ask(got, n=1)
        old, self.gui.ui_client = self.gui.ui_client, None
        old.close()
        self.drain(3)
        self.assertEqual(got, [(False, NO_CONNECTION, None)])


class TestCommands(PendingCase):
    def test_counter_check_command_answer(self):
        got = []
        job = ui_access.core_call_then(self.win, CMD, lambda *a: got.append(a))
        self.assertTrue(job)
        self.drain(5)
        self.assertEqual(got, [(True, '')])

    def test_open_command_ends_once(self):
        got = []
        job = ui_access.core_call_then(self.win, CMD, lambda *a: got.append(a))
        self.assertTrue(job)
        self.new_client()           # before the core ran it
        self.col.drain()
        self.assertEqual(got, [(False, NO_CONNECTION)])
        self.drain(5)               # the old job runs now and publishes job_done: no second done
        self.assertEqual(got, [(False, NO_CONNECTION)])
        self.assertEqual(self.col.job_waiters, {})


class TestOneText(unittest.TestCase):
    def test_same_text_as_core_and_ui_access(self):
        from core.ui_port.async_tickets import NO_CONNECTION as CORE
        self.assertEqual(ui_events_tk.NO_CONNECTION, CORE)
        self.assertEqual(ui_access.NO_CONNECTION, CORE)

    def test_stand_in_without_ui_client_ends_nothing(self):
        col = TkUiCollector(SimpleNamespace(), fake_core().ui_events)
        self.addCleanup(col.close)
        col.job_waiters[5] = lambda *a: self.fail('ended')
        self.assertEqual(col.drain(), 0)
        self.assertIn(5, col.job_waiters)


if __name__ == '__main__':
    unittest.main()
