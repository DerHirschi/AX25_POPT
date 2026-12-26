import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""R68 (DEV-GUI/berichte/WARTESTELLEN_R67.md #14): the security window's link sends a slow query over the client's
query_async and a command over its call_async (fern_gui.md 5.1a/5.2b) - no wait for a job id in the window's
thread. done still comes in poll(), thawed or with the reason; pending() knows the open tickets; close() cancels
them; refused at once or a client without them (UiClient base: NotImplementedError): the old way. Tk-free."""
import unittest
from types import MappingProxyType, SimpleNamespace
from unittest import mock

from core.ui_port.async_tickets import AsyncTickets
from core.ui_port.client import UiClient
from gui.security.core_link import SecurityLink

SLOW = 'security.window'


class Client(UiClient):
    origin, role, client_id = 'local', 'admin', 'local1'

    def __init__(self, async_ok=True):
        self.book = AsyncTickets(8)
        self.queried, self.called, self.async_asked = [], [], []
        self.async_ok = async_ok
        self.cancelled = []

    def subscribe(self, handler, kinds=None, name=None):
        return SimpleNamespace(drain=lambda: 0)

    def unsubscribe(self, sub):
        pass

    def query(self, name, /, **args):
        self.queried.append(name)
        return 5

    def call(self, name, /, **args):
        self.called.append(name)
        return 6

    def query_async(self, name, args=None, done=None, owner=None):
        self.async_asked.append(('q', name, owner))
        return self.book.new(name, done, owner) if self.async_ok else 0

    def call_async(self, name, args=None, done=None, owner=None):
        self.async_asked.append(('c', name, owner))
        return self.book.new(name, done, owner) if self.async_ok else 0

    def poll(self):
        return self.book.poll()

    def cancel_owner(self, owner):
        self.cancelled.append(owner)
        self.book.cancel_owner(owner)


def slow_registered():
    from core.ui_port import queries
    return mock.patch.dict(queries.QUERIES, {SLOW: SimpleNamespace(slow=True)})


class TestAsync(unittest.TestCase):

    def setUp(self):
        reg = slow_registered()
        reg.start()
        self.addCleanup(reg.stop)
        self.client = Client()
        self.link = SecurityLink(self.client)
        self.got = []

    def done(self, ok, error, result):
        self.got.append((ok, error, result))

    def test_slow_query_no_job_id(self):
        self.assertTrue(self.link.query_then(SLOW, self.done, parts=['status']))
        self.assertEqual(self.client.queried, [])
        self.assertTrue(self.link.pending(SLOW))
        self.assertFalse(self.link.query_then(SLOW, self.done, once=True))     # once: still open
        ticket = self.client.async_asked[0]
        self.client.book.answer(1, True, '', MappingProxyType({'status': {'a': 1}}))
        self.link.poll()
        self.assertEqual(self.got, [(True, '', {'status': {'a': 1}})])
        self.assertIsInstance(self.got[0][2], dict)                             # thawed
        self.assertFalse(self.link.pending(SLOW))
        self.assertEqual(ticket[0], 'q')

    def test_command_with_result(self):
        self.assertTrue(self.link.do('security.ban', self.done, target='192.0.2.7'))
        self.assertEqual(self.client.called, [])
        self.client.book.answer(1, False, 'RESULT_UNKNOWN', None)
        self.link.poll()
        self.assertEqual(self.got, [(False, 'RESULT_UNKNOWN', None)])

    def test_close_cancels(self):
        self.link.query_then(SLOW, self.done)
        self.link.close()
        self.assertEqual(len(self.client.cancelled), 1)
        self.client.book.answer(1, True, '', {})
        self.link.poll()
        self.assertEqual(self.got, [])


class TestLost(unittest.TestCase):

    def test_ticket_given_up_after_answer_wait(self):
        from gui.security import core_link
        reg = slow_registered()
        reg.start()
        self.addCleanup(reg.stop)
        clock = [0.0]
        client = Client()
        cancelled = []
        client.cancel = lambda t: cancelled.append(t) or client.book.cancel(t)
        link = SecurityLink(client, clock=lambda: clock[0])
        got = []
        link.query_then(SLOW, lambda *a: got.append(a))
        clock[0] = core_link.ANSWER_WAIT_S + 1
        link.poll()
        self.assertEqual(len(got), 1)
        self.assertFalse(got[0][0])
        self.assertIn(core_link.NO_ANSWER, got[0][1])
        self.assertEqual(cancelled, [1])
        self.assertFalse(link.pending(SLOW))


class TestOldWay(unittest.TestCase):

    def setUp(self):
        reg = slow_registered()
        reg.start()
        self.addCleanup(reg.stop)

    def test_refused_at_once(self):
        client = Client(async_ok=False)
        link = SecurityLink(client)
        link.query_then(SLOW, lambda *_a: None)
        link.do('security.ban', lambda *_a: None)
        self.assertEqual((client.queried, client.called), ([SLOW], ['security.ban']))

    def test_base_without_async(self):
        class Old(Client):              # as the UiClient base (5.1a/5.2b): NotImplementedError
            def query_async(self, *_a, **_k):
                raise NotImplementedError

            def call_async(self, *_a, **_k):
                raise NotImplementedError
        client = Old()
        link = SecurityLink(client)
        link.query_then(SLOW, lambda *_a: None)
        self.assertEqual(client.queried, [SLOW])


if __name__ == '__main__':
    unittest.main()
