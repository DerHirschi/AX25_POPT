"""R69 (Testwache 7796faf54, KOORDINATION): a query_async ticket the LocalClient gives up frees the core's place too.
Ways: past its deadline (poll), cancel, cancel_owner, close (fail_all). A job still waiting leaves the queue (it
never runs); one already running or ended ends by itself. A network client is not touched (its limits stay, Security).
Counter check: without the give_up of async_tickets (or of queries) these fail. Inventions only.
"""
import cli  # noqa: F401
import time
import unittest

from core.ui_port import LocalClient, queries
from core.ui_port.async_tickets import AsyncTickets
from core.ui_port.clients import MAX_OPEN_ASYNC, registry
from core.ui_port.queries import ASYNC_DEADLINE_S, QUERIES, query    # R73: the async deadline, not JOB_WAIT_S
from test_ui_port_s2_facade import fake_core

Q = 'test_gu.job'
RAN = []


def setUpModule():
    query(Q, role='viewer', local_only=True)(lambda core: RAN.append(1) or 1)


def tearDownModule():
    QUERIES.pop(Q, None)


class Base(unittest.TestCase):
    def setUp(self):
        RAN.clear()
        self.core = fake_core()
        self.addCleanup(self.core.ui_jobs.stop, 2.0)
        self.c = LocalClient(self.core)
        self.addCleanup(self.c.close)

    def own_open(self) -> dict:
        """ the entries of queries._OPEN_ASYNC of this test's job runner: the book is one per process, a ticket of an
        earlier test whose runner stopped before its job ran stays there (R73 block run: 'local1' of another core) """
        return {k: v for k, v in queries._OPEN_ASYNC.items() if v[0] is self.core.ui_jobs}

    def open_in_core(self):
        rec = registry(self.core).get(self.c.client_id)
        return rec.open_async

    def ask(self, owner=None):
        got = []
        t = self.c.query_async(Q, None, done=lambda *a: got.append(a), owner=owner)
        self.assertGreater(t, 0)
        return t, got


class TestGiveUp(Base):
    def test_deadline_frees_and_the_job_never_runs(self):
        t, got = self.ask()
        self.assertEqual(self.open_in_core(), 1)
        self.c._tickets.poll(time.monotonic() + ASYNC_DEADLINE_S + 1)
        self.assertEqual(got, [(False, 'timeout', None)])
        self.assertEqual(self.open_in_core(), 0)
        self.core.ui_jobs.run_fast()
        self.assertEqual(RAN, [])                                   # out of the queue
        self.assertEqual(self.own_open(), {})

    def test_cancel_and_owner_and_close(self):
        t, _ = self.ask()
        self.c.cancel(t)
        self.assertEqual(self.open_in_core(), 0)
        self.ask(owner='win1')
        self.ask(owner='win1')
        self.c.cancel_owner('win1')
        self.assertEqual(self.open_in_core(), 0)
        self.ask()
        rec = registry(self.core).get(self.c.client_id)             # close ends the record: keep it
        self.c.close()
        self.assertEqual(rec.open_async, 0)
        self.core.ui_jobs.run_fast()
        self.assertEqual(RAN, [])

    def test_answered_runs_as_before(self):
        t, got = self.ask()
        self.core.ui_jobs.run_fast()
        self.c.poll()
        self.assertEqual((got, RAN, self.open_in_core()), ([(True, '', 1)], [1], 0))
        self.c.cancel(t)                                            # late cancel: nothing more
        self.assertEqual(self.own_open(), {})

    def test_running_job_is_not_taken(self):
        """ the job already left the queue: give_up does nothing, the job frees its place itself """
        t, got = self.ask()
        (key,) = list(self.own_open())
        jobs = self.core.ui_jobs
        with jobs._lock:                                            # as if the runner had taken it
            job = jobs._fast.popleft()
            jobs._names.discard(job[0])
        self.assertFalse(queries.give_up(*key))
        self.assertEqual(self.open_in_core(), 1)
        jobs._run(*job)
        self.assertEqual(self.open_in_core(), 0)

    def test_many_given_up_never_refused(self):
        """ the Testwache case, also with an owner per window """
        for i in range(MAX_OPEN_ASYNC['local'] * 2):
            self.ask(owner=f'w{i % 3}')
            self.c._tickets.poll(time.monotonic() + ASYNC_DEADLINE_S + 1)
        self.assertEqual(self.open_in_core(), 0)

    def test_unknown_give_up(self):
        self.assertFalse(queries.give_up('local99', 12345))


class TestBook(unittest.TestCase):
    def test_give_up_once_and_not_after_answer(self):
        book, calls = AsyncTickets(4), []
        a = book.new('x', lambda *a: None, deadline_s=0)
        b = book.new('y', lambda *a: None, deadline_s=0)
        book.on_give_up(a, lambda: calls.append('a'))
        book.on_give_up(b, lambda: calls.append('b'))
        book.answer(b, True, '', 1)
        book.poll(time.monotonic() + 1)
        book.cancel(a)
        self.assertEqual(calls, ['a'])

    def test_a_failing_give_up_is_logged(self):
        book = AsyncTickets(4)
        a = book.new('x', lambda *a: None)

        def boom():
            raise RuntimeError('core gone')
        book.on_give_up(a, boom)
        with self.assertLogs('PoPT', 'WARNING'):
            book.cancel(a)


if __name__ == '__main__':
    unittest.main()
