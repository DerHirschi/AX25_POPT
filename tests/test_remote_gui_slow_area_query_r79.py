""" GUI-2-118 (user 29.12., remote GUI 2.127.97): the converse window stayed empty, every second 'refresh failed:
AttributeError(int object has no attribute get)'. The remote GUI does not load the area modules (S2), so it did not
know converse.win_state is slow: core_query_then asked it the plain way, the core answered with its job id and the
window's StatePoller got that number as the picture. Now a query this process does not know goes over query_async
(value or job, done gets the value), and StatePoller takes only a mapping as a picture ('loading' otherwise).
Over the real NetClient and GuiListener (loopback); the area query hidden from the asking (main) thread only, as in
the remote GUI process. Invented calls. """
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import threading
import time
import unittest
from types import SimpleNamespace
from unittest import mock

from core.ui_port import queries
from gui.guiMain import ui_access
from test_gui_net_client_r71 import Base

SLOW = 'zzgui.slow_picture'
PICTURE = {'rows': [{'name': 'MD2AAA'}], 'snapshot': {'links': 2}}


class HiddenInMain(dict):
    """ QUERIES as the remote GUI process sees it: without the area query - the listener's threads see it """
    def _hidden(self, key):
        return key == SLOW and threading.current_thread() is threading.main_thread()

    def get(self, key, default=None):
        return default if self._hidden(key) else dict.get(self, key, default)

    def __getitem__(self, key):
        if self._hidden(key):
            raise KeyError(key)
        return dict.__getitem__(self, key)

    def __contains__(self, key):
        return not self._hidden(key) and dict.__contains__(self, key)


class SlowAreaQuery(Base):
    def setUp(self):
        queries.query(SLOW, role='viewer', local_only=False, slow=True)(lambda core: dict(PICTURE))
        self.addCleanup(queries.QUERIES.pop, SLOW, None)
        patcher = mock.patch.object(queries, 'QUERIES', HiddenInMain(queries.QUERIES))
        super().setUp()
        patcher.start()
        self.addCleanup(patcher.stop)
        self.c, _, _ = self.logged_in()
        self.assertIn(SLOW, self.c.query_names)          # the login offers it
        self.assertIsNone(queries.QUERIES.get(SLOW))     # ... this thread does not know it
        self.owner = SimpleNamespace(ui_client=self.c,
                                     ui_collector=SimpleNamespace(result_waiters={}, results_of=lambda c: True,
                                                                  poll_client=None))

    def wait(self, cond):
        end = time.monotonic() + 5
        while time.monotonic() < end and not cond():
            self.c.poll()
            time.sleep(0.01)
        self.assertTrue(cond())

    def test_the_value_not_the_job_id(self):
        got = []
        job = ui_access.core_query_then(self.owner, SLOW, lambda *a: got.append(a))
        self.assertGreater(job, 0)
        self.wait(lambda: got)
        self.assertEqual(got, [(True, '', PICTURE)])     # before: (True, '', <job id>) at once

    def test_counter_check_a_known_query_the_plain_way(self):
        got = []
        self.assertEqual(ui_access.core_query_then(self.owner, 'channels', lambda *a: got.append(a)), -1)
        self.assertTrue(got and got[0][0])               # answered at once, as before

    def test_converse_window_poller(self):
        from gui.converse_win.window import StatePoller
        poller = StatePoller(self.owner)
        with mock.patch.object(ui_access, 'core_query_then',
                               lambda o, n, done, **a: ui_access.core_query_try(o, SLOW, done, **a)[0]), \
                mock.patch('gui.converse_win.window.core_query_then',
                           lambda o, n, done, **a: ui_access.core_query_try(o, SLOW, done, **a)[0]):
            self.assertIsNone(poller.get())
            self.assertTrue(poller.loading)
            self.wait(lambda: poller.get() is not None)
        self.assertEqual(poller.get(), PICTURE)
        self.assertFalse(poller.loading)


class PollerTakesOnlyAPicture(unittest.TestCase):
    def test_a_number_is_no_picture(self):
        from gui.converse_win.window import StatePoller
        poller = StatePoller(object())
        poller._done(True, '', 4711)                     # the job id as before
        self.assertIsNone(poller._value)
        self.assertTrue(poller.loading)
        self.assertEqual(poller.error, '')
        poller._done(True, '', PICTURE)                  # counter-check: a picture is kept
        self.assertEqual(poller._value, PICTURE)
        self.assertFalse(poller.loading)
        poller._done(False, 'converse.win_state: needs role \'admin\'', None)
        self.assertIsNone(poller._value)
        self.assertFalse(poller.loading)                 # a refusal is named, not 'loading'


if __name__ == '__main__':
    unittest.main()
