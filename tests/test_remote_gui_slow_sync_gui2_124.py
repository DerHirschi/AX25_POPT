""" KOORDINATION>GUI-2-124 (Testwache interface hunt, PRIO 176): in the remote GUI ui_access.core_query /
core_query_why gave the JOB ID as the value for 42 slow queries - the remote process does not load the area modules
(S2), so its own table did not know they are slow, and the core answers a slow query asked the plain way with its
job id. Now the login (and resume) answer names the slow ones (slow_queries, NetClient.slow_names) and ui_access
asks query_slow: not sent, None and 'slow query' as locally. Over the real NetClient and GuiListener (loopback);
the area query hidden from the asking (main) thread only, as in the remote GUI process. Invented names. """
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
from types import SimpleNamespace
from unittest import mock

from core.ui_port import queries
from core.ui_port.net import api
from gui.guiMain import ui_access
from test_gui_net_client_r71 import Base
from test_remote_gui_slow_area_query_r79 import HiddenInMain

SLOW = 'zzgui.slow_picture'             # hidden in the main thread by HiddenInMain
PLAIN = 'zzgui124.plain'


class SlowUnknownHere(Base):
    def setUp(self):
        queries.query(SLOW, role='viewer', local_only=False, slow=True)(lambda core: {'rows': [1]})
        queries.query(PLAIN, role='viewer', local_only=False)(lambda core: {'rows': [2]})
        self.addCleanup(queries.QUERIES.pop, SLOW, None)
        self.addCleanup(queries.QUERIES.pop, PLAIN, None)
        patcher = mock.patch.object(queries, 'QUERIES', HiddenInMain(queries.QUERIES))
        super().setUp()
        patcher.start()
        self.addCleanup(patcher.stop)
        self.c, _, _ = self.logged_in()
        self.assertIsNone(queries.QUERIES.get(SLOW))     # this thread does not know it
        self.owner = SimpleNamespace(ui_client=self.c)

    def test_login_names_the_slow_ones(self):
        self.assertIn(SLOW, self.c.slow_names)
        self.assertNotIn(PLAIN, self.c.slow_names)
        self.assertLessEqual(self.c.slow_names, self.c.query_names)

    def test_core_query_never_gives_the_job_id(self):
        with self.assertLogs('PoPT', 'ERROR'):
            value, why = ui_access.core_query_why(self.owner, SLOW)
        self.assertEqual((value, why), (None, 'slow query'))        # before: (<job id>, '')
        self.assertIsNone(ui_access.core_query(self.owner, SLOW))

    def test_client_query_why_too(self):
        with self.assertLogs('PoPT', 'ERROR'):
            self.assertEqual(ui_access.client_query_why(self.c, SLOW), (None, 'slow query'))

    def test_counter_check_a_plain_query_answers(self):
        self.assertEqual(ui_access.core_query_why(self.owner, PLAIN), ({'rows': [2]}, ''))
        self.assertFalse(ui_access.query_slow(self.c, PLAIN))
        self.assertFalse(ui_access.query_slow(self.c, 'zz.not_there'))
        self.assertFalse(ui_access.query_slow(SimpleNamespace(), SLOW))         # an older core: no list

    def test_counter_check_the_old_way_gave_the_number(self):
        with mock.patch.object(ui_access, 'query_slow', lambda c, n: False):
            value, _why = ui_access.core_query_why(self.owner, SLOW)
        self.assertIsInstance(value, int)                   # the finding of the hunt, without the fix

    def test_older_core_without_the_list(self):
        old = api._names_of
        with mock.patch.object(api, '_names_of', lambda role: {k: v for k, v in old(role).items()
                                                               if k != 'slow_queries'}):
            c, _, _ = self.logged_in()
        self.assertIsNone(c.slow_names)                          # an older core sends no list
        owner = SimpleNamespace(ui_client=c)
        self.assertEqual(ui_access.core_query_why(owner, SLOW), (None, 'slow query'))   # first answer: a job
        self.assertIn(SLOW, c.slow_names)                        # ... learned from it
        # not sent again (no ERROR checked here: log_throttled per name - an earlier test may have logged it)
        sent = mock.Mock(side_effect=AssertionError('sent again'))
        with mock.patch.object(c, 'query', sent), mock.patch.object(c, 'query_marked', sent):
            self.assertEqual(ui_access.core_query_why(owner, SLOW), (None, 'slow query'))
        sent.assert_not_called()
        self.assertEqual(ui_access.core_query_why(owner, PLAIN), ({'rows': [2]}, ''))      # counter-check

    def test_names_of_login_and_resume(self):
        with mock.patch.object(queries, 'QUERIES', dict(queries.QUERIES.items())):     # the core's view (all)
            names = api._names_of('viewer')
            self.assertIn(SLOW, names['slow_queries'])
            self.assertEqual(set(names['slow_queries']), {n for n in names['queries'] if queries.QUERIES[n].slow})
