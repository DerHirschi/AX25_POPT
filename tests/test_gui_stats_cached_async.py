import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""PRIO 98 (200 ms bar, KOORDINATION>GUI-197 1): stats.cached of the statistics window over query_async - no wait
in the Tk thread (smoke at 50 ms: 96 waits, about 4.9 s). cached() answers None at once, the callback gets the value
in a collector round; while the core refreshes, poll() asks again without waiting (slowly once stats_ready came);
one request on its way per key; without query_async the old way; close() cancels."""
import unittest
from unittest import mock

from gui.guiMain import ui_access
from core.ui_port.plain import freeze
from gui.plots.statistic import facade_hub as fh

KIND = 'route_detail'           # plain in from_plain: the value as the core sends it


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


class Client:
    """ query (waits: must not be used) and query_async (the test answers) """
    origin = 'local'

    def __init__(self, async_ok=True):
        self.async_ok = async_ok
        self.waited, self.sent, self.cancelled = [], [], []

    def query(self, name, /, **args):
        self.waited.append((name, args))
        return {'value': {'n': 1}, 'pending': False}

    def query_async(self, name, args=None, done=None, owner=None):
        if not self.async_ok:
            return 0
        self.sent.append([name, dict(args or {}), done])
        return len(self.sent)

    def cancel(self, ticket):
        self.cancelled.append(ticket)

    def answer(self, i, value, pending=False, ok=True):
        self.sent[i][2](ok, '' if ok else 'timeout', {'value': value, 'pending': pending} if ok else None)


class Root:
    def __init__(self, client):
        self.ui_client = client
        self.ui_collector = None


class TestCachedAsync(unittest.TestCase):
    def setUp(self):
        self.client, self.clock = Client(), Clock()
        for target, fnc in (('client_of', lambda owner: getattr(owner, 'ui_client', None)),
                            ('_collector_of', lambda owner: None)):
            patcher = mock.patch.object(ui_access, target, fnc)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.hub = fh.FacadeHub(self.client, clock=self.clock, owner=Root(self.client))
        self.got = []

    def ask(self, **args):
        return self.hub.cached(KIND, 'p1', callback=self.got.append, **args)

    def test_no_wait_value_in_the_callback(self):
        self.assertIsNone(self.ask(days=3))
        self.assertEqual(self.client.waited, [])
        self.assertEqual(self.client.sent[0][:2], ['stats.cached', {'kind': KIND, 'provider': 'p1',
                                                                    'args': {'days': 3}}])
        self.assertEqual(self.got, [])
        self.client.answer(0, {'n': 5})
        self.assertEqual(self.got, [{'n': 5}])
        self.assertFalse(self.hub.has_open())

    def test_pending_value_first_then_the_refreshed_one(self):
        self.ask()
        self.client.answer(0, {'n': 1}, pending=True)
        self.assertEqual(self.got, [{'n': 1}])
        self.clock.t += fh.POLL_S
        self.hub.poll()
        self.assertEqual(len(self.client.sent), 2)        # asked again, without waiting
        self.hub.poll(force=True)
        self.assertEqual(len(self.client.sent), 2)        # still on its way: not twice
        self.client.answer(1, {'n': 1}, pending=True)
        self.assertEqual(self.got, [{'n': 1}])            # the same pending value once only
        self.clock.t += fh.POLL_S
        self.hub.poll()
        self.client.answer(2, {'n': 2})
        self.assertEqual(self.got, [{'n': 1}, {'n': 2}])
        self.assertEqual(self.client.waited, [])

    def test_slow_fallback_once_the_event_came(self):
        self.ask()
        self.client.answer(0, None, pending=True)
        self.hub.on_ready('other', 'p9')                  # the event is there: polling is only the fall-back
        self.clock.t += fh.POLL_S
        self.hub.poll()
        self.clock.t += fh.POLL_S
        self.hub.poll()
        self.assertEqual(len(self.client.sent), 2)
        self.hub.on_ready(KIND, 'p1')                     # its own event: asked at once
        self.client.answer(1, None, pending=True)
        self.hub.poll()
        self.assertEqual(len(self.client.sent), 3)

    def test_same_request_twice_one_query(self):
        self.ask()
        second = []
        self.hub.cached(KIND, 'p1', callback=second.append)
        self.assertEqual(len(self.client.sent), 1)
        self.client.answer(0, {'n': 3})
        self.assertEqual((self.got, second), ([{'n': 3}], [{'n': 3}]))

    def test_failed_answer_ends_with_none(self):
        self.ask()
        self.client.answer(0, None, ok=False)
        self.assertEqual(self.got, [None])
        self.assertFalse(self.hub.has_open())

    def test_close_cancels_and_drops_the_answer(self):
        self.ask()
        self.hub.close()
        self.assertEqual(self.client.cancelled, [1])
        self.client.answer(0, {'n': 4})
        self.assertEqual(self.got, [])

    def test_frozen_answer_like_a_dict(self):
        """ GUI-2>GUI-48: a frozen answer (MappingProxyType) gives its value, not None """
        self.ask(days=3)
        self.client.sent[0][2](True, '', freeze({'value': {'n': 5}, 'pending': False}))
        self.assertEqual(self.got, [{'n': 5}])
        self.assertFalse(self.hub.has_open())

    def test_big_view_waits_here_not_in_the_tk_thread(self):
        """ more requests than the client's open places (smoke: 'too many open queries', then 12 waits): at most
        ASYNC_MAX on their way, the rest is sent by poll() once answers free places """
        n = fh.ASYNC_MAX + 5
        for i in range(n):
            self.assertIsNone(self.ask(port=i))
        self.assertEqual(len(self.client.sent), fh.ASYNC_MAX)
        self.assertEqual(self.client.waited, [])
        for i in range(5):
            self.client.answer(i, {'n': i})
        self.hub.poll()
        self.assertEqual(len(self.client.sent), n)
        for i in range(5, n):
            self.client.answer(i, {'n': i})
        self.assertEqual(len(self.got), n)
        self.assertEqual(self.client.waited, [])
        self.assertFalse(self.hub.has_open())

    def test_without_query_async_the_old_way(self):
        self.client.async_ok = False
        self.assertEqual(self.ask(), {'n': 1})
        self.assertEqual(len(self.client.waited), 1)
        self.assertFalse(self.hub.has_open())


if __name__ == '__main__':
    unittest.main()
