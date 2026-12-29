import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""R80 TESTWACHE-140 (KOORDINATION): the security window's link took 'slow' only from the QUERIES table of its own
process. A remote GUI loads no core/security module - security.window / security.cfg were no slow queries there,
the job id of the sync answer was taken for the value and the window said 'Data not readable'. Now slow by the own
table, the login's list (ui_access.query_slow: NetClient.slow_names) or core_link.SLOW_QUERIES. Counter-check: a
fast query not known anywhere is answered at once as before. Tk-free."""
import unittest
from unittest import mock

from core.ui_port import queries
from gui.security import core_link
from gui.security.core_link import SecurityLink
from test_gui_security_link_async_r68 import Client


def unknown(*names):
    """ the remote GUI: these names not in this process's table """
    table = {k: v for k, v in queries.QUERIES.items() if k not in names}
    return mock.patch.dict(queries.QUERIES, table, clear=True)


class TestRemoteSlow(unittest.TestCase):
    def test_window_query_goes_async_without_the_table(self):
        client = Client()
        link = SecurityLink(client)
        got = []
        with unknown('security.window'):
            self.assertTrue(link.query_then('security.window', lambda *a: got.append(a), parts=['status']))
        self.assertEqual(client.async_asked[0][:2], ('q', 'security.window'))      # before: the sync query, job 5
        self.assertEqual(client.queried, [])
        self.assertEqual(got, [])

    def test_old_way_waits_for_job_done(self):
        client = Client(async_ok=False)
        link = SecurityLink(client)
        got = []
        with unknown('security.cfg'):
            link.query_then('security.cfg', lambda *a: got.append(a))
            link.poll()
        self.assertEqual(got, [])                       # before: done(True, '', 5) - the job id as the config
        link._on_event('job_done', {'id': 5, 'ok': True, 'result': {'rules': {}}})
        link.poll()
        self.assertEqual(got, [(True, '', {'rules': {}})])

    def test_login_list_of_slow_names(self):
        client = Client()
        client.slow_names = frozenset(('security.extra',))
        link = SecurityLink(client)
        with unknown('security.extra'):
            link.query_then('security.extra', lambda *a: None)
        self.assertEqual(client.async_asked[0][:2], ('q', 'security.extra'))

    def test_counter_check_fast_unknown_query(self):
        client = Client()
        link = SecurityLink(client)
        got = []
        with unknown('security.fast_x'):
            link.query_then('security.fast_x', lambda *a: got.append(a))
            link.poll()
        self.assertEqual(client.queried, ['security.fast_x'])
        self.assertEqual(got, [(True, '', 5)])

    def test_slow_list_names_registered_slow_queries(self):
        from core.security import security_ui_window  # noqa: F401  (registers the security queries)
        for name in core_link.SLOW_QUERIES:
            self.assertTrue(getattr(queries.QUERIES.get(name), 'slow', False), name)


if __name__ == '__main__':
    unittest.main()
