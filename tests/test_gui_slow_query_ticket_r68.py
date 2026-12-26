import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""R68 (DEV-GUI/berichte/WARTESTELLEN_R67.md #10): ui_access.core_query_then / core_query_try send a slow query over
the client's query_async when it has one - the ticket comes from the client, the Tk thread waits for no job id
(over a network that was one round trip per slow query: sched.history, bbs.mid, bbs.mailsrv_users ...). done comes
once from the collector's poll; a lost connection comes as done(False, ...). When query_async refuses at once (the
client's MAX_OPEN_ASYNC full) the query goes the old way over the beat. Real AsyncTickets book, Tk-free."""
import unittest

from core.ui_port.async_tickets import AsyncTickets
from gui.guiMain import ui_access
from gui.guiMain.ui_events_tk import TkUiCollector
from core.ui_port.events import UiEvents
from test_gui_query_then import SLOW, SlowClient, _registered
from types import SimpleNamespace


class AsyncSlowClient(SlowClient):
    """ SlowClient (query gives a job id) with a query_async on a real ticket book """

    def __init__(self, events, max_open=4):
        super().__init__(events)
        self.book = AsyncTickets(max_open)
        self.asked_async, self.queried = [], []

    def query(self, name, /, **args):
        self.queried.append(name)
        return super().query(name, **args)

    def query_async(self, name, args=None, done=None, owner=None):
        self.asked_async.append((name, dict(args or {}), owner))
        return self.book.new(name, done, owner)

    def cancel(self, ticket):
        self.book.cancel(ticket)

    def cancel_owner(self, owner):
        self.book.cancel_owner(owner)

    def poll(self):
        return self.book.poll()


class TestSlowOverTicket(unittest.TestCase):

    def setUp(self):
        self.events = UiEvents()
        self.client = AsyncSlowClient(self.events)
        self.col = TkUiCollector(SimpleNamespace(), self.events)
        self.addCleanup(self.col.close)
        self.gui = SimpleNamespace(ui_client=self.client, ui_collector=self.col)
        self.got = []
        reg = _registered()
        reg.start()
        self.addCleanup(reg.stop)

    def done(self, ok, error, result):
        self.got.append((ok, error, result))

    def test_no_job_id_asked(self):
        ticket = ui_access.core_query_then(self.gui, SLOW, self.done, limit=5)
        self.assertGreater(ticket, 0)
        self.assertEqual(self.client.queried, [])           # no client.query: no round trip for a job id
        self.assertEqual(self.client.asked_async, [(SLOW, {'limit': 5}, ui_access.owner_key(self.gui))])
        self.client.book.answer(ticket, True, '', ['row'])
        self.col.drain()
        self.assertEqual(self.got, [(True, '', ['row'])])

    def test_lost_connection_comes_as_failure(self):
        ticket = ui_access.core_query_then(self.gui, SLOW, self.done)
        self.client.book.answer(ticket, False, 'no connection to the core', None)
        self.col.drain()
        self.assertEqual(self.got, [(False, 'no connection to the core', None)])

    def test_full_book_goes_the_old_way(self):
        self.client.book = AsyncTickets(0)
        job, why = ui_access.core_query_try(self.gui, SLOW, self.done)
        self.assertTrue(job)
        self.assertEqual(why, '')
        self.assertEqual(self.client.queried, [SLOW])        # the beat / client.query as before

    def test_closed_window_gets_nothing(self):
        ticket = ui_access.core_query_then(self.gui, SLOW, self.done)
        ui_access.core_queries_forget(self.gui)
        self.client.book.answer(ticket, True, '', 'late')
        self.col.drain()
        self.assertEqual(self.got, [])

    def test_not_slow_unchanged(self):
        with _registered(slow=False):
            self.client.answer = {'a': 1}
            self.assertEqual(ui_access.core_query_then(self.gui, SLOW, self.done), -1)
        self.assertEqual(self.client.asked_async, [])
        self.assertEqual(self.got, [(True, '', {'a': 1})])


if __name__ == '__main__':
    unittest.main()
