"""Fern-GUI S2: ui_access.core_query_then - a slow query (KOORDINATION>CORE-94, DEV-Core 896b055db) from the Tk
window; done(ok, error, result) comes in the Tk thread when the asking client's job_done arrives. The result goes only
to a subscription of that client: TkUiCollector keeps one beside its own. Here on the real event bus with a client
stand-in (query gives the job id, the test publishes job_done as the job runner does). Tk-free."""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import threading
import unittest
from types import SimpleNamespace
from unittest import mock

from log_assert import assert_no_logs
from core.ui_port.client import UiClient
from core.ui_port.commands import CommandRefused
from core.ui_port.events import UiEvents
from gui.guiMain import ui_access
from gui.guiMain.ui_events_tk import TkUiCollector

SLOW = 'test.slow_list'


def _registered(slow=True):
    from core.ui_port.queries import QUERIES
    return mock.patch.dict(QUERIES, {SLOW: SimpleNamespace(slow=slow)})


class SlowClient(UiClient):
    """ a local client of the bus: subscribe as _CoreSideClient does it, query gives a job id """
    origin, role = 'local', 'admin'

    def __init__(self, events, client_id='local1', answer=None, refuse=False):
        self.events, self.client_id, self.answer, self.refuse = events, client_id, answer, refuse
        self.jobs, self.subs = 0, []

    def query(self, name, /, **args):
        if self.refuse:
            raise CommandRefused(f'{name}: too many open queries')
        if self.answer is not None:
            return self.answer
        self.jobs += 1
        return self.jobs

    def subscribe(self, handler, kinds=None, name=None):
        sub = self.events.subscribe(handler, name=name or self.client_id, client=self.client_id, kinds=kinds,
                                    role=self.role, origin=self.origin)
        self.subs.append(sub)
        return sub

    def unsubscribe(self, sub):
        self.events.unsubscribe(sub)
        self.subs.remove(sub)

    def call(self, name, /, **args):
        return 0


class TestCoreQueryThen(unittest.TestCase):
    def setUp(self):
        self.events = UiEvents()
        self.client = SlowClient(self.events)
        self.col = TkUiCollector(SimpleNamespace(), self.events)
        self.addCleanup(self.col.close)
        self.gui = SimpleNamespace(ui_client=self.client, ui_collector=self.col)
        self.got = []
        reg = _registered()
        reg.start()
        self.addCleanup(reg.stop)

    def done(self, ok, error, result):
        self.got.append((ok, error, result))

    def publish(self, job, tag='local1', ok=True, error='', result=None):
        """ from another thread, as the job runner's worker publishes it: queued until the Tk thread drains """
        t = threading.Thread(target=lambda: self.events.publish('job_done', name=SLOW, ok=ok, error=error, id=job,
                                                                tag=tag, result=result))
        t.start()
        t.join()

    def test_result_comes_in_the_drain(self):
        job = ui_access.core_query_then(self.gui, SLOW, self.done, folder='pms_in')
        self.assertEqual(job, 1)
        self.publish(job, result={'items': [1, 2]})
        self.assertEqual(self.got, [])                      # not before the Tk thread drains
        self.col.drain()
        self.assertEqual(self.got, [(True, '', {'items': [1, 2]})])
        self.assertEqual(self.col.result_waiters, {})

    def test_failure_without_result(self):
        job = ui_access.core_query_then(self.gui, SLOW, self.done)
        self.publish(job, ok=False, error='result too large')
        self.col.drain()
        self.assertEqual(self.got, [(False, 'result too large', None)])

    def test_foreign_result_does_not_arrive(self):
        job = ui_access.core_query_then(self.gui, SLOW, self.done)
        self.publish(job, tag='net7', result={'secret': 1})   # same id, another client's job
        self.col.drain()
        self.assertEqual(self.got, [])
        self.assertIn(job, self.col.result_waiters)
        self.publish(job, result=['mine'])
        self.col.drain()
        self.assertEqual(self.got, [(True, '', ['mine'])])

    def test_one_subscription_per_client(self):
        ui_access.core_query_then(self.gui, SLOW, self.done)
        ui_access.core_query_then(self.gui, SLOW, self.done)
        self.assertEqual(len(self.client.subs), 1)
        other = SlowClient(self.events, client_id='local2')
        self.gui.ui_client = other                          # a new client (reconnect): its own subscription
        job = ui_access.core_query_then(self.gui, SLOW, self.done)
        self.assertEqual((len(self.client.subs), len(other.subs)), (0, 1))
        self.publish(job, tag='local2', result=3)
        self.col.drain()
        # R67 (dca8f1cdf): the two open queries of the old client end once with 'no connection', not silently
        self.assertEqual(self.got, [(False, 'no connection to the core', None)] * 2 + [(True, '', 3)])
        self.col.close()
        self.assertEqual(other.subs, [])

    def test_refused_and_no_client(self):
        """ GUI-192: busy waits in the beat (a ticket, done later); another refusal and no client: 0 at once """
        self.client.refuse = True
        with assert_no_logs(self, 'PoPT', 'ERROR'):
            self.assertGreater(ui_access.core_query_then(self.gui, SLOW, self.done), 0)
        self.assertEqual((self.col.slow_takt.waiting, self.col.result_waiters), (1, {}))
        ui_access.core_queries_forget(self.gui)
        with mock.patch.object(self.client, 'query', side_effect=CommandRefused(f'{SLOW}: role too low')):
            with assert_no_logs(self, 'PoPT', 'ERROR'):
                self.assertEqual(ui_access.core_query_then(self.gui, SLOW, self.done), 0)
        self.assertEqual(ui_access.core_query_then(SimpleNamespace(), SLOW, self.done), 0)
        self.assertEqual((self.got, self.col.result_waiters), ([], {}))

    def test_not_slow_answers_at_once(self):
        self.client.answer = {'on': True}
        with _registered(slow=False):
            self.assertEqual(ui_access.core_query_then(self.gui, SLOW, self.done), -1)
        self.assertEqual(self.got, [(True, '', {'on': True})])
        self.assertEqual(self.client.subs, [])

    def test_waiters_bounded(self):
        """ GUI-192: only the beat's width is out (result_waiters), WAIT_MAX wait, a further one is refused """
        from gui.guiMain import slow_takt
        width = slow_takt.width(self.client.origin)     # S3.4b point 7: sized by the client's origin at its first ask
        jobs = [ui_access.core_query_then(self.gui, SLOW, self.done) for _ in range(width + slow_takt.WAIT_MAX + 1)]
        self.assertEqual(sorted(self.col.result_waiters), list(range(1, width + 1)))
        self.assertEqual(self.col.slow_takt.waiting, slow_takt.WAIT_MAX)
        self.assertEqual(jobs[-1], 0)
        self.assertTrue(all(j > 0 for j in jobs[:-1]))

    def test_command_waiters_untouched(self):
        """ a command's job_done still goes to job_waiters (core_call_then), not to the result waiters """
        seen = []
        self.col.job_waiters[5] = lambda ok, err: seen.append(ok)
        self.publish(5, result=None)
        self.col.drain()
        self.assertEqual(seen, [True])


if __name__ == '__main__':
    unittest.main()
